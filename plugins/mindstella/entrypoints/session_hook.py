"""MindStella のセッションのフックを実行する。フックが、システムの `python3` で起動する。"""

from __future__ import annotations

import sys
from pathlib import Path

# パッケージ mindstella を、同じプラグインのフォルダのソースコードから読み込む
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mindstella.launch.session_hook import main

if __name__ == "__main__":
    sys.exit(main())
