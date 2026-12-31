"""プラグインのフォルダと、その直下のフォルダのパス。

仮想環境の外の Python からも import されるため、標準ライブラリのみを使用する。
"""

from __future__ import annotations

from pathlib import Path

# プラグインのフォルダ（`version.ini` を持つ）。このファイルの `src/mindstella/shared/` から求める
PLUGIN_ROOT = Path(__file__).resolve().parents[3]

# フック・起動スクリプト・ユニットが、ファイルのパスで起動するスクリプトのフォルダ
ENTRYPOINTS_DIR = PLUGIN_ROOT / "entrypoints"

# セッションと救助エージェントに注入するプロンプトのフォルダ
PROMPTS_DIR = PLUGIN_ROOT / "content" / "prompts"
