"""update_settings（設定の更新）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from pathlib import Path

    from .fixture_types import CallTool, LockDirs, MakeItem, MakeWorkspace, SnapshotTree

# 話し合いの概要
DESCRIPTION = (
    "スキル mindmap の記録の形とプレビューの画面を、作り始められるところまで決める話し合い。"
)

# 表示の既定
DISPLAY = {"visible_kinds": ["decisions", "tasks"]}


def _read_yaml(root: Path, file_name: str) -> object:
    """ワークスペースの YAML を読み込む。"""
    return cast("object", yaml.safe_load((root / RECORD_DIR / file_name).read_text(encoding="utf-8")))


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    valid_settings: dict[str, object],
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
) -> None:
    """題名・話し合いの概要・関連する場所を置き換え、引き渡さないキーを残す（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        settings={**valid_settings, "history_limit": 3, "display": DISPLAY},
    )
    before = snapshot_tree(root)
    links = [{"title": "設計書", "url": "https://example.com"}]
    # 実行
    result = call_tool(
        "update_settings",
        workspace=str(root),
        settings={
            "summary": "要件出しのスキル mindmap を設計し直す",
            "description": DESCRIPTION,
            "links": links,
        },
    )
    # 検証
    assert result.is_error is False, result.text
    assert result.data == {
        "changed": ["summary", "description", "links"],
        "files": [".mindstella/config.yaml"],
    }
    settings = _read_yaml(root, "config.yaml")
    assert as_dict(settings)["summary"] == "要件出しのスキル mindmap を設計し直す"
    assert as_dict(settings)["description"] == DESCRIPTION
    assert as_dict(settings)["links"] == links
    assert (as_dict(settings)["history_limit"], as_dict(settings)["display"]) == (3, DISPLAY)
    # 設定以外のファイルの中身が、呼ぶ前と同じ
    after = snapshot_tree(root)
    assert {name: text for name, text in after.items() if name != ".mindstella/config.yaml"} == {
        name: text for name, text in before.items() if name != ".mindstella/config.yaml"
    }


def test_error_when_workspace_not_found(tmp_path: Path, call_tool: CallTool) -> None:
    """config.yaml が無いフォルダを指すと、何も書き込まずに終わる（異常系）。"""
    # 準備
    root = tmp_path / "empty"
    root.mkdir()
    # 実行
    result = call_tool("update_settings", workspace=str(root), settings={"summary": "題名"})
    # 検証
    assert result.is_error is True
    assert str(root) in result.text


def test_error_when_schema_mismatch(
    make_workspace: MakeWorkspace, call_tool: CallTool, snapshot_tree: SnapshotTree
) -> None:
    """空の題名を引き渡すと、何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    before = snapshot_tree(root)
    # 実行
    result = call_tool("update_settings", workspace=str(root), settings={"summary": ""})
    # 検証
    assert result.is_error is True
    assert any(line.startswith("config.yaml: summary") for line in result.text.splitlines())
    assert snapshot_tree(root) == before


def test_error_when_write_fails(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
    lock_dirs: LockDirs,
) -> None:
    """書き込めないワークスペースでは、どのファイルも書き換えずにエラーの行を返却する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    before = snapshot_tree(root)
    lock_dirs(root / RECORD_DIR)
    # 実行
    result = call_tool("update_settings", workspace=str(root), settings={"summary": "題名"})
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: ")
    assert "Traceback" not in result.text
    assert snapshot_tree(root) == before


def test_error_when_removed_key_given(
    make_workspace: MakeWorkspace, call_tool: CallTool, snapshot_tree: SnapshotTree
) -> None:
    """削除したキー（playbooks）を引き渡すと、何も書き込まずにエラーで終わる（異常系）。"""
    # 準備
    root = make_workspace()
    before = snapshot_tree(root)
    # 実行
    result = call_tool(
        "update_settings", workspace=str(root), settings={"summary": "題", "playbooks": ["壁打ち"]}
    )
    # 検証
    assert result.is_error is True
    assert "playbooks" in result.text
    assert snapshot_tree(root) == before


def test_normal_when_links_and_history_limit(
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    call_tool: CallTool,
) -> None:
    """関連する場所と保持する回数を書き換える（正常系）。"""
    # 準備
    settings = {key: value for key, value in valid_settings.items() if key != "links"}
    root = make_workspace(settings=settings)
    settings_before = _read_yaml(root, "config.yaml")
    links = [{"title": "仕様", "url": "https://example.com/spec"}]
    # 実行
    result = call_tool(
        "update_settings",
        workspace=str(root),
        settings={"links": links, "history_limit": 3},
    )
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["changed"] == ["links", "history_limit"]
    settings_after = _read_yaml(root, "config.yaml")
    assert as_dict(settings_after)["links"] == links
    assert as_dict(settings_after)["history_limit"] == 3
    assert {key: value for key, value in as_dict(settings_after).items() if key not in ("links", "history_limit")} == {
        key: value for key, value in as_dict(settings_before).items() if key not in ("links", "history_limit")
    }


