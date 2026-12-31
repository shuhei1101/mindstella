"""変換のスクリプトの単体テストの共通の設定。"""

from __future__ import annotations

import pytest

from mindstella.features.migration import migration_ops


@pytest.fixture(autouse=True)
def legacy_import_path() -> None:
    """移し替えと同じように、変換のスクリプトが移動前の名前で import するモジュールを解決できるようにする。"""
    migration_ops.add_legacy_import_path()
