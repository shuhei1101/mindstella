"""保存待ちの編集の追加（POST /api/edits）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
import yaml

from external_source_fixtures import external_item
from json_values import as_dict, as_dicts, as_list, as_str
from rule_file_helpers import LOCAL_RULE_FILE, WORKSPACE_RULE_FILE, link_original
from workspace_fixtures import DEFAULT_TIMESTAMP, RECORD_DIR

from .applied_claude_md_helpers import link_file, target_of, write_file
from .http_helpers import http_request, post_json

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .applied_claude_md_helpers import HomeServer
    from .fixture_types import MakeEdit, MakeItem, MakeWorkspace, SnapshotTree, WriteEdits
    from .register_helpers import LockFiles

# 保存待ちの編集の追加のパス
EDITS_PATH = "/api/edits"

# 別のサイトのページから送信する送信元
FOREIGN_ORIGIN = {"Origin": "https://attacker.example"}


def _read_edits(root: Path) -> dict[str, object]:
    """ワークスペースの edits.yaml を読み込む。"""
    return as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "edits.yaml").read_text(encoding="utf-8"))))


def _edits_path(root: Path) -> Path:
    """ワークスペースの edits.yaml のパスを返却する。"""
    return root / RECORD_DIR / "edits.yaml"


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    snapshot_tree: SnapshotTree,
) -> None:
    """項目のキーの編集を溜め、項目と変更履歴は書き換えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", answer=""))
    url = serve_preview(root)
    before = snapshot_tree(root)
    # 実行
    result = post_json(
        url,
        EDITS_PATH,
        {"op": "set", "target": "D-1", "key": "answer", "value": "ゴールはフェーズごとに 1 つ持つ"},
    )
    # 検証
    assert result.status == 201
    payload = result.json()
    assert (payload["id"], payload["target"], payload["count"]) == ("E-1", "D-1", 1)
    saved = _read_edits(root)
    assert saved["seq"] == 1
    edit = as_dict(as_list(saved["items"])[0])
    assert (edit["id"], edit["before"], edit["base"]) == ("E-1", "", DEFAULT_TIMESTAMP)
    after = snapshot_tree(root)
    changed = {name for name in set(before) | set(after) if before.get(name) != after.get(name)}
    assert changed == {f"{RECORD_DIR}/edits.yaml"}


def test_normal_when_same_key(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    serve_preview: Callable[[Path], str],
) -> None:
    """同じ項目の同じキーへの編集は、新規の値で書き換えて 1 件のままにする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    created = "2026-10-02T00:00:00+00:00"
    write_edits(root, make_edit("E-1", value="案 A", before="元", created=created))
    url = serve_preview(root)
    # 実行
    result = post_json(
        url, EDITS_PATH, {"op": "set", "target": "D-1", "key": "answer", "value": "案 B"}
    )
    # 検証
    assert result.status == 200
    payload = result.json()
    assert (payload["id"], payload["count"]) == ("E-1", 1)
    edit = as_dict(as_list(_read_edits(root)["items"])[0])
    assert (edit["value"], edit["created"], edit["before"], edit["base"]) == (
        "案 B",
        created,
        "元",
        DEFAULT_TIMESTAMP,
    )


def test_normal_when_back_to_current(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    serve_preview: Callable[[Path], str],
) -> None:
    """今の値と同じ値に戻した編集は除外し、id は null で返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("T-1", status="未着手"))
    write_edits(
        root,
        make_edit("E-1", target="T-1", key="status", value="中止", before="未着手"),
    )
    url = serve_preview(root)
    # 実行
    result = post_json(
        url, EDITS_PATH, {"op": "set", "target": "T-1", "key": "status", "value": "未着手"}
    )
    # 検証
    assert result.status == 200
    payload = result.json()
    assert (payload["id"], payload["count"]) == (None, 0)
    assert _read_edits(root)["items"] == []


def test_normal_when_item_add(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """追加する項目に仮の ID を振って溜め、その後のキーの変更は同じ 1 件を書き換える（正常系）。"""
    # 準備
    root = make_workspace(make_item("T-1"))
    url = serve_preview(root)
    # 実行
    first = post_json(
        url,
        EDITS_PATH,
        {"op": "item-add", "key": "tasks", "value": {"title": "画面を作る", "status": "未着手"}},
    )
    second = post_json(
        url,
        EDITS_PATH,
        {
            "op": "item-add",
            "target": "new-1",
            "key": "tasks",
            "value": {"title": "画面を作る", "status": "進行中"},
        },
    )
    # 検証
    assert first.status == 201
    assert first.json()["target"] == "new-1"
    assert second.status == 200
    assert second.json()["count"] == 1
    saved = _read_edits(root)
    assert saved["new_seq"] == 1
    assert [(e["target"], e["op"], as_dict(e["value"])["status"]) for e in as_dicts(saved["items"])] == [
        ("new-1", "item-add", "進行中")
    ]
    tasks = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "tasks.yaml").read_text(encoding="utf-8"))))
    assert [item["id"] for item in as_dicts(tasks["items"])] == ["T-1"]


