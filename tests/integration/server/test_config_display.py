"""設定の既定の書き換え（PUT /api/config/display）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import yaml

from json_values import as_dict, as_str
from workspace_fixtures import RECORD_DIR

from .http_helpers import EventStream, HttpResult, http_request, send_json

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .fixture_types import LockDirs, MakeWorkspace

# 既定の書き換えのパス
DISPLAY_PATH = "/api/config/display"

# 書き換えてから通知が届くまでを待つ上限秒数
CHANGED_WITHIN_SEC = 2

# 用語集を除いた 6 種類
KINDS_WITHOUT_TERMS = ["decisions", "tasks", "research", "docs", "notes", "logs"]


def _put(url: str, payload: dict[str, object], **headers: str) -> HttpResult:
    """既定の書き換えを PUT する。"""
    return send_json(url, "PUT", DISPLAY_PATH, payload, headers=headers)


def _read_settings(root: Path) -> dict[str, object]:
    """ワークスペースの config.yaml を読み込む。"""
    return as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "config.yaml").read_text(encoding="utf-8"))))


def test_normal(
    make_workspace: MakeWorkspace,
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
) -> None:
    """表示する種類の既定を書き込み、ほかのキーを残す（正常系）。"""
    # 準備
    root = make_workspace()
    before = _read_settings(root)
    url = serve_preview(root)
    stream = open_events(url)
    # 実行
    result = _put(url, {"visible_kinds": KINDS_WITHOUT_TERMS})
    # 検証
    assert result.status == 200
    assert as_dict(result.json()["display"])["visible_kinds"] == KINDS_WITHOUT_TERMS
    after = _read_settings(root)
    assert after["display"] == {"visible_kinds": KINDS_WITHOUT_TERMS}
    assert {key: value for key, value in after.items() if key != "display"} == before
    assert stream.wait_for_changed(CHANGED_WITHIN_SEC) is True


def test_error_when_value_invalid(
    make_workspace: MakeWorkspace, serve_preview: Callable[[Path], str]
) -> None:
    """選べない種類は書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    url = serve_preview(root)
    before = (root / RECORD_DIR / "config.yaml").read_bytes()
    # 実行
    result = _put(url, {"visible_kinds": ["decisions", "rainbow"]})
    # 検証
    assert result.status == 400
    detail = as_str(result.json()["detail"])
    assert "visible_kinds" in detail
    assert "decisions" in detail
    assert (root / RECORD_DIR / "config.yaml").read_bytes() == before


def test_error_when_origin_mismatch(
    make_workspace: MakeWorkspace, serve_preview: Callable[[Path], str]
) -> None:
    """別のサイトのページからは書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    url = serve_preview(root)
    before = (root / RECORD_DIR / "config.yaml").read_bytes()
    # 実行
    result = _put(
        url,
        {"visible_kinds": KINDS_WITHOUT_TERMS},
        Origin="https://attacker.example",
    )
    # 検証
    assert result.status == 403
    assert (root / RECORD_DIR / "config.yaml").read_bytes() == before


def test_error_when_write_fails(
    make_workspace: MakeWorkspace,
    serve_preview: Callable[[Path], str],
    lock_dirs: LockDirs,
) -> None:
    """ワークスペースのフォルダに書き込めないと、理由を返却して何も変えない（異常系）。"""
    # 準備
    root = make_workspace()
    url = serve_preview(root)
    before = (root / RECORD_DIR / "config.yaml").read_bytes()
    lock_dirs(root / RECORD_DIR)
    # 実行
    result = _put(url, {"visible_kinds": KINDS_WITHOUT_TERMS})
    # 検証
    assert result.status == 500
    detail = as_str(result.json()["detail"])
    assert str(root) in detail
    assert "Traceback" not in detail
    assert (root / RECORD_DIR / "config.yaml").read_bytes() == before
    assert http_request(url, "/api/records").status == 200


def test_error_when_removed_key_sent(
    make_workspace: MakeWorkspace, serve_preview: Callable[[Path], str]
) -> None:
    """削除したネットワークの見た目の既定を送信すると、書き込まずに知らないキーを返却する（異常系）。"""
    # 準備
    root = make_workspace()
    url = serve_preview(root)
    before = (root / RECORD_DIR / "config.yaml").read_bytes()
    # 実行
    result = _put(url, {"network_look": "glow", "visible_kinds": ["decisions"]})
    # 検証
    assert result.status == 400
    detail = as_str(result.json()["detail"])
    assert "network_look" in detail
    assert "知らないキー" in detail
    assert (root / RECORD_DIR / "config.yaml").read_bytes() == before