def test_normal_when_display(
    make_workspace: MakeWorkspace, call_tool: CallTool, valid_settings: dict[str, object]
) -> None:
    """見た目の既定と表示する種類の既定を書き換え、ほかのキーを変えない（正常系）。"""
    # 準備
    root = make_workspace()
    before = _read_yaml(root, "config.yaml")
    display = {
        "visible_kinds": ["decisions", "tasks", "research", "docs", "terms", "notes"],
    }
    # 実行
    result = call_tool("update_settings", workspace=str(root), settings={"display": display})
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["changed"] == ["display"]
    after = _read_yaml(root, "config.yaml")
    assert as_dict(after)["display"] == display
    assert {key: value for key, value in as_dict(after).items() if key != "display"} == before
    assert before == valid_settings


def test_normal_when_transcription(make_workspace: MakeWorkspace, call_tool: CallTool) -> None:
    """用語集のプリセットを書き換える（正常系）。"""
    # 準備
    root = make_workspace()
    # 実行
    result = call_tool(
        "update_settings",
        workspace=str(root),
        settings={"transcription": {"preset": "開発"}},
    )
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["changed"] == ["transcription"]
    after = _read_yaml(root, "config.yaml")
    assert as_dict(after)["transcription"] == {"preset": "開発"}


def test_error_when_transcription_action_removed(
    make_workspace: MakeWorkspace, call_tool: CallTool, snapshot_tree: SnapshotTree
) -> None:
    """設定から削除した transcription.action を引き渡すと、何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    before = snapshot_tree(root)
    # 実行
    result = call_tool("update_settings", workspace=str(root), settings={"transcription": {"action": "insert"}})
    # 検証
    assert result.is_error is True
    assert any(line.startswith("config.yaml: transcription:") and "action" in line for line in result.text.splitlines())
    assert snapshot_tree(root) == before


def test_normal_when_mdmark_version(
    make_workspace: MakeWorkspace, valid_settings: dict[str, object], call_tool: CallTool
) -> None:
    """画面が読み込む mdmark のバージョンをタグにし、ほかのキーと map の種類を残す（正常系）。"""
    # 準備
    mdmark_map = {"kinds": {"llm": {"label": "LLM"}}}
    root = make_workspace(settings={**valid_settings, "mdmark": {"map": mdmark_map}})
    before = _read_yaml(root, "config.yaml")
    # 実行
    result = call_tool("update_settings", workspace=str(root), settings={"mdmark": {"version": "v0.17.0"}})
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["changed"] == ["mdmark"]
    after = _read_yaml(root, "config.yaml")
    assert as_dict(after)["mdmark"] == {"map": mdmark_map, "version": "v0.17.0"}
    assert {key: value for key, value in as_dict(after).items() if key != "mdmark"} == {
        key: value for key, value in as_dict(before).items() if key != "mdmark"
    }


def test_error_when_mdmark_version_invalid(
    make_workspace: MakeWorkspace, call_tool: CallTool, snapshot_tree: SnapshotTree
) -> None:
    """latest でもタグでもないバージョンを引き渡すと、何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    before = snapshot_tree(root)
    # 実行
    result = call_tool("update_settings", workspace=str(root), settings={"mdmark": {"version": "develop"}})
    # 検証
    assert result.is_error is True
    assert any(line.startswith("config.yaml: mdmark.version") for line in result.text.splitlines())
    assert snapshot_tree(root) == before


