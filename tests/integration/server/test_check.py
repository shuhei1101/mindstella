"""check（ワークスペースの点検）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from external_source_fixtures import (
    EXT_BROKEN_PROMPT_PATH,
    EXT_DOC_PATH,
    EXT_PROMPT_PATH,
    MakeExternalWorld,
    external_item,
)
from json_values import as_dict, as_dicts, as_list, as_str, as_str_or_none

from .history_helpers import DECISION_ITEM, add_item, commit, remove_item, update_item
from .preset_helpers import eq, tags, with_presets

if TYPE_CHECKING:
    from pathlib import Path

    from .fixture_types import (
        CallTool,
        MakeItem,
        MakePost,
        MakeThread,
        MakeWorkspace,
        SnapshotTree,
        StartServer,
        WriteThreads,
    )


def _problem_keys(problems: list[dict[str, object]]) -> set[tuple[str, str, str | None, str | None]]:
    """問題から種類・ファイル・ID・キーの組を取り出し、並びを問わない集まりにする。"""
    return {
        (as_str(row["kind"]), as_str(row["file"]), as_str_or_none(row["id"]), as_str_or_none(row["key"]))
        for row in problems
    }


def test_normal_when_clean(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool
) -> None:
    """整ったワークスペースで問題 0 件を返却する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", body="../docs/D-1.mark.md"),
        make_item("D-2", related=[{"to": "D-1", "type": "depends_on"}]),
        bodies={"D-1.mark.md": "本文\n"},
    )
    # 実行
    result = call_tool("check", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data == {"ok": True, "problems": [], "warnings": []}


def test_normal_when_problems_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
) -> None:
    """スキーマ違反・参照切れ・本文のずれを全て返却する。問題があるときもツールのエラーにしない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", related=[{"to": "D-9", "type": "depends_on"}]),
        make_item("D-2", status="完了"),
        make_item("R-1", body="../docs/R-1.mark.md"),
        bodies={"X-1.mark.md": "どこからも指されない本文\n"},
    )
    write_threads(root, make_thread("TH-1", target="D-8"))
    before = snapshot_tree(root)
    # 実行
    result = call_tool("check", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["ok"] is False
    assert _problem_keys(as_dicts(result.data["problems"])) == {
        ("broken_ref", ".mindstella/decisions.yaml", "D-1", "related[0].to"),
        ("broken_ref", ".mindstella/threads.yaml", "TH-1", "target"),
        ("schema", ".mindstella/decisions.yaml", "D-2", "items[1].status"),
        ("missing_body", ".mindstella/research.yaml", "R-1", "items[0].body"),
        ("orphan_body", "docs/X-1.mark.md", None, None),
    }
    assert "D-9" in result.text
    assert "D-8" in result.text
    assert snapshot_tree(root) == before


def test_error_when_workspace_not_found(tmp_path: Path, call_tool: CallTool) -> None:
    """config.yaml が無いフォルダを指すとエラーで終わる（異常系）。"""
    # 準備
    root = tmp_path / "empty"
    root.mkdir()
    # 実行
    result = call_tool("check", workspace=str(root))
    # 検証
    assert result.is_error is True
    assert str(root) in result.text


def test_normal_when_history_stale(
    make_workspace: MakeWorkspace,
    call_tool: CallTool,
    start_server: StartServer,
    snapshot_tree: SnapshotTree,
) -> None:
    """本文を手で書き換えて前のバージョンを組み立てられない変更履歴を、問題として返却する（正常系）。"""
    # 準備
    root = make_workspace()
    # 変更履歴を追加した常駐サーバーを止め、変更の検知が確認していない間に本文を手で書き換える
    watching = start_server()
    add_item(watching.call, root, "decisions", {**DECISION_ITEM, "body_markdown": "1 行目\n2 行目\n3 行目\n"})
    commit(watching.call, root, "足す")
    update_item(watching.call, root, "D-1", {"body_markdown": "1 行目\n書き換えた 2 行目\n3 行目\n"})
    watching.stop()
    (root / "docs" / "D-1.mark.md").write_text(
        "手で書いた A\n手で書いた B\n手で書いた C\n", encoding="utf-8"
    )
    before = snapshot_tree(root)
    # 実行
    result = call_tool("check", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["ok"] is False
    stale = (".mindstella/decisions.yaml", "D-1", "history[0].body_diff")
    assert ("stale_history", *stale) in _problem_keys(as_dicts(result.data["problems"]))
    assert snapshot_tree(root) == before


def _without_options(item: dict[str, object]) -> dict[str, object]:
    """案のキーを持たない検討事項にする。"""
    return {key: value for key, value in item.items() if key != "options"}


def test_normal_when_options_and_status_mismatch(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
) -> None:
    """案を持たない・採用した案を持たない決定済み・採用した案を持つ未決定を検出し、案が要らない状態は検出しない（正常系）。"""
    # 準備
    option_a = {"key": "A", "content": "案 A"}
    option_b = {"key": "B", "content": "案 B"}
    root = make_workspace(
        _without_options(make_item("D-1", status="未決定")),
        make_item("D-2", status="決定済み", options=[option_a, option_b]),
        make_item("D-3", status="未決定", options=[{**option_a, "adopted": True}, option_b]),
        _without_options(make_item("D-4", status="未整理")),
        _without_options(make_item("D-5", status="対象外")),
        _without_options(make_item("D-6", status="取り下げ")),
    )
    before = snapshot_tree(root)
    # 実行
    result = call_tool("check", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["ok"] is False
    problems = as_dicts(result.data["problems"])
    assert [(row["kind"], row["id"], row["key"]) for row in problems] == [
        ("decision_state", "D-1", "items[0].options"),
        ("decision_state", "D-2", "items[1].options"),
        ("decision_state", "D-3", "items[2].status"),
    ]
    assert "options に案を書く" in as_str(problems[0]["detail"])
    assert "adopt" in as_str(problems[1]["detail"])
    assert "未決定" in as_str(problems[2]["detail"])
    assert "A" in as_str(problems[2]["detail"])
    assert snapshot_tree(root) == before


def test_normal_when_removed_item_in_change_set(
    make_workspace: MakeWorkspace,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """過去のまとまりと取り込み待ちでないスレッドが削除した項目を指していても、参照切れにしない（正常系）。"""
    # 準備
    root = make_workspace()
    add_item(call_tool, root, "notes", {"title": "メモ", "content": "中身"})
    commit(call_tool, root, "足す")
    write_threads(
        root,
        make_thread(
            "TH-1", make_post("TH-1-1", taken="2026-10-02T08:00:00+00:00"), target="N-1"
        ),
    )
    remove_item(call_tool, root, "N-1")
    commit(call_tool, root, "消す")
    # 実行
    result = call_tool("check", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data == {"ok": True, "problems": [], "warnings": []}


def test_normal_when_html_body_problems_found(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool
) -> None:
    """HTML の本文も、指す本文が無い・どこからも指されないの対象にする（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.html"),
        make_item("A-2", body="../docs/A-2.html"),
        bodies={
            "A-2.html": "<p>詳細の画面</p>\n",
            "A-9.html": "<p>どの項目も指さない画面</p>\n",
        },
    )
    # 実行
    result = call_tool("check", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["ok"] is False
    assert _problem_keys(as_dicts(result.data["problems"])) == {
        ("missing_body", ".mindstella/docs.yaml", "A-1", "items[0].body"),
        ("orphan_body", "docs/A-9.html", None, None),
    }


def test_normal_when_string_tags(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
) -> None:
    """前のバージョンの形式の文字列のタグを schema の問題として検出し、移し替えを案内する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", tags=["通知"]),
        make_item("D-2", tags=[{"name": "画面", "main": True}]),
    )
    before = snapshot_tree(root)
    # 実行
    result = call_tool("check", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["ok"] is False
    assert _problem_keys(as_dicts(result.data["problems"])) == {
        ("schema", ".mindstella/decisions.yaml", "D-1", "items[0].tags[0]"),
    }
    assert "起動スクリプトでワークスペースを開き直すと今の形式に移せます" in as_str(as_dicts(result.data["problems"])[0]["detail"])
    assert snapshot_tree(root) == before


def test_normal_when_duplicate_ids(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
) -> None:
    """ID が重なった項目があれば duplicate_id を 1 件返し、何も書き換えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("D-1", title="もう 1 件"))
    before = snapshot_tree(root)
    # 実行
    result = call_tool("check", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["ok"] is False
    duplicates = [row for row in as_dicts(result.data["problems"]) if row["kind"] == "duplicate_id"]
    assert [as_dict(row)["id"] for row in duplicates] == ["D-1"]
    assert snapshot_tree(root) == before


# 埋め込んだファイルが無いことを確認する資料の本文（あるファイル・無いファイル・絶対 URL・コードブロックの中）
EMBEDDED_BODY = (
    "![動画](../files/clip.mp4)\n\n"
    "![無い](../files/missing.mp4)\n\n"
    "![外](https://example.com/a.png)\n\n"
    "```\n![例](../files/sample.png)\n```\n"
)


def test_normal_when_embedded_file_missing(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
) -> None:
    """資料の本文が指すワークスペースの中のファイルが無いものを missing_file にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", body="../docs/A-1.mark.md"), bodies={"A-1.mark.md": EMBEDDED_BODY})
    files = root / "files"
    files.mkdir()
    (files / "clip.mp4").write_bytes(b"mp4")
    before = snapshot_tree(root)
    # 実行
    result = call_tool("check", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["ok"] is False
    missing = [row for row in as_dicts(result.data["problems"]) if row["kind"] == "missing_file"]
    assert missing == [
        {
            "kind": "missing_file",
            "file": "docs/A-1.mark.md",
            "id": "A-1",
            "key": None,
            "detail": "../files/missing.mp4",
        }
    ]
    assert snapshot_tree(root) == before


def test_normal_when_preset_matches_nothing(
    make_workspace: MakeWorkspace, make_item: MakeItem, valid_settings: dict[str, object], call_tool: CallTool
) -> None:
    """どの項目にも該当しないプリセットを警告に返却し、ok を偽にしない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", tags=tags("画面")),
        bodies={"A-1.mark.md": "資料の本文\n"},
        settings=with_presets(
            valid_settings,
            {"name": "画面の設計", "filter": eq("画面")},
            {"name": "古い分類", "filter": eq("廃止したタグ")},
        ),
    )
    # 実行
    result = call_tool("check", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert (result.data["ok"], result.data["problems"]) == (True, [])
    assert len(as_list(result.data["warnings"])) == 1
    warning = as_dict(as_list(result.data["warnings"])[0])
    assert (warning["kind"], warning["file"], warning["key"]) == ("empty_preset", ".mindstella/config.yaml", "presets[1]")
    assert as_str(warning["detail"]).startswith("古い分類:")


def test_normal_when_user_choice_mismatch(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
) -> None:
    """案に無い記号を選んだ利用者の選択と、決定済みなのに持つ利用者の選択を検出する（正常系）。"""
    # 準備
    option_a = {"key": "A", "content": "案 A"}
    option_b = {"key": "B", "content": "案 B"}
    chosen_at = "2026-11-01T00:00:00+00:00"
    root = make_workspace(
        make_item("D-1", options=[option_a, option_b], user_choice={"key": "Z", "at": chosen_at}),
        make_item(
            "D-2",
            status="決定済み",
            options=[{**option_a, "adopted": True}, option_b],
            user_choice={"key": "B", "at": chosen_at},
        ),
        make_item("D-3", options=[option_a, option_b], user_choice={"key": "B", "at": chosen_at}),
    )
    before = snapshot_tree(root)
    # 実行
    result = call_tool("check", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["ok"] is False
    problems = [row for row in as_dicts(result.data["problems"]) if row["kind"] == "decision_state"]
    assert [(as_dict(row)["id"], as_dict(row)["key"]) for row in problems] == [
        ("D-1", "items[0].user_choice"),
        ("D-2", "items[1].user_choice"),
    ]
    assert "Z" in as_str(as_dict(problems[0])["detail"])
    assert "adopt" in as_str(as_dict(problems[1])["detail"])
    assert all(row["id"] != "D-3" for row in as_dicts(result.data["problems"]))
    assert snapshot_tree(root) == before


# 列 スキル・効き方 の表を、意味の列に表に無い列名 説明 を指定した用語集の表のマーカーで囲んだ資料の本文
GLOSSARY_MISSING_COLUMN_BODY = (
    '<!-- glossary: {"term": {"column": "スキル"}, "meaning": {"column": "説明"}} -->\n\n'
    "| スキル | 効き方 |\n| --- | --- |\n| 眠気のスキル | 相手を眠らせる |\n\n<!-- /glossary -->\n"
)


def test_normal_when_glossary_table_column_missing(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool
) -> None:
    """用語集の表のマーカーが指定した列が表に無い資料を glossary_table で返す（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.mark.md"), bodies={"A-1.mark.md": GLOSSARY_MISSING_COLUMN_BODY}
    )
    # 実行
    result = call_tool("check", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["ok"] is False
    found = [row for row in as_dicts(result.data["problems"]) if row["kind"] == "glossary_table"]
    assert [(as_dict(row)["file"], as_dict(row)["id"], as_dict(row)["key"]) for row in found] == [("docs/A-1.mark.md", "A-1", "glossary[1]")]
    assert "説明" in as_str(as_dict(found[0])["detail"])


def test_normal_when_external_doc_missing(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace) -> None:
    """外部の資料が指す文書が無ければ `missing_external` を返却する（正常系）。"""
    # 準備
    world = make_external_world()
    root = make_workspace(external_item("A-1", EXT_DOC_PATH), external_item("A-2", "content/scripts/none.mark.md"))
    # 実行
    result = world.server.call("check", workspace=str(root))
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["ok"] is False
    assert _problem_keys(as_dicts(result.data["problems"])) == {("missing_external", ".mindstella/docs.yaml", "A-2", "items[1].external")}
    assert [warning for warning in as_dicts(result.data["warnings"]) if warning["key"] == "items[0].external"] == []


def test_normal_when_external_unchecked(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace) -> None:
    """project-index に届かなければ、外部の資料を `external_unchecked` の警告にする（正常系）。"""
    # 準備
    world = make_external_world(start_pi=False)
    root = make_workspace(external_item("A-1"))
    # 実行
    result = world.server.call("check", workspace=str(root))
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert (result.data["ok"], result.data["problems"]) == (True, [])
    assert [(warning["kind"], warning["file"], warning["key"]) for warning in as_dicts(result.data["warnings"])] == [
        ("external_unchecked", ".mindstella/docs.yaml", "items[0].external")
    ]


def test_normal_when_converted_external_doc(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace) -> None:
    """変換で表示する外部の資料は `content` の置き換えで直コミットの可否を確認し、変換に失敗する資料は `external_without_body` の警告にする（正常系）。"""
    # 準備
    world = make_external_world()
    root = make_workspace(external_item("A-1", EXT_PROMPT_PATH), external_item("A-2", EXT_BROKEN_PROMPT_PATH))
    conversion_error = as_dict(world.fetch_doc(EXT_BROKEN_PROMPT_PATH)["conversionError"])
    # 実行
    result = world.server.call("check", workspace=str(root))
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert (result.data["ok"], result.data["problems"]) == (True, [])
    warnings = as_dicts(result.data["warnings"])
    found = [warning for warning in warnings if warning["key"] in ("items[0].external", "items[1].external")]
    assert [(warning["kind"], warning["file"], warning["key"]) for warning in found] == [
        ("external_without_body", ".mindstella/docs.yaml", "items[1].external")
    ]
    detail = as_str(found[0]["detail"])
    assert "A-2" in detail
    assert as_str(conversion_error["detail"]) in detail
