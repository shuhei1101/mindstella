"""マーケットプレイスの登録（.claude-plugin/marketplace.json）の結合テスト。"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

from json_values import as_dict, as_dicts, as_str

if TYPE_CHECKING:
    from pathlib import Path

    from conftest import RunClaude

MARKETPLACE_NAME = "mindstella"


def _registered_marketplace_names(list_json: str) -> list[str]:
    """claude plugin marketplace list --json の出力から登録済みの名前を取り出す。"""
    return [as_str(marketplace["name"]) for marketplace in as_dicts(cast("object", json.loads(list_json)))]


def _available_plugin_names(list_json: str) -> list[str]:
    """claude plugin list --available --json の出力から mindstella から入れられるプラグインの名前を取り出す。"""
    available = as_dicts(as_dict(cast("object", json.loads(list_json)))["available"])
    return [
        as_str(plugin["name"]) for plugin in available if plugin["marketplaceName"] == MARKETPLACE_NAME
    ]


def test_normal(run_claude: RunClaude, repo_root: Path) -> None:
    """マニフェストが検証を通り、マーケットプレイス mindstella として登録される（正常系）。"""
    # 実行
    validate = run_claude("plugin", "validate", "--json", str(repo_root))
    run_claude("plugin", "marketplace", "add", str(repo_root))
    marketplace_list = run_claude("plugin", "marketplace", "list", "--json")
    plugin_list = run_claude("plugin", "list", "--available", "--json")

    # 検証
    # claude plugin validate は終了コード 0 で、誤りが無く、警告は plugin.json の version の 1 件だけ
    report = as_dict(cast("object", json.loads(validate.stdout)))
    assert validate.returncode == 0
    assert as_dict(report["manifest"])["errors"] == []
    assert [warning["path"] for warning in as_dicts(as_dict(report["manifest"])["warnings"])] == [
        "plugins[0] plugin.json → version"
    ]
    # claude plugin marketplace add の後、登録済みのマーケットプレイスの一覧に mindstella が出る
    assert MARKETPLACE_NAME in _registered_marketplace_names(marketplace_list.stdout)
    # マーケットプレイス mindstella から入れられるプラグインが mindstella の 1 件だけ
    assert _available_plugin_names(plugin_list.stdout) == ["mindstella"]
