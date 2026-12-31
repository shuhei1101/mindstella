"""settings_update.py（設定の更新の引数の確認・設定の置き換え・書き込み）の単体テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
import yaml
from mindstella.features.records import settings_update
from mindstella.shared.errors import ArgumentError, SchemaMismatchError, WriteFailedError

from json_values import as_dict
from mindstella.shared import errors, store
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from fixture_types import FailingReplace, MakeItem, MakeWorkspace, SnapshotTree


def test_validate_settings_input() -> None:
    """書き換えられるキーだけなら通す（正常系）。"""
    # 準備
    settings = {"summary": "題", "links": None}
    # 実行・検証
    settings_update.validate_settings_input(settings)


@pytest.mark.parametrize(
    "settings",
    [
        pytest.param({}, id="empty"),
        pytest.param({"field": "システム開発"}, id="not_editable_key"),
        pytest.param({"summary": None}, id="required_key_null"),
        pytest.param({"tags": []}, id="tags_removed"),
        pytest.param({"mdmark": {"version": "v0.13.0", "theme": {}}}, id="mdmark_unknown_key"),
        pytest.param({"mdmark": None}, id="mdmark_null"),
    ],
)
def test_validate_settings_input_when_bad_key(settings: dict[str, object]) -> None:
    """書き換えられないキー・必須のキーの null を弾く（異常系）。"""
    # 実行・検証
    with pytest.raises(SchemaMismatchError):
        settings_update.validate_settings_input(settings)


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        pytest.param({"summary": "題", "playbooks": ["壁打ち"]}, "playbooks", id="playbooks"),
        pytest.param({"goal": None}, "goal", id="goal_null"),
        pytest.param({"phases": [], "categories": []}, "phases.*categories|categories.*phases", id="phases_categories"),
    ],
)
def test_validate_settings_input_when_removed_key(settings: dict[str, object], message: str) -> None:
    """削除したキーは引数の誤り（異常系）。"""
    # 実行・検証
    with pytest.raises(ArgumentError, match=message) as raised:
        settings_update.validate_settings_input(settings)
    assert raised.value.argument == "settings"


def test_validate_settings_input_when_mdmark_map() -> None:
    """図の種類を引き渡せる（正常系）。"""
    # 準備
    settings = {"mdmark": {"map": {"kinds": {"question": {"shape": "rect"}}, "lines": {}}}}
    # 実行・検証
    settings_update.validate_settings_input(settings)


@pytest.mark.parametrize(
    "media",
    [
        pytest.param({"max-height": "60%"}, id="max_height"),
        pytest.param({}, id="empty"),
    ],
)
def test_validate_settings_input_when_mdmark_media(media: dict[str, object]) -> None:
    """動画と画像の高さの上限を引き渡せる（正常系）。"""
    # 準備
    settings: dict[str, object] = {"mdmark": {"media": media}}
    # 実行・検証
    settings_update.validate_settings_input(settings)


def test_merge_settings() -> None:
    """引き渡したキーだけを置き換え、null で削除し、並びを保つ（正常系）。"""
    # 準備
    current: dict[str, object] = {"summary": "前の題名", "links": [], "history_limit": 3}
    settings: dict[str, object] = {"summary": "新しい題名", "links": None, "description": "概要", "history_limit": 3}
    # 実行
    merged, changed = settings_update.merge_settings(store.as_settings(current), settings)
    # 検証
    assert merged == {"summary": "新しい題名", "history_limit": 3, "description": "概要"}
    assert list(merged) == ["summary", "history_limit", "description"]
    assert changed == ["summary", "links", "description"]
    # 引き渡した設定そのものは書き換えない
    assert "links" in current


def test_merge_settings_when_mdmark() -> None:
    """mdmark は version だけを置き換え、移し替えが書き込んだ map を残す（正常系）。"""
    # 準備
    current: dict[str, object] = {"summary": "題名", "mdmark": {"version": "latest", "map": {"kinds": {"llm": {}}}}}
    # 実行
    merged, changed = settings_update.merge_settings(
        store.as_settings(current), {"mdmark": {"version": "v0.13.0"}}
    )
    # 検証
    assert merged.get("mdmark") == {"version": "v0.13.0", "map": {"kinds": {"llm": {}}}}
    assert changed == ["mdmark"]


def test_merge_settings_when_mdmark_map() -> None:
    """mdmark.map を丸ごと置き換え、version を残す（正常系）。"""
    # 準備
    current: dict[str, object] = {"summary": "題名", "mdmark": {"version": "v0.13.0", "map": {"kinds": {"llm": {}}}}}
    new_map = {"kinds": {"question": {"shape": "rect"}}}
    # 実行
    merged, changed = settings_update.merge_settings(store.as_settings(current), {"mdmark": {"map": new_map}})
    # 検証
    assert merged.get("mdmark") == {"version": "v0.13.0", "map": new_map}
    assert changed == ["mdmark"]


@pytest.mark.parametrize(
    "media",
    [
        pytest.param({"max-height": "30%"}, id="max_height"),
        pytest.param({}, id="empty"),
    ],
)
def test_merge_settings_when_mdmark_media(media: dict[str, object]) -> None:
    """mdmark.media を丸ごと置き換え、version と map を残す（正常系）。"""
    # 準備
    kept: dict[str, object] = {"version": "v0.17.0", "map": {"kinds": {"llm": {}}}}
    current: dict[str, object] = {"summary": "題名", "mdmark": {**kept, "media": {"max-height": "60%"}}}
    # 実行
    merged, changed = settings_update.merge_settings(store.as_settings(current), {"mdmark": {"media": media}})
    # 検証
    assert merged.get("mdmark") == {**kept, "media": media}
    assert changed == ["mdmark"]


@pytest.mark.parametrize(
    ("current", "given", "expected"),
    [
        pytest.param(None, {"enabled": True}, {"enabled": True}, id="added"),
        pytest.param({"enabled": True}, {"enabled": False}, {"enabled": False}, id="replaced"),
        pytest.param({"enabled": True}, None, None, id="removed"),
    ],
)
def test_merge_settings_when_feedback_check(
    current: dict[str, object] | None, given: dict[str, object] | None, expected: dict[str, object] | None
) -> None:
    """指摘の登録漏れの確認を丸ごと置き換え、null で削除する（正常系）。"""
    # 準備
    settings: dict[str, object] = {"summary": "題名", **({} if current is None else {"feedback_check": current})}
    # 実行
    merged, changed = settings_update.merge_settings(store.as_settings(settings), {"feedback_check": given})
    # 検証
    assert merged.get("feedback_check") == expected
    assert changed == ["feedback_check"]


@pytest.mark.parametrize(
    "feedback_check",
    [
        pytest.param(True, id="bool"),
        pytest.param({}, id="empty"),
        pytest.param({"enabled": "yes"}, id="text"),
        pytest.param({"enabled": True, "x": 1}, id="unknown_key"),
    ],
)
def test_save_settings_when_feedback_check_invalid(
    make_workspace: MakeWorkspace, snapshot_tree: SnapshotTree, feedback_check: object
) -> None:
    """指摘の登録漏れの確認の値がスキーマに合わなければ書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    settings: dict[str, object] = {**workspace.settings, "feedback_check": feedback_check}
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as raised:
        settings_update.save_settings(workspace, store.as_settings(settings))
    assert any(line.startswith("config.yaml: feedback_check") for line in raised.value.lines)
    assert snapshot_tree(root) == before