def test_error_when_mdmark_version_before_supported_tag(
    make_workspace: MakeWorkspace, call_tool: CallTool, snapshot_tree: SnapshotTree
) -> None:
    """v0.16.0 以前のタグを引き渡すと、何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    before = snapshot_tree(root)
    # 実行
    result = call_tool("update_settings", workspace=str(root), settings={"mdmark": {"version": "v0.16.0"}})
    # 検証
    assert result.is_error is True
    lines = [line for line in result.text.splitlines() if line.startswith("config.yaml: mdmark.version: ")]
    assert len(lines) == 1, result.text
    assert "v0.16.0 より後のタグか latest を指定してください" in lines[0]
    assert snapshot_tree(root) == before


def test_normal_when_mdmark_map(
    make_workspace: MakeWorkspace, valid_settings: dict[str, object], call_tool: CallTool
) -> None:
    """図の種類（mdmark.map）を丸ごと置き換え、mdmark のバージョンとほかのキーを残す（正常系）。"""
    # 準備
    root = make_workspace(
        settings={
            **valid_settings,
            "display": DISPLAY,
            "transcription": {"preset": "開発"},
            "mdmark": {"version": "v0.17.0", "map": {"kinds": {"llm": {"label": "LLM"}}}},
        }
    )
    before = _read_yaml(root, "config.yaml")
    new_map = {
        "kinds": {
            "llm": {"label": "LLM", "icon": "sparkles"},
            "start": {"shape": "pill"},
            "question": {"shape": "rect"},
            "action": {"shape": "rounded", "color": "blue"},
            "result": {"shape": "double"},
        },
        "lines": {"-.->": {"dash": "dashed"}},
    }
    # 実行
    result = call_tool("update_settings", workspace=str(root), settings={"mdmark": {"map": new_map}})
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["changed"] == ["mdmark"]
    after = _read_yaml(root, "config.yaml")
    assert as_dict(after)["mdmark"] == {"version": "v0.17.0", "map": new_map}
    for key in ("summary", "display", "transcription"):
        assert as_dict(after)[key] == as_dict(before)[key]


def test_error_when_mdmark_map_invalid(
    make_workspace: MakeWorkspace, call_tool: CallTool, snapshot_tree: SnapshotTree
) -> None:
    """mdmark の設定のスキーマに合わない図の種類を引き渡すと、何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    before = snapshot_tree(root)
    # 実行
    result = call_tool(
        "update_settings", workspace=str(root), settings={"mdmark": {"map": {"kinds": {"question": {"shape": "木"}}}}}
    )
    # 検証
    assert result.is_error is True
    assert any(line.startswith("config.yaml: mdmark.map.kinds.question.shape") for line in result.text.splitlines()), result.text
    assert snapshot_tree(root) == before


def test_normal_when_media_max_height(
    make_workspace: MakeWorkspace, valid_settings: dict[str, object], call_tool: CallTool
) -> None:
    """動画と画像の高さの上限（`mdmark.media`）を置き換え、mdmark のバージョン・図の種類とほかのキーを残す（正常系）。"""
    # 準備
    mdmark_map = {"kinds": {"llm": {"label": "LLM"}}}
    root = make_workspace(
        settings={
            **valid_settings,
            "display": DISPLAY,
            "transcription": {"preset": "開発"},
            "mdmark": {"version": "v0.17.0", "map": mdmark_map},
        }
    )
    before = _read_yaml(root, "config.yaml")
    # 実行
    result = call_tool("update_settings", workspace=str(root), settings={"mdmark": {"media": {"max-height": "60%"}}})
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["changed"] == ["mdmark"]
    after = _read_yaml(root, "config.yaml")
    assert as_dict(after)["mdmark"] == {"version": "v0.17.0", "map": mdmark_map, "media": {"max-height": "60%"}}
    assert (as_dict(after)["summary"], as_dict(after)["display"], as_dict(after)["transcription"]) == (
        as_dict(before)["summary"],
        as_dict(before)["display"],
        as_dict(before)["transcription"],
    )


