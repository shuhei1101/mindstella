"""NFR-60『一覧の表示の時間』の非機能要件テスト。"""

from __future__ import annotations

import re
from functools import partial
from statistics import median
from typing import TYPE_CHECKING, NamedTuple, cast
from urllib.parse import urlsplit, urlunsplit

import pytest
from playwright.sync_api import CDPSession, Locator, Page, expect

from json_values import as_dict, as_dicts, as_float

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from workspace_fixtures import (
        CallTool,
        MakeItem,
        MakePost,
        MakeThread,
        MakeWorkspace,
        WriteThreads,
    )

# 操作の直前から今のページを描き終えるまでの、主スレッドの処理時間の上限（ミリ秒）
LIMIT_MS = 200

# 操作ごとに計測する回数
TIMES = 9

# 種類ごとの項目とスレッドの件数
ITEMS = 1_000

# タスクの 5 つの状態
TASK_STATUSES = ("未着手", "進行中", "保留", "完了", "中止")

# 画面を描き終えるのを待つ上限（ミリ秒）
RENDER_TIMEOUT_MS = 30_000

# 読み込みを終えた後に、残りの描画を終えるまで待つ時間（ミリ秒）
SETTLE_MS = 1_000

# 次のフレームを出すまで待つ
NEXT_FRAME_JS = "() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))"

# 最初の半分の項目が持つタグ（絞り込みで選ぶ）
FILTER_TAG = "前半"


class ListCase(NamedTuple):
    """計測する一覧 1 つの、タブ・一覧の項目・1 ページに描く件数・ページの切り替えの名前・タグで絞った後の範囲の文字。"""

    tab: str
    items_selector: str
    page_items: int
    pager_label: str
    filtered_text: str


# 資料のカード・タスクのボード（5 列に 50 枚ずつ）・調査の表
DOCS = ListCase("docs", "main [data-card]", 50, "資料の一覧", "500 件中 1〜50 件")
TASKS = ListCase("tasks", "main .mdmark-view-column [data-card]", 250, "完了の列", "100 件中 1〜50 件")
RESEARCH = ListCase("research", "main tbody tr[data-id]", 50, "調査の一覧", "500 件中 1〜50 件")