def test_save_settings(make_workspace: MakeWorkspace) -> None:
    """設定を書き込み、一時ファイルを残さない（正常系）。"""
    # 準備
    root = make_workspace()
    workspace = store.load_workspace(root)
    settings: dict[str, object] = {"summary": "新しい題名", "links": []}
    # 実行
    files = settings_update.save_settings(workspace, store.as_settings(settings))
    # 検証
    assert files == [".mindstella/config.yaml"]
    assert cast("object", yaml.safe_load((root / RECORD_DIR / "config.yaml").read_text(encoding="utf-8"))) == settings
    assert list(root.rglob("*.tmp")) == []


def test_save_settings_when_settings_unchanged(make_workspace: MakeWorkspace) -> None:
    """設定が変わらないときは書き込まない（正常系）。"""
    # 準備
    root = make_workspace()
    workspace = store.load_workspace(root)
    config_path = root / RECORD_DIR / "config.yaml"
    config_before = config_path.read_text(encoding="utf-8")
    # 実行
    files = settings_update.save_settings(workspace, workspace.settings)
    # 検証
    assert files == []
    assert config_path.read_text(encoding="utf-8") == config_before


def test_save_settings_when_schema_mismatch(
    make_workspace: MakeWorkspace, snapshot_tree: SnapshotTree
) -> None:
    """スキーマに合わない設定は書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    settings: dict[str, object] = {"summary": "題名", "links": [], "history_limit": -1}
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as raised:
        settings_update.save_settings(workspace, store.as_settings(settings))
    assert any(line.startswith("config.yaml: history_limit") for line in raised.value.lines)
    assert snapshot_tree(root) == before


@pytest.mark.parametrize("tag", [pytest.param("v0.16.0", id="last"), pytest.param("v0.13.0", id="older")])
def test_save_settings_when_mdmark_tag_unsupported(
    make_workspace: MakeWorkspace, snapshot_tree: SnapshotTree, tag: str
) -> None:
    """受け付けるタグより前の mdmark のバージョンに変える設定は記載しない（異常系）。"""
    # 準備
    root = make_workspace()
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    settings: dict[str, object] = {**workspace.settings, "mdmark": {"version": tag}}
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as raised:
        settings_update.save_settings(workspace, store.as_settings(settings))
    assert any(
        line.startswith("config.yaml: mdmark.version: ") and "v0.16.0 より後のタグか latest" in line
        for line in raised.value.lines
    )
    assert snapshot_tree(root) == before


@pytest.mark.parametrize(
    "media",
    [
        pytest.param({"max-height": "0%"}, id="zero"),
        pytest.param({"max-height": "101%"}, id="over"),
        pytest.param({"max-height": "400px"}, id="px"),
        pytest.param({"max-height": 40}, id="number"),
        pytest.param({"width": "50%"}, id="unknown_key"),
    ],
)
def test_save_settings_when_mdmark_media_invalid(
    make_workspace: MakeWorkspace, snapshot_tree: SnapshotTree, media: dict[str, object]
) -> None:
    """高さの上限がスキーマに合わない設定は記載しない（異常系）。"""
    # 準備
    root = make_workspace()
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    settings: dict[str, object] = {**workspace.settings, "mdmark": {"media": media}}
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as raised:
        settings_update.save_settings(workspace, store.as_settings(settings))
    assert any(line.startswith("config.yaml: mdmark.media") for line in raised.value.lines)
    assert snapshot_tree(root) == before


def test_save_settings_when_unsupported_tag_kept(make_workspace: MakeWorkspace) -> None:
    """`mdmark.version` を変えない書き込みは、残った受け付けないタグを拒まない（正常系）。"""
    # 準備
    root = make_workspace()
    config_path = root / RECORD_DIR / "config.yaml"
    config = as_dict(cast("object", yaml.safe_load(config_path.read_text(encoding="utf-8"))))
    config["mdmark"] = {"version": "v0.16.0"}
    config_path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
    workspace = store.load_workspace(root)
    settings: dict[str, object] = {**workspace.settings, "summary": "新しい題名"}
    # 実行
    files = settings_update.save_settings(workspace, store.as_settings(settings))
    # 検証
    assert files == [".mindstella/config.yaml"]
    written = as_dict(cast("object", yaml.safe_load(config_path.read_text(encoding="utf-8"))))
    assert written["summary"] == "新しい題名"
    assert written["mdmark"] == {"version": "v0.16.0"}


def test_save_settings_when_replace_fails(
    make_workspace: MakeWorkspace,
    snapshot_tree: SnapshotTree,
    failing_replace: FailingReplace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """置き換えに失敗したら一時ファイルを残さない（異常系）。"""
    # 準備
    root = make_workspace()
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    # settings_update モジュールの参照を、config.yaml への置き換えだけ失敗するものに差し替える
    monkeypatch.setattr(settings_update.os, "replace", failing_replace("config.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError, match=r"config\.yaml"):
        settings_update.save_settings(workspace, {"summary": "新しい題名", "links": []})
    assert snapshot_tree(root) == before
    assert list(root.rglob("*.tmp")) == []


def test_update_settings(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """設定を置き換えて書き込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    decisions_before = (root / RECORD_DIR / "decisions.yaml").read_bytes()
    links = [{"title": "仕様", "url": "https://example.com"}]
    # 実行
    result = settings_update.update_settings(root, {"summary": "新しい題名", "links": links})
    # 検証
    assert result == {"changed": ["summary", "links"], "files": [".mindstella/config.yaml"]}
    assert (root / RECORD_DIR / "decisions.yaml").read_bytes() == decisions_before


