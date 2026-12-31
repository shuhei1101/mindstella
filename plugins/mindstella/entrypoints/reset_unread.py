"""スレッドの書き込みを未読へ戻す処理を実行する。SessionStart のフックが、スキル専用の仮想環境の Python で起動する。"""

from __future__ import annotations

import sys
from pathlib import Path

# パッケージ mindstella を、同じプラグインのフォルダのソースコードから読み込む
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mindstella.features.threads.reset_unread import main

if __name__ == "__main__":
    sys.exit(main())