def _page_url(preview_url: str, query: str) -> str:
    """配信の URL に search params を付ける。"""
    parts = urlsplit(preview_url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def _wait_loaded(page: Page) -> None:
    """書体を読み込み終え、その後の描画を終えるのを待つ（書き換えの通知の接続が続くため、通信の終了では待てない）。"""
    page.wait_for_function("document.fonts.status === 'loaded'", timeout=RENDER_TIMEOUT_MS)
    page.wait_for_timeout(SETTLE_MS)


def _task_ms(session: CDPSession) -> float:
    """ブラウザの主スレッドの処理時間の累計（ミリ秒）を返却する。"""
    metrics = as_dicts(as_dict(cast("object", session.send("Performance.getMetrics")))["metrics"])  # pyright: ignore[reportUnknownMemberType] playwright の型スタブが CDP の send の params と戻り値の型を持たない
    return next(as_float(metric["value"]) for metric in metrics if metric["name"] == "TaskDuration") * 1_000


def _start_metrics(page: Page) -> CDPSession:
    """主スレッドの処理時間の計測を始める。"""
    session = page.context.new_cdp_session(page)
    _ = cast("object", session.send("Performance.enable", {"timeDomain": "threadTicks"}))  # pyright: ignore[reportUnknownMemberType] playwright の型スタブが CDP の send の params と戻り値の型を持たない
    return session


def _measure(page: Page, session: CDPSession, operate: Callable[[], None], drawn: Callable[[], None], undo: Callable[[], None]) -> float:
    """操作の直前から、今のページを描いて次のフレームを出すまでの処理時間を 9 回計測し、中央値を返却する。"""
    elapsed: list[float] = []
    for _ in range(TIMES):
        page.evaluate(NEXT_FRAME_JS)
        before = _task_ms(session)
        operate()
        drawn()
        page.evaluate(NEXT_FRAME_JS)
        elapsed.append(_task_ms(session) - before)
        undo()
    return median(elapsed)


def _measure_page_turn(page: Page, session: CDPSession, nav: Locator) -> float:
    """1 ページ目から 2 ページ目への切り替えの処理時間の中央値を返却する。"""
    current = nav.locator("[aria-current=page]")
    return _measure(
        page,
        session,
        nav.get_by_role("button", name="次のページ").click,
        lambda: expect(current).to_have_text("2"),
        lambda: _back_to_first(nav, current),
    )


def _back_to_first(nav: Locator, current: Locator) -> None:
    """1 ページ目へ戻す。"""
    nav.get_by_role("button", name="前のページ").click()
    expect(current).to_have_text("1")


def _uncheck(option: Locator, clear: Locator) -> None:
    """絞り込みの条件を外す。"""
    option.click()
    expect(clear).to_have_count(0)


def _press(button: Locator) -> None:
    """状態の絞り込みのボタンを押し、選んだ状態になるまで待つ。"""
    button.click()
    expect(button).to_have_attribute("aria-pressed", "true")


def _tags_of(number: int) -> list[dict[str, object]]:
    """最初の半分の項目にのみ、絞り込みで選ぶタグを付ける。"""
    return [{"name": FILTER_TAG}] if number <= ITEMS // 2 else []


@pytest.fixture
def render_workspace(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> str:
    """資料・タスク・調査と、オープンのスレッドを 1,000 件ずつ持つワークスペースを配信し、URL を返却する。"""
    numbers = range(1, ITEMS + 1)
    root: Path = make_workspace(
        *(make_item(f"A-{number}", tags=_tags_of(number)) for number in numbers),
        *(make_item(f"T-{number}", status=TASK_STATUSES[number % len(TASK_STATUSES)], tags=_tags_of(number)) for number in numbers),
        *(make_item(f"R-{number}", tags=_tags_of(number)) for number in numbers),
        make_item("D-1"),
    )
    write_threads(root, *(make_thread(f"TH-{number}", make_post(f"TH-{number}-1")) for number in numbers))
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None, served.text
    return str(served.data["url"])


def _measure_list(case: ListCase, page: Page, url: str) -> dict[str, float]:
    """一覧の、タブの切り替え・ページの切り替え・絞り込みの選択の処理時間の中央値を返却する。"""
    page.goto(_page_url(url, f"tab={case.tab}"))
    items = page.locator(case.items_selector)
    expect(items).to_have_count(case.page_items, timeout=RENDER_TIMEOUT_MS)
    _wait_loaded(page)
    tabs = page.get_by_role("navigation", name="項目の種類")
    tab_button = tabs.locator(f"[data-tab={case.tab}]")
    nav = page.get_by_role("navigation", name=f"{case.pager_label}のページ", exact=True)
    session = _start_metrics(page)

    def _open_other_tab() -> None:
        """項目の無いメモのタブを開く。"""
        tabs.locator("[data-tab=notes]").click()
        expect(items).to_have_count(0)

    # タブの切り替え
    _open_other_tab()
    tab_ms = _measure(page, session, tab_button.click, lambda: expect(items).to_have_count(case.page_items), _open_other_tab)
    tab_button.click()
    expect(items).to_have_count(case.page_items)
    page_ms = _measure_page_turn(page, session, nav)
    # 絞り込みの選択
    page.get_by_role("banner").get_by_role("button", name="絞り込み").click()
    option = page.get_by_role("dialog", name="絞り込み").get_by_role("checkbox", name=FILTER_TAG)
    clear = page.get_by_role("button", name=re.compile("の条件を解除$"))
    filter_ms = _measure(
        page, session, option.click, lambda: expect(nav.get_by_role("status")).to_have_text(case.filtered_text), lambda: _uncheck(option, clear)
    )
    return {"タブの切り替え": tab_ms, "ページの切り替え": page_ms, "絞り込み": filter_ms}


def _measure_threads(page: Page, url: str) -> dict[str, float]:
    """スレッドの一覧の、表示・ページの切り替え・状態の絞り込みの選択の処理時間の中央値を返却する。"""
    page.goto(_page_url(url, "tab=decisions"))
    opener = page.get_by_role("banner").get_by_role("button", name=re.compile("^コメント"))
    expect(opener).to_be_visible(timeout=RENDER_TIMEOUT_MS)
    _wait_loaded(page)
    panel = page.get_by_role("dialog", name="コメント", exact=True)
    rows = panel.locator("li[data-thread]")
    session = _start_metrics(page)

    def _close() -> None:
        """コメントの一覧を閉じる。"""
        panel.get_by_role("button", name="コメントの一覧を閉じる").click()
        expect(panel).to_have_count(0)

    # 一覧を開く
    open_ms = _measure(page, session, opener.click, lambda: expect(rows).to_have_count(50), _close)
    opener.click()
    expect(rows).to_have_count(50)
    page_ms = _measure_page_turn(page, session, page.get_by_role("navigation", name="スレッドの一覧のページ", exact=True))
    # 状態の絞り込みの選択
    group = panel.get_by_role("group", name="スレッドの状態で絞る")
    every = group.get_by_role("button", name="すべて")
    filter_ms = _measure(
        page,
        session,
        every.click,
        lambda: expect(every).to_have_attribute("aria-pressed", "true"),
        lambda: _press(group.get_by_role("button", name="オープン")),
    )
    return {"表示": open_ms, "ページの切り替え": page_ms, "絞り込み": filter_ms}


# 上限は基準の端末（8 コアの WSL2）で決めた主スレッドの処理時間のため、CPU の性能が異なるランナーでは実行しない
@pytest.mark.local_only
@pytest.mark.parametrize(
    "measure",
    [
        pytest.param(partial(_measure_list, DOCS), id="docs"),
        pytest.param(partial(_measure_list, TASKS), id="tasks"),
        pytest.param(partial(_measure_list, RESEARCH), id="research"),
        pytest.param(_measure_threads, id="threads"),
    ],
)
def test_list_render_time(page: Page, render_workspace: str, measure: Callable[[Page, str], dict[str, float]]) -> None:
    """1,000 件の一覧とスレッドの一覧での、表示・絞り込み・ページの切り替えの処理時間が 200 ミリ秒以内（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    # 実行
    results = measure(page, render_workspace)
    # 検証
    assert max(results.values()) <= LIMIT_MS, f"処理時間の中央値（ミリ秒）: {results}"
