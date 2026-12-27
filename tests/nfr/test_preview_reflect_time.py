"""NFR-16『画面への反映の時間』の非機能要件テスト。"""

from __future__ import annotations

import os
import time
from typing import TYPE_CHECKING, cast
from urllib.parse import urlsplit, urlunsplit

import yaml
from playwright.sync_api import Page, expect

from record_write_helpers import write_items
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from pathlib import Path

    from workspace_fixtures import CallTool, MakeItem, MakeWorkspace

# 書き換えから画面の再描画までの上限（秒）
LIMIT_SEC = 1.0

# 測る回数
TIMES = 10

# 1 回の書き換えで行が出るのを待つ上限（ミリ秒）。上限を超えた回も最大に含めて判定する
ROW_TIMEOUT_MS = 10_000

# 画面の本文に中身が入るのを待つ上限（ミリ秒）
RENDER_TIMEOUT_MS = 15_000

# 資料・タスク・調査の件数
ITEMS = 1_000

# 資料の本文の 1 段落（約 100 バイト）と、1 件の本文に並べる段落の数（約 10KB）
BODY_PARAGRAPH = "配信の画面に重ねる演出を、ノードをつないで組み立てる。\n\n"
BODY_PARAGRAPHS = 120

# 変更の検知が書き換えを記録するのを待つ上限と、確認の間隔（秒）
RECORD_TIMEOUT_SEC = 10.0
RECORD_POLL_SEC = 0.05

# 変更の検知の記録で届く通知と、その後の再読み込みが終わるまで待つ時間（ミリ秒。通知の間隔 250ms と取得・再描画の約 0.7 秒に余裕を加えた値）
SETTLE_MS = 2_000

# 表の行に文字が出ているか（描画のフレームごとに確認する）
ROW_SHOWN_JS = "(text) => [...document.querySelectorAll('main tbody tr')].some((row) => row.textContent.includes(text))"


def _table_url(preview_url: str, tab: str) -> str:
    """配信の URL に、種類のタブを表で開く search を付ける。"""
    parts = urlsplit(preview_url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, f"tab={tab}&view=table", ""))


def _failure(elapsed: list[float]) -> str:
    """計測した時間と、負荷の影響かを判断するためのロードアベレージを、失敗の文にする。"""
    return f"10 回の時間（秒）: {[round(value, 3) for value in elapsed]}、ロードアベレージ: {os.getloadavg()}"


def _wait_recorded(history: Path, before: str) -> None:
    """変更の検知が、書き換えを `history.yaml` に記録して、書き換える前の中身から変わるまで待つ。"""
    deadline = time.monotonic() + RECORD_TIMEOUT_SEC
    while history.read_text(encoding="utf-8") == before:
        assert time.monotonic() < deadline, "書き換えが記録されません"
        time.sleep(RECORD_POLL_SEC)


def test_preview_reflect_time(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page
) -> None:
    """書き換えから画面の再描画までが 1 秒以内（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", title="最初の検討事項", status="未決定"))
    served = call_tool("preview_url", workspace=str(root))
    assert served.is_error is False, served.text
    assert served.data is not None
    page.goto(_table_url(str(served.data["url"]), "decisions"))
    expect(page.get_by_role("row").filter(has_text="最初の検討事項")).to_be_visible(timeout=RENDER_TIMEOUT_MS)
    elapsed: list[float] = []
    # 実行（1 件ずつ追加し、呼ぶ直前から表に行が出るまでを測る）
    for count in range(1, TIMES + 1):
        title = f"追加した検討事項 {count}"
        item = {key: value for key, value in make_item("D-0", title=title).items() if key != "id"}
        started = time.monotonic()
        write_items(call_tool, str(root), add=[("decisions", item)])
        page.wait_for_function(ROW_SHOWN_JS, arg=title, timeout=ROW_TIMEOUT_MS)
        elapsed.append(time.monotonic() - started)
    # 検証
    assert max(elapsed) <= LIMIT_SEC, _failure(elapsed)


def test_preview_reflect_time_when_many_items(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page
) -> None:
    """項目が 1,000 件ずつのワークスペースでも、書き換えから画面の再描画までが 1 秒以内（正常系）。"""
    # 準備
    numbers = range(1, ITEMS + 1)
    root = make_workspace(
        *(make_item(f"A-{number}") for number in numbers),
        *(make_item(f"T-{number}") for number in numbers),
        *(make_item(f"R-{number}") for number in numbers),
        bodies={f"A-{number}.mark.md": f"# 資料 {number}\n\n{BODY_PARAGRAPH * BODY_PARAGRAPHS}" for number in numbers},
    )
    tasks_path = root / RECORD_DIR / "tasks.yaml"
    history = root / RECORD_DIR / "history.yaml"
    tasks = tasks_path.read_text(encoding="utf-8")
    original = cast("dict[str, list[dict[str, object]]]", yaml.safe_load(tasks))["items"][0]["title"]
    title_line = f"title: {original}\n"
    assert tasks.count(title_line) == 1
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None, served.text
    page.goto(_table_url(str(served.data["url"]), "tasks"))
    page.wait_for_function(ROW_SHOWN_JS, arg=str(original), timeout=RENDER_TIMEOUT_MS)
    page.wait_for_timeout(SETTLE_MS)
    elapsed: list[float] = []
    # 実行（先に組み立てた中身へ 1 回ずつ置き換え、置き換える直前から表にタイトルが出るまでを測る）
    for count in range(1, TIMES + 1):
        title = f"書き換えたタスク 第{count}回"
        temp = tasks_path.with_suffix(".tmp")
        temp.write_text(tasks.replace(title_line, f"title: {title}\n"), encoding="utf-8")
        history_before = history.read_text(encoding="utf-8")
        started = time.monotonic()
        temp.replace(tasks_path)
        page.wait_for_function(ROW_SHOWN_JS, arg=title, timeout=ROW_TIMEOUT_MS)
        elapsed.append(time.monotonic() - started)
        # 次の書き換えは、検知の記録とその後の再読み込みが終わってから始める
        _wait_recorded(history, history_before)
        page.wait_for_timeout(SETTLE_MS)
    # 検証
    assert max(elapsed) <= LIMIT_SEC, _failure(elapsed)
