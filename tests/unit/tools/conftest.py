"""tools の単体テストの共通の設定。"""

from __future__ import annotations

import sys
from pathlib import Path

# このファイルから確認したリポジトリの直下（tests/unit/tools の 3 つ上）
REPO_ROOT_PARENT_DEPTH = 3
TOOLS_DIR = Path(__file__).resolve().parents[REPO_ROOT_PARENT_DEPTH] / "tools"

# tools はパッケージでないため、同じフォルダの名前（import lint_imports）で読み込む
sys.path.insert(0, str(TOOLS_DIR))
