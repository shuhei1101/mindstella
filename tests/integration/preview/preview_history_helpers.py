"""差分の表示の結合テストが共有する、変更履歴つきのワークスペースの作り方と値。"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

import yaml

from json_values import as_dict, as_dicts
from record_write_helpers import call_or_write
from workspace_fixtures import RECORD_DIR, CallTool, MakeWorkspace

if TYPE_CHECKING:
    from pathlib import Path

    from playwright.sync_api import Page

__all__ = [
    "BODY_A1_AFTER",
    "BODY_A1_BEFORE",
    "BODY_D1_AFTER",
    "BODY_D1_BEFORE",
    "HISTORY_SELS",
    "assert_topbar_history",
    "build_history_workspace",
    "build_long_line_diff_workspace",
    "mismatch_body_diff",
    "preselect_diff",
    "read_yaml",
]

# 差分の表示で選べる時点の識別子
HISTORY_SELS = {"since": "since", "pending": "pending", "second": "V-2", "first": "V-1"}

# 検討事項 D-1 の書き換える前の本文（段落・表・flowchart の図を持つ）
BODY_D1_BEFORE = """# 概要

最初の段落です。

次の段落を消します。

| 列 A | 列 B |
| --- | --- |
| 1 | 2 |
| 3 | 4 |
| 5 | 6 |

```mermaid
flowchart TD
  A[開始] --> B_1[処理]
  B_1 --> C[終了]
```

最後の段落です。
"""

# D-1 の書き換えた後の本文（段落を削除して追加し、表の行を削除して追加し、図のノードを変えて追加する）
BODY_D1_AFTER = """# 概要

最初の段落です。

新しい段落を足しました。

| 列 A | 列 B |
| --- | --- |
| 1 | 2 |
| 5 | 6 |
| 7 | 8 |

```mermaid
flowchart TD
  A[開始] --> B_1[処理を変えた]
  B_1 --> D[追加]
```

最後の段落です。
"""

# 資料 A-1 の書き換える前と後の本文（色を付けない種類の gantt の図）
BODY_A1_BEFORE = """# 工程

```mermaid
gantt
  dateFormat YYYY-MM-DD
  section 準備
  設計 :a1, 2026-10-01, 3d
```
"""
BODY_A1_AFTER = """# 工程

