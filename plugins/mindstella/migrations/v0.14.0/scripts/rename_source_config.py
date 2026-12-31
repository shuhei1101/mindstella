"""記録の配信の設定 `.mindstella/dev-docs.yaml` を、中身を変えずに `.mindstella/project-index.yaml` へ改名する（v0.14.0 の移し替え）。"""

from __future__ import annotations

import os
from pathlib import Path

# ワークスペースの直下の記録のフォルダ
RECORD_DIR = ".mindstella"

# 記録のフォルダの中の改名する前の配信の設定
OLD_CONFIG_FILE = "dev-docs.yaml"

# 記録のフォルダの中の改名した後の配信の設定（このバージョンの形式を自分で持つため store.py を読まない）
NEW_CONFIG_FILE = "project-index.yaml"


def migrate(root: Path) -> list[str]:
    """`.mindstella/dev-docs.yaml` を `.mindstella/project-index.yaml` へ改名して、変えたファイルを返却する。"""
    records = root / RECORD_DIR
    old_path = records / OLD_CONFIG_FILE
    new_path = records / NEW_CONFIG_FILE
    # 改名する前の設定が無い: 改名済みか、配信の設定を持たないワークスペースなので何もしない
    if not old_path.exists():
        return []
    # 両方ある: どちらが利用者の設定か決められないので、何も改名せずに止める
    if new_path.exists():
        raise RuntimeError(
            f"{RECORD_DIR}/{OLD_CONFIG_FILE} と {RECORD_DIR}/{NEW_CONFIG_FILE} が両方あります。"
            "要らない方を削除してからワークスペースを開き直してください"
        )
    os.replace(old_path, new_path)
    return [f"{RECORD_DIR}/{OLD_CONFIG_FILE}", f"{RECORD_DIR}/{NEW_CONFIG_FILE}"]
