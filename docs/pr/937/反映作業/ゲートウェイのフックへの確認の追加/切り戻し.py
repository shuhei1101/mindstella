"""ゲートウェイのフックへの確認の追加の切り戻し: 実行が退避したバックアップから、フックのスクリプトと起動スクリプトの登録を元へ戻す。

常駐サーバーの環境変数から確認用のフックを外すには、この後に「常駐サーバーの再起動」の切り戻しを実行する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/937/反映作業/ゲートウェイのフックへの確認の追加/切り戻し.py
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

sys.dont_write_bytecode = True

# 実行がバックアップの場所を記録したファイル
BACKUP_RECORD = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "mindstella" / "reflection" / "pr937-ゲートウェイのフックへの確認の追加.json"


def _fail(step: str, detail: str) -> int:
    """失敗した手順と理由を出して 1 を返却する。"""
    print(f"{step}: failed")
    print(detail, file=sys.stderr)
    return 1


def main() -> int:
    """全てのバックアップがあることを確認してから、元の場所へ戻す。"""
    if not BACKUP_RECORD.is_file():
        return _fail("退避したファイル", f"{BACKUP_RECORD} がありません")
    backups = {Path(path): Path(copied) for path, copied in json.loads(BACKUP_RECORD.read_text(encoding="utf-8")).items()}
    missing = [str(copied) for copied in backups.values() if not copied.is_file()]
    if missing:
        return _fail("退避したファイル", f"バックアップがありません: {missing}")
    print("退避したファイル: ok")
    for path, copied in backups.items():
        shutil.copy2(copied, path)
        print(f"{path} の書き戻し: changed")
    # 次の実行が、書き換える前のファイルを退避し直せるようにする
    BACKUP_RECORD.unlink()
    return 0


if __name__ == "__main__":
    sys.exit(main())