```mermaid
gantt
  dateFormat YYYY-MM-DD
  section 準備
  設計 :a1, 2026-10-01, 3d
  実装 :a2, after a1, 5d
```
"""

# 検討事項 D-2 の本文（V-2 で 1 行直し、まとめる前にもう一度、頭に段落を追加して行をずらす）
BODY_D2_V1 = "1 行目の段落\n\n2 つ目の段落\n"
BODY_D2_V2 = "1 行目の段落\n\n書き換えた 2 つ目の段落\n"
BODY_D2_NOW = "頭に足した段落\n\n1 行目の段落\n\n書き換えた 2 つ目の段落\n"

# まとまり V-1・V-2 の日時
FIRST_SET_AT = "2026-10-01T00:00:00+00:00"
SECOND_SET_AT = "2026-10-02T00:00:00+00:00"


def read_yaml(path: Path) -> object:
    """YAML を読み込む。"""
    return cast("object", yaml.safe_load(path.read_text(encoding="utf-8")))


def _call(call_tool: CallTool, name: str, **arguments: object) -> dict[str, object]:
    """ツールを呼ぶか記録を書き換え（add・update・remove）、エラーならテストを止めて結果を返却する。"""
    return call_or_write(call_tool, name, **arguments)


def build_history_workspace(
    make_workspace: MakeWorkspace, call_tool: CallTool, *, pending: bool = True, history_limit: int | None = None
) -> Path:
    """実際のツールで、まとまり 2 つ（V-1 で追加し、V-2 で修正する）と、まとめていない変更を持つワークスペースを作る。"""
    root: Path = make_workspace()
    if history_limit is not None:
        settings = read_yaml(root / RECORD_DIR / "config.yaml")
        as_dict(settings)["history_limit"] = history_limit
        (root / RECORD_DIR / "config.yaml").write_text(
            yaml.safe_dump(settings, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )
    workspace = str(root)
    decision = {
        "title": "キーを種類ごとに分けるか",
        "status": "未決定",
        "answer": "旧い答え",
        "options": [
            {"key": "A", "content": "種類ごとに分ける"},
            {"key": "B", "content": "1 つにまとめる"},
        ],
    }
    _call(call_tool, "add", workspace=workspace, kind="decisions", item={**decision, "body_markdown": BODY_D1_BEFORE})
    _call(
        call_tool,
        "add",
        workspace=workspace,
        kind="decisions",
        item={**decision, "title": "本文を後で直す問い", "answer": "答え", "body_markdown": BODY_D2_V1},
    )
    _call(
        call_tool,
        "add",
        workspace=workspace,
        kind="docs",
        item={"title": "工程の資料", "doc_type": "図", "status": "下書き", "body_markdown": BODY_A1_BEFORE},
    )
    _call(call_tool, "add", workspace=workspace, kind="tasks", item={"title": "決める", "task_type": "作業", "status": "未着手"})
    _call(call_tool, "commit", workspace=workspace, summary="最初の書き込み")
    _call(
        call_tool,
        "update",
        workspace=workspace,
        id="D-1",
        item={
            "status": "決定済み",
            "answer": "新しい答え",
            "options": [
                {"key": "A", "content": "種類ごとに分ける", "adopted": True},
                {"key": "B", "content": "1 つにまとめる"},
            ],
            "body_markdown": BODY_D1_AFTER,
        },
    )
    _call(call_tool, "update", workspace=workspace, id="D-2", item={"body_markdown": BODY_D2_V2})
    _call(call_tool, "update", workspace=workspace, id="A-1", item={"body_markdown": BODY_A1_AFTER})
    _call(call_tool, "commit", workspace=workspace, summary="決める")
    if pending:
        _call(call_tool, "update", workspace=workspace, id="D-2", item={"body_markdown": BODY_D2_NOW})
        _call(call_tool, "update", workspace=workspace, id="T-1", item={"status": "進行中"})
        _call(call_tool, "add", workspace=workspace, kind="notes", item={"title": "新しいメモ", "content": "メモ"})
    # まとまりの日時を固定する
    changes = read_yaml(root / RECORD_DIR / "changes.yaml")
    as_dicts(as_dict(changes)["sets"])[1]["at"] = FIRST_SET_AT
    as_dicts(as_dict(changes)["sets"])[0]["at"] = SECOND_SET_AT
    (root / RECORD_DIR / "changes.yaml").write_text(
        yaml.safe_dump(changes, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    return root


def mismatch_body_diff(root: Path, item_id: str) -> None:
    """`history.yaml` の項目の変更履歴の本文の差分の `now` を、今の本文に該当しない行にする。"""
    path = root / RECORD_DIR / "history.yaml"
    history = read_yaml(path)
    for entry in as_dicts(as_dict(as_dict(as_dict(history)["items"])[item_id])["history"]):
        for hunk in as_dicts(entry.get("body_diff", [])):
            hunk["now"] = ["今の本文に無い行"]
    path.write_text(yaml.safe_dump(history, allow_unicode=True, sort_keys=False), encoding="utf-8")


def preselect_diff(page: Page, sel: str | None) -> None:
    """ページを開く前に、端末の保存領域へ選んだ時点を入れる（開いたときから差分の表示にする）。"""
    value = json.dumps({"diffSel": sel})
    page.add_init_script(
        f"try {{ if (!sessionStorage.getItem('mindmap-seeded')) {{ localStorage.setItem('mindmap-preview' + (location.pathname.split('/')[1] === 'w' ? ':' + decodeURIComponent(location.pathname.split('/')[2]) : ''), {json.dumps(value)}); sessionStorage.setItem('mindmap-seeded', '1'); }} }} catch (e) {{}}"
    )


def assert_topbar_history(page: Page) -> None:
    """トップバーに「変更履歴」のボタンがあり、差分の表示の間は選んだ時点の札と解除する × が右に並ぶ。"""
    history = page.get_by_role("button", name="変更履歴")
    assert history.get_attribute("aria-haspopup") == "dialog"
    chip = page.locator(".df-chip")
    assert chip.count() == 1
    assert chip.get_by_role("button", name="差分の表示をやめる").count() == 1
    history_box = history.bounding_box()
    chip_box = chip.bounding_box()
    assert history_box is not None
    assert chip_box is not None
    assert history_box["x"] + history_box["width"] <= chip_box["x"]


def build_long_line_diff_workspace(make_workspace: MakeWorkspace, call_tool: CallTool, long_line: str) -> Path:
    """実際のツールで、図に長い行を 1 行足したまとまり V-2 を持つ検討事項 D-1 のワークスペースを作る。"""
    root: Path = make_workspace()
    workspace = str(root)
    decision = {
        "title": "長い行を足す問い",
        "status": "未決定",
        "options": [{"key": "A", "content": "案 A"}],
    }
    before = "# 概要\n\n```mermaid\nflowchart LR\n  A --> B\n```\n"
    after = f"# 概要\n\n```mermaid\nflowchart LR\n  A --> B\n  B --> C[{long_line}]\n```\n"
    _call(call_tool, "add", workspace=workspace, kind="decisions", item={**decision, "body_markdown": before})
    _call(call_tool, "commit", workspace=workspace, summary="最初の書き込み")
    _call(call_tool, "update", workspace=workspace, id="D-1", item={"body_markdown": after})
    _call(call_tool, "commit", workspace=workspace, summary="長い行を足す")
    return root