def test_update_settings_when_mdmark_map_invalid(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """設定のスキーマに合わない図の種類は断る（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    config_before = (root / RECORD_DIR / "config.yaml").read_bytes()
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as raised:
        settings_update.update_settings(root, {"mdmark": {"map": {"kinds": {"question": {"shape": "木"}}}}})
    assert any(line.startswith("config.yaml: mdmark.map.kinds.question.shape") for line in raised.value.lines)
    assert (root / RECORD_DIR / "config.yaml").read_bytes() == config_before


def test_update_settings_when_removed_key(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """削除したキーを引き渡すと何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(ArgumentError, match="playbooks"):
        settings_update.update_settings(root, {"summary": "題", "playbooks": ["壁打ち"]})
    assert snapshot_tree(root) == before


def test_stage_settings(make_workspace: MakeWorkspace, snapshot_tree: SnapshotTree) -> None:
    """書き込まずに適用した設定を返却する（正常系）。"""
    # 準備
    root = make_workspace()
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    # 実行
    staged = settings_update.stage_settings(workspace, {"summary": "新しい題名"})
    # 検証
    assert staged.changed == ["summary"]
    assert staged.settings.get("summary") == "新しい題名"
    assert snapshot_tree(root) == before


# 表示する種類の既定のうち、用語集を除いた 6 種類
KINDS_WITHOUT_TERMS = ["decisions", "tasks", "research", "docs", "notes", "logs"]

# 表示する種類の既定のうち、会話ログを除いた 6 種類
KINDS_WITHOUT_LOGS = ["decisions", "tasks", "research", "docs", "terms", "notes"]


def test_update_settings_when_display(make_workspace: MakeWorkspace) -> None:
    """表示の既定を丸ごと置き換え、ほかのキーと項目を変えない（正常系）。"""
    # 準備
    root = make_workspace(settings={"summary": "題名", "links": [], "history_limit": 3})
    before = cast("object", yaml.safe_load((root / RECORD_DIR / "config.yaml").read_text(encoding="utf-8")))
    display = {"visible_kinds": KINDS_WITHOUT_LOGS}
    # 実行
    first = settings_update.update_settings(root, {"display": display})
    after_first = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "config.yaml").read_text(encoding="utf-8"))))
    second = settings_update.update_settings(root, {"display": {}})
    after_second = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "config.yaml").read_text(encoding="utf-8"))))
    # 検証
    assert first["changed"] == ["display"]
    assert first["files"] == [".mindstella/config.yaml"]
    assert after_first["display"] == display
    assert {key: value for key, value in after_first.items() if key != "display"} == before
    assert second["changed"] == ["display"]
    assert after_second["display"] == {}