def test_normal_when_item_remove(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    serve_preview: Callable[[Path], str],
) -> None:
    """削除を溜め、同じ項目へのほかの編集は残し、取り消すと削除だけが除外される（正常系）。"""
    # 準備
    root = make_workspace(make_item("N-1"))
    write_edits(root, make_edit("E-1", target="N-1", key="title", value="新しい題", before="N-1の題"))
    url = serve_preview(root)
    # 実行
    result = post_json(url, EDITS_PATH, {"op": "item-remove", "target": "N-1"})
    saved_with_remove = as_dicts(_read_edits(root)["items"])
    cancel = http_request(url, f"{EDITS_PATH}/E-2", method="DELETE")
    # 検証
    assert result.status == 201
    payload = result.json()
    assert (payload["id"], payload["count"]) == ("E-2", 2)
    assert [edit["id"] for edit in saved_with_remove] == ["E-1", "E-2"]
    notes = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "notes.yaml").read_text(encoding="utf-8"))))
    assert [item["id"] for item in as_dicts(notes["items"])] == ["N-1"]
    assert cancel.status == 200
    assert [edit["id"] for edit in as_dicts(_read_edits(root)["items"])] == ["E-1"]


def test_normal_when_setting(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    valid_settings: dict[str, object],
) -> None:
    """設定のキーの編集を溜め、config.yaml は書き換えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), settings={**valid_settings, "summary": "話し合い"})
    url = serve_preview(root)
    config_before = (root / RECORD_DIR / "config.yaml").read_bytes()
    # 実行
    result = post_json(
        url,
        EDITS_PATH,
        {"op": "setting", "target": "settings", "key": "summary", "value": "画面の編集"},
    )
    # 検証
    assert result.status == 201
    edit = as_dict(as_list(_read_edits(root)["items"])[0])
    assert edit["before"] == "話し合い"
    assert edit["base"] is None
    assert (root / RECORD_DIR / "config.yaml").read_bytes() == config_before


def test_error_when_key_not_editable(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """ID・更新者など編集できないキーと、空のタイトルは溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    # 実行
    not_editable = post_json(
        url, EDITS_PATH, {"op": "set", "target": "D-1", "key": "updated_by", "value": "user"}
    )
    blank_title = post_json(
        url, EDITS_PATH, {"op": "set", "target": "D-1", "key": "title", "value": "  "}
    )
    # 検証
    assert not_editable.status == 400
    assert "updated_by" in as_str(not_editable.json()["detail"])
    assert blank_title.status == 400
    assert "title" in as_str(blank_title.json()["detail"])
    assert not _edits_path(root).exists()


def test_error_when_origin_mismatch(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """別のサイトのページからは溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    # 実行
    result = post_json(
        url,
        EDITS_PATH,
        {"op": "set", "target": "D-1", "key": "answer", "value": "答え"},
        headers=FOREIGN_ORIGIN,
    )
    # 検証
    assert result.status == 403
    assert not _edits_path(root).exists()


def test_error_when_target_not_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """ワークスペースに無い項目へは溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    # 実行
    result = post_json(
        url, EDITS_PATH, {"op": "set", "target": "D-99", "key": "answer", "value": "答え"}
    )
    # 検証
    assert result.status == 404
    assert "D-99" in as_str(result.json()["detail"])
    assert not _edits_path(root).exists()


def test_error_when_target_removing(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    serve_preview: Callable[[Path], str],
) -> None:
    """削除を溜めた項目のキーは溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("N-1"))
    write_edits(
        root, make_edit("E-1", target="N-1", op="item-remove", key=None, value=None, before=None)
    )
    url = serve_preview(root)
    before = _edits_path(root).read_bytes()
    # 実行
    result = post_json(
        url, EDITS_PATH, {"op": "set", "target": "N-1", "key": "title", "value": "画面の形"}
    )
    # 検証
    assert result.status == 409
    assert "削除" in as_str(result.json()["detail"])
    assert _edits_path(root).read_bytes() == before


def test_error_when_not_json(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """フォームの形式の本文は溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    # 実行
    result = http_request(
        url,
        EDITS_PATH,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body="op=set&target=D-1",
    )
    # 検証
    assert result.status == 415
    assert not _edits_path(root).exists()


def test_normal_when_adopt_added_option(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """溜めた案の追加を、そのまま採用する切り替えで指して溜める（正常系）。"""
    # 準備
    options = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]
    root = make_workspace(make_item("D-1", options=options))
    url = serve_preview(root)
    # 実行
    added = post_json(
        url,
        EDITS_PATH,
        {
            "op": "option-add",
            "target": "D-1",
            "key": "C",
            "value": {"content": "ゴールはフェーズごとに 1 つ持つ"},
        },
    )
    adopted = post_json(
        url, EDITS_PATH, {"op": "adopt", "target": "D-1", "key": "C", "value": "C"}
    )
    # 検証
    assert added.status == 201
    assert adopted.status == 201
    assert adopted.json()["count"] == 2
    assert [(e["id"], e["op"], e["key"]) for e in as_dicts(_read_edits(root)["items"])] == [
        ("E-1", "option-add", "C"),
        ("E-2", "adopt", "C"),
    ]
    decisions = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "decisions.yaml").read_text(encoding="utf-8"))))
    decision = as_dict(as_list(decisions["items"])[0])
    assert [option["key"] for option in as_dicts(decision["options"])] == ["A", "B"]
    assert not any(option.get("adopted") for option in as_dicts(decision["options"]))


