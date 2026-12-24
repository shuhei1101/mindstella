"""設定の再読み込み（POST /api/config/reload）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from json_values import as_dict, as_str
from workspace_fixtures import RECORD_DIR, write_yaml

from .http_helpers import EventStream, http_request

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .fixture_types import MakeWorkspace

# 再読み込みのパス
RELOAD_PATH = "/api/config/reload"

# 再読み込みしてから通知が届くまでを待つ上限秒数
CHANGED_WITHIN_SEC = 2


def test_normal(
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
) -> None:
    """手で修正した config.yaml が検査に通れば、新規の設定を使い通知する（正常系）。"""
    # 準備
    root = make_workspace()
    url = serve_preview(root)
    stream = open_events(url)
    write_yaml(
        root / RECORD_DIR / "config.yaml", {**valid_settings, "display": {"visible_kinds": ["decisions", "tasks"]}}
    )
    # 実行
    result = http_request(url, RELOAD_PATH, method="POST")
    # 検証
    assert result.status == 200
    assert as_dict(as_dict(result.json()["settings"])["display"])["visible_kinds"] == ["decisions", "tasks"]
    records = http_request(url, "/api/records").json()
    assert as_dict(as_dict(records["settings"])["display"])["visible_kinds"] == ["decisions", "tasks"]
    assert stream.wait_for_changed(CHANGED_WITHIN_SEC) is True


def test_error_when_check_fails(
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    serve_preview: Callable[[Path], str],
) -> None:
    """崩れた config.yaml では、最後に通った設定のまま違う箇所を返却する（異常系）。"""
    # 準備
    root = make_workspace(settings={**valid_settings, "display": {"visible_kinds": ["decisions"]}})
    url = serve_preview(root)
    write_yaml(
        root / RECORD_DIR / "config.yaml",
        {**valid_settings, "display": {"visible_kinds": ["rainbow"]}},
    )
    before = (root / RECORD_DIR / "config.yaml").read_bytes()
    # 実行
    result = http_request(url, RELOAD_PATH, method="POST")
    # 検証
    assert result.status == 422
    assert result.headers["content-type"].startswith("application/problem+json")
    assert any(
        line.startswith("config.yaml: display.visible_kinds")
        for line in as_str(result.json()["detail"]).splitlines()
    )
    records = http_request(url, "/api/records").json()
    assert as_dict(as_dict(records["settings"])["display"])["visible_kinds"] == ["decisions"]
    assert (root / RECORD_DIR / "config.yaml").read_bytes() == before
