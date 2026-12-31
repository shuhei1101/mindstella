"""再開の状況を取得できない場合の注入文の作成を実行する。session_hook が、スキル専用の仮想環境の Python で起動する。"""

from __future__ import annotations

import sys
from pathlib import Path

# パッケージ mindstella を、同じプラグインのフォルダのソースコードから読み込む
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mindstella.features.sessions.resume_fallback import main

if __name__ == "__main__":
    sys.exit(main())