def test_normal_when_item_add_with_options(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """追加する検討事項の案を、同じ `item-add` の `value` の `options` で溜める（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    # 実行
    first = post_json(
        url,
        EDITS_PATH,
        {"op": "item-add", "key": "decisions", "value": {"title": "保存の単位", "status": "未決定"}},
    )
    second = post_json(
        url,
        EDITS_PATH,
        {
            "op": "item-add",
            "target": "new-1",
            "key": "decisions",
            "value": {
                "title": "保存の単位",
                "status": "決定済み",
                "options": [
                    {"key": "A", "content": "項目ごと"},
                    {"key": "B", "content": "まとめて", "adopted": True},
                ],
            },
        },
    )
    # 検証
    assert first.status == 201
    assert first.json()["target"] == "new-1"
    assert second.status == 200
    assert second.json()["count"] == 1
    saved = _read_edits(root)
    assert [(e["target"], e["op"]) for e in as_dicts(saved["items"])] == [("new-1", "item-add")]
    value = as_dict(as_dicts(saved["items"])[0]["value"])
    assert value["options"] == [
        {"key": "A", "content": "項目ごと"},
        {"key": "B", "content": "まとめて", "adopted": True},
    ]
    assert "A" not in value
    assert "B" not in value
    decisions = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "decisions.yaml").read_text(encoding="utf-8"))))
    assert [item["id"] for item in as_dicts(decisions["items"])] == ["D-1"]


def test_error_when_item_add_options_duplicated(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """追加する検討事項の `options` に同じ記号の案が 2 つあると、何も溜めずに 400 を返却する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    # 実行
    response = post_json(
        url,
        EDITS_PATH,
        {
            "op": "item-add",
            "key": "decisions",
            "value": {
                "title": "保存の単位",
                "options": [
                    {"key": "A", "content": "項目ごと"},
                    {"key": "A", "content": "まとめて"},
                ],
            },
        },
    )
    # 検証
    assert response.status == 400
    detail = as_str(response.json()["detail"])
    assert "options" in detail
    assert "A" in detail
    assert not _edits_path(root).exists()


def test_normal_when_main_tag_edited(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """タグの主題を変えた `tags` の編集を溜め、同じ名前のタグが重なる `tags` は溜めない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", tags=[{"name": "データ", "main": True}, {"name": "画面"}])
    )
    decisions_path = root / RECORD_DIR / "decisions.yaml"
    decisions_before = decisions_path.read_text(encoding="utf-8")
    url = serve_preview(root)
    # 実行
    first = post_json(
        url,
        EDITS_PATH,
        {
            "op": "set",
            "target": "D-1",
            "key": "tags",
            "value": [{"name": "データ"}, {"name": "画面", "main": True}],
        },
    )
    saved_first = _read_edits(root)
    second = post_json(
        url,
        EDITS_PATH,
        {
            "op": "set",
            "target": "D-1",
            "key": "tags",
            "value": [{"name": "画面"}, {"name": "画面", "main": True}],
        },
    )
    # 検証
    assert first.status == 201
    edit = as_dict(as_list(saved_first["items"])[0])
    assert (edit["id"], edit["value"], edit["before"]) == (
        "E-1",
        [{"name": "データ"}, {"name": "画面", "main": True}],
        [{"name": "データ", "main": True}, {"name": "画面"}],
    )
    assert second.status == 400
    detail = as_str(second.json()["detail"])
    assert "tags" in detail
    assert "画面" in detail
    assert _read_edits(root) == saved_first
    assert decisions_path.read_text(encoding="utf-8") == decisions_before


def test_normal_when_local_rule(
    make_workspace: MakeWorkspace,
    serve_preview: Callable[[Path], str],
) -> None:
    """ワークスペースの直下の CLAUDE.local.md の本文の編集を溜め、CLAUDE.local.md は書き換えない（正常系）。"""
    # 準備
    root = make_workspace()
    local_rule = (
        "# ローカルルール\n\n"
        "| 区分 | ルール | 削除条件 |\n"
        "| --- | --- | --- |\n"
        "| 検討事項 | 案は 3 つまで | D-1 を決めた |\n"
    )
    (root / LOCAL_RULE_FILE).write_text(local_rule, encoding="utf-8")
    url = serve_preview(root)
    # 実行
    result = post_json(
        url,
        EDITS_PATH,
        {
            "op": "set",
            "target": "local-rule",
            "key": "body",
            "value": local_rule + "| 図 | 図は左から右へ描く | S-1 を終えた |\n",
        },
    )
    # 検証
    assert result.status == 201
    payload = result.json()
    assert (payload["target"], payload["count"]) == ("local-rule", 1)
    edit = as_dict(as_list(_read_edits(root)["items"])[0])
    assert edit["before"] == local_rule
    assert edit["base"] is None
    assert edit["file"] == {"real_path": str(root / LOCAL_RULE_FILE)}
    assert (root / LOCAL_RULE_FILE).read_text(encoding="utf-8") == local_rule


def _workspace_rule(home: Path, outside: Path) -> tuple[Path, str]:
    """直下の CLAUDE.md が指すワークスペースルールの原本と、その向け先。"""
    return link_original(home / "ws", outside), "workspace-rule"


def _ancestor(home: Path, outside: Path) -> tuple[Path, str]:
    """上のフォルダの CLAUDE.md が指す原本と、その向け先。"""
    original = write_file(outside / "ancestor.md", "- 用語をそろえる\n")
    link_file(home / "CLAUDE.md", original)
    return original, target_of(original)


def _large_ancestor(home: Path, outside: Path) -> tuple[Path, str]:
    """本文が 1 MiB の、上のフォルダの CLAUDE.md が指す原本と、その向け先。"""
    original, target = _ancestor(home, outside)
    original.write_text("a" * (1024 * 1024 - 1) + "\n", encoding="utf-8")
    return original, target


@pytest.mark.parametrize(
    "place",
    [
        pytest.param(_workspace_rule, id="workspace-rule"),
        pytest.param(_ancestor, id="ancestor"),
        pytest.param(_large_ancestor, id="large-ancestor"),
    ],
)
def test_normal_when_claude_md(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    home_server: HomeServer,
    snapshot_tree: SnapshotTree,
    place: Callable[[Path, Path], tuple[Path, str]],
) -> None:
    """ワークスペースルールと上のフォルダの CLAUDE.md の編集を、実体のパスとともに溜める（正常系）。"""
    # 準備
    root = make_workspace(name="home/ws")
    original, target = place(home_server.home, tmp_path / "outside")
    body = original.read_text(encoding="utf-8")
    url = home_server.serve(root)
    before = snapshot_tree(tmp_path / "outside")
    links = {path: path.readlink() for path in (home_server.home / "CLAUDE.md", root / WORKSPACE_RULE_FILE) if path.is_symlink()}
    # 実行
    result = post_json(url, EDITS_PATH, {"op": "set", "target": target, "key": "body", "value": f"{body}- 追加した決まり\n"})
    # 検証
    assert result.status == 201, result.text
    assert (result.json()["target"], result.json()["count"]) == (target, 1)
    edit = as_dict(as_list(_read_edits(root)["items"])[0])
    assert (edit["before"], edit["base"], edit["file"]) == (body, None, {"real_path": str(original)})
    assert snapshot_tree(tmp_path / "outside") == before
    assert {path: path.readlink() for path in links} == links


def _locked_ancestor(root: Path, lock_files: LockFiles) -> tuple[Path, str]:
    """書き込む権限の無い、上のフォルダの CLAUDE.md。"""
    path = write_file(root.parent / "CLAUDE.md")
    lock_files(path)
    return path, target_of(path)


def _broken_local(root: Path, _lock_files: LockFiles) -> tuple[Path, str]:
    """リンク先の無いリンクの、直下の CLAUDE.local.md。"""
    return link_file(root / LOCAL_RULE_FILE, root / "missing.md"), "local-rule"


def _missing_workspace_rule(root: Path, _lock_files: LockFiles) -> tuple[Path, str]:
    """配置していない、直下の CLAUDE.md。"""
    return root / WORKSPACE_RULE_FILE, "workspace-rule"


@pytest.mark.parametrize(
    "place",
    [
        pytest.param(_locked_ancestor, id="locked"),
        pytest.param(_broken_local, id="broken-link"),
        pytest.param(_missing_workspace_rule, id="missing"),
    ],
)
def test_error_when_claude_md_not_writable(
    make_workspace: MakeWorkspace,
    home_server: HomeServer,
    lock_files: LockFiles,
    snapshot_tree: SnapshotTree,
    place: Callable[[Path, LockFiles], tuple[Path, str]],
) -> None:
    """編集できない CLAUDE.md への編集は溜めず、ファイルも作らない（異常系）。"""
    # 準備
    root = make_workspace(name="home/ws")
    path, target = place(root, lock_files)
    url = home_server.serve(root)
    before = snapshot_tree(home_server.home)
    # 実行
    result = post_json(url, EDITS_PATH, {"op": "set", "target": target, "key": "body", "value": "# 書き換えた本文\n"})
    # 検証
    assert result.status == 409
    detail = as_str(result.json()["detail"])
    assert str(path) in detail
    assert "編集できません" in detail
    assert not _edits_path(root).exists()
    assert not (root / "missing.md").exists()
    assert snapshot_tree(home_server.home) == before


def test_error_when_same_real_file(
    make_workspace: MakeWorkspace, make_edit: MakeEdit, write_edits: WriteEdits, home_server: HomeServer
) -> None:
    """同じ実体への編集が既にあれば溜めない（異常系）。"""
    # 準備
    root = make_workspace(name="home/ws")
    rule = write_file(root / WORKSPACE_RULE_FILE)
    link_file(root / LOCAL_RULE_FILE, rule)
    write_edits(
        root,
        make_edit(
            "E-1",
            target="local-rule",
            key="body",
            value="# 書き換えた本文\n",
            before="# 決まり\n",
            base=None,
            file={"real_path": str(rule)},
        ),
    )
    url = home_server.serve(root)
    # 実行
    result = post_json(
        url, EDITS_PATH, {"op": "set", "target": "workspace-rule", "key": "body", "value": "# 別の本文\n"}
    )
    # 検証
    assert result.status == 409
    detail = as_str(result.json()["detail"])
    assert str(rule) in detail
    assert "保存待ち" in detail
    assert [edit["id"] for edit in as_dicts(_read_edits(root)["items"])] == ["E-1"]


def test_error_when_claude_md_not_listed(tmp_path: Path, make_workspace: MakeWorkspace, home_server: HomeServer) -> None:
    """適用されていない CLAUDE.md への編集は 404 にし、本文を漏らさない（異常系）。"""
    # 準備
    root = make_workspace(name="home/ws")
    outside = write_file(tmp_path / "outside" / "CLAUDE.md", "- 適用されない決まり\n")
    url = home_server.serve(root)
    # 実行
    result = post_json(
        url, EDITS_PATH, {"op": "set", "target": target_of(outside), "key": "body", "value": "# 書き換えた本文\n"}
    )
    # 検証
    assert result.status == 404
    assert "適用されない決まり" not in result.text
    assert not _edits_path(root).exists()
    assert outside.read_text(encoding="utf-8") == "- 適用されない決まり\n"


def test_error_when_external_doc(make_workspace: MakeWorkspace, serve_preview: Callable[[Path], str]) -> None:
    """外部の資料への編集を断る（異常系）。"""
    # 準備
    root = make_workspace(external_item("A-1"))
    url = serve_preview(root)
    # 実行
    body = post_json(url, EDITS_PATH, {"target": "A-1", "op": "set", "key": "body", "value": "書き換えた本文"})
    title = post_json(url, EDITS_PATH, {"target": "A-1", "op": "set", "key": "title", "value": "別のタイトル"})
    # 検証
    assert body.status == 400
    assert "A-1" in as_str(body.json()["detail"])
    assert "外部の資料" in as_str(body.json()["detail"])
    assert title.status == 400
    assert "外部の資料" in as_str(title.json()["detail"])
    assert not _edits_path(root).exists()
