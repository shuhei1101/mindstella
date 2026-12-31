"""plugin_paths.py（プラグインのフォルダと、その直下のフォルダのパス）の単体テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mindstella.shared import plugin_paths

if TYPE_CHECKING:
    from pathlib import Path


def test_plugin_root(plugin_dir: Path) -> None:
    """バージョンのファイルとマニフェストを持つプラグインのフォルダを指す（正常系）。"""
    # 検証
    assert plugin_dir == plugin_paths.PLUGIN_ROOT
    assert (plugin_paths.PLUGIN_ROOT / "version.ini").is_file()
    assert (plugin_paths.PLUGIN_ROOT / ".claude-plugin" / "plugin.json").is_file()


def test_child_dirs() -> None:
    """起動専用のスクリプトとプロンプトのフォルダが、実在するフォルダを指す（正常系）。"""
    # 検証
    assert (plugin_paths.ENTRYPOINTS_DIR / "server.py").is_file()
    assert (plugin_paths.PROMPTS_DIR / "session-start.yaml").is_file()