def test_update_display(make_workspace: MakeWorkspace) -> None:
    """display だけを置き換え、ほかのキーと並びを保つ（正常系）。"""
    # 準備
    root = make_workspace()
    before = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "config.yaml").read_text(encoding="utf-8"))))
    body = {"visible_kinds": KINDS_WITHOUT_TERMS}
    # 実行
    result = settings_update.update_display(root, body)
    # 検証
    saved = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "config.yaml").read_text(encoding="utf-8"))))
    assert result == {"display": body}
    assert list(saved) == [*before, "display"]
    assert {key: value for key, value in saved.items() if key != "display"} == before
    assert saved["display"] == body
    assert not (root / RECORD_DIR / "changes.yaml").exists()


@pytest.mark.parametrize(
    ("body", "words"),
    [
        pytest.param(
            {"network_look": "glow", "visible_kinds": KINDS_WITHOUT_TERMS},
            ["network_look: 知らないキーです"],
            id="removed_key",
        ),
        pytest.param({}, ["visible_kinds"], id="no_kinds"),
        pytest.param(
            {"visible_kinds": ["decisions", "decisions"]},
            ["visible_kinds"],
            id="duplicate_kinds",
        ),
        pytest.param(
            {"visible_kinds": ["graph"]},
            ["visible_kinds", "decisions"],
            id="unknown_kind",
        ),
        pytest.param(
            {"visible_kinds": "decisions"},
            ["visible_kinds"],
            id="kinds_string",
        ),
    ],
)
def test_update_display_when_body_invalid(
    make_workspace: MakeWorkspace, body: dict[str, object], words: list[str]
) -> None:
    """合わない本文は書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    before = (root / RECORD_DIR / "config.yaml").read_bytes()
    # 実行・検証
    with pytest.raises(errors.SettingsInvalidError) as raised:
        settings_update.update_display(root, body)
    assert all(word in str(raised.value) for word in words)
    assert (root / RECORD_DIR / "config.yaml").read_bytes() == before


def test_update_display_when_settings_broken(
    make_workspace: MakeWorkspace, valid_settings: dict[str, object]
) -> None:
    """崩れた config.yaml には追記しない（異常系）。"""
    # 準備
    broken = {key: value for key, value in valid_settings.items() if key != "summary"}
    root = make_workspace(settings=broken)
    before = (root / RECORD_DIR / "config.yaml").read_bytes()
    body = {"visible_kinds": KINDS_WITHOUT_TERMS}
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as raised:
        settings_update.update_display(root, body)
    assert any(line.startswith("config.yaml: ") and "summary" in line for line in raised.value.lines)
    assert (root / RECORD_DIR / "config.yaml").read_bytes() == before


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        pytest.param({"compact_docs": ["b.md", "c.md"]}, {"summary": "題名", "compact_docs": ["b.md", "c.md"]}, id="replace"),
        pytest.param({"compact_docs": None}, {"summary": "題名"}, id="remove"),
    ],
)
def test_merge_settings_when_compact_docs(settings: dict[str, object], expected: dict[str, object]) -> None:
    """圧縮の後に注入する文書の並びを丸ごと置き換え、null で削除する（正常系）。"""
    # 準備
    current: dict[str, object] = {"summary": "題名", "compact_docs": ["a.md"]}
    # 実行
    merged, changed = settings_update.merge_settings(store.as_settings(current), settings)
    # 検証
    assert merged == expected
    assert changed == ["compact_docs"]


@pytest.mark.parametrize(
    "compact_docs",
    [
        pytest.param([""], id="empty"),
        pytest.param(["a.md", "a.md"], id="duplicated"),
        pytest.param(["a\nb.md"], id="newline"),
    ],
)
def test_save_settings_when_compact_docs_invalid(
    make_workspace: MakeWorkspace, snapshot_tree: SnapshotTree, compact_docs: list[str]
) -> None:
    """圧縮の後に注入する文書の値がスキーマに合わなければ書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    settings: dict[str, object] = {"summary": "題名", "links": [], "compact_docs": compact_docs}
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as raised:
        settings_update.save_settings(workspace, store.as_settings(settings))
    assert any(line.startswith("config.yaml: compact_docs") for line in raised.value.lines)
    assert snapshot_tree(root) == before