@pytest.mark.parametrize(
    "media",
    [
        pytest.param({"max-height": "0%"}, id="zero"),
        pytest.param({"max-height": "101%"}, id="over_100"),
        pytest.param({"max-height": "400px"}, id="px"),
        pytest.param({"width": "50%"}, id="unknown_key"),
    ],
)
def test_error_when_media_max_height_invalid(
    make_workspace: MakeWorkspace, call_tool: CallTool, snapshot_tree: SnapshotTree, media: dict[str, str]
) -> None:
    """`1%` 〜 `100%` の整数の % でない値と、`max-height` のほかのキーを指定すると、何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    before = snapshot_tree(root)
    # 実行
    result = call_tool("update_settings", workspace=str(root), settings={"mdmark": {"media": media}})
    # 検証
    assert result.is_error is True
    assert any(line.startswith("config.yaml: mdmark.media") for line in result.text.splitlines()), result.text
    assert snapshot_tree(root) == before


def test_normal_when_media_max_height_cleared(
    make_workspace: MakeWorkspace, valid_settings: dict[str, object], call_tool: CallTool
) -> None:
    """`mdmark.media` に空のオブジェクトを指定すると `max-height` を削除し、mdmark のバージョン・図の種類を残す（正常系）。"""
    # 準備
    mdmark_map = {"kinds": {"llm": {"label": "LLM"}}}
    root = make_workspace(
        settings={**valid_settings, "mdmark": {"version": "v0.17.0", "map": mdmark_map, "media": {"max-height": "60%"}}}
    )
    # 実行
    result = call_tool("update_settings", workspace=str(root), settings={"mdmark": {"media": {}}})
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["changed"] == ["mdmark"]
    mdmark = as_dict(as_dict(_read_yaml(root, "config.yaml"))["mdmark"])
    assert "max-height" not in as_dict(mdmark.get("media", {}))
    assert (mdmark["version"], mdmark["map"]) == ("v0.17.0", mdmark_map)


def test_normal_when_compact_docs_changed(
    make_workspace: MakeWorkspace, valid_settings: dict[str, object], call_tool: CallTool
) -> None:
    """圧縮の後に注入する文書の並びを置き換え、ほかのキーを残す（正常系）。"""
    # 準備
    root = make_workspace(
        settings={**valid_settings, "display": DISPLAY, "transcription": {"preset": "開発"}}
    )
    before = _read_yaml(root, "config.yaml")
    # 実行
    result = call_tool(
        "update_settings", workspace=str(root), settings={"compact_docs": ["docs/M1.md", "docs/M2.md"]}
    )
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["changed"] == ["compact_docs"]
    after = _read_yaml(root, "config.yaml")
    assert as_dict(after)["compact_docs"] == ["docs/M1.md", "docs/M2.md"]
    assert (as_dict(after)["summary"], as_dict(after)["display"], as_dict(after)["transcription"]) == (
        as_dict(before)["summary"],
        as_dict(before)["display"],
        as_dict(before)["transcription"],
    )


@pytest.mark.parametrize(
    "compact_docs",
    [
        pytest.param([""], id="empty"),
        pytest.param(["docs/M1.md", "docs/M1.md"], id="duplicated"),
    ],
)
def test_error_when_compact_docs_invalid(
    make_workspace: MakeWorkspace, call_tool: CallTool, snapshot_tree: SnapshotTree, compact_docs: list[str]
) -> None:
    """空の文字列・重なるパスを含む並びを引き渡すと、何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    before = snapshot_tree(root)
    # 実行
    result = call_tool("update_settings", workspace=str(root), settings={"compact_docs": compact_docs})
    # 検証
    assert result.is_error is True
    assert any(line.startswith("config.yaml: compact_docs") for line in result.text.splitlines()), result.text
    assert snapshot_tree(root) == before


def test_normal_when_feedback_check(
    make_workspace: MakeWorkspace, valid_settings: dict[str, object], call_tool: CallTool
) -> None:
    """確認を有効にし、キーを削除して無効に戻す。ほかのキーは残す（正常系）。"""
    # 準備
    others = {"display": DISPLAY, "transcription": {"preset": "faster-whisper-large-v3-turbo"}}
    root = make_workspace(settings={**valid_settings, **others})
    # 実行
    enabled = call_tool("update_settings", workspace=str(root), settings={"feedback_check": {"enabled": True}})
    after_enabled = as_dict(_read_yaml(root, "config.yaml"))
    disabled = call_tool("update_settings", workspace=str(root), settings={"feedback_check": None})
    after_disabled = as_dict(_read_yaml(root, "config.yaml"))
    # 検証
    for result in (enabled, disabled):
        assert result.is_error is False, result.text
        assert result.data is not None
        assert result.data["changed"] == ["feedback_check"]
    assert after_enabled["feedback_check"] == {"enabled": True}
    assert "feedback_check" not in after_disabled
    for settings in (after_enabled, after_disabled):
        assert {key: settings[key] for key in ("summary", *others)} == {"summary": valid_settings["summary"], **others}


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(True, id="not_mapping"),
        pytest.param({}, id="enabled_missing"),
        pytest.param({"enabled": "yes"}, id="enabled_not_boolean"),
        pytest.param({"enabled": True, "x": 1}, id="unknown_key"),
    ],
)
def test_error_when_feedback_check_invalid(
    make_workspace: MakeWorkspace, call_tool: CallTool, snapshot_tree: SnapshotTree, value: object
) -> None:
    """`enabled` が無い・真偽値でない・知らないキーを持つ値を指定すると、何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    before = snapshot_tree(root)
    # 実行
    result = call_tool("update_settings", workspace=str(root), settings={"feedback_check": value})
    # 検証
    assert result.is_error is True
    assert any(line.startswith("config.yaml: feedback_check") for line in result.text.splitlines())
    assert snapshot_tree(root) == before
