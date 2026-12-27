"""端末の設定の追加の実行: repository.path を設定の末尾に追加する。ほかのキーとコメントは変更しない。

Usage:
# リポジトリの直下で実行する（--dry-run は計画まで）
python3 docs/pr/1076/反映作業/端末の設定の追加/実行.py [--dry-run]
"""

from __future__ import annotations

import difflib
import os
import shutil
import sys
import tempfile
from datetime import datetime
from zoneinfo import ZoneInfo

sys.dont_write_bytecode = True

import common


def main() -> int:
    """前提確認 → 計画 → 適用の順に実行する。"""
    common.enter_venv()
    if sys.argv[1:] not in ([], ["--dry-run"]):
        return common.fail("前提確認", f"受け付けない引数です: {' '.join(sys.argv[1:])}")
    dry_run = bool(sys.argv[1:])
    try:
        current = common.TARGET.read_text(encoding="utf-8") if common.TARGET.exists() else ""
        data = common.load(current)
    except (OSError, ValueError) as error:
        return common.fail("前提確認", str(error))
    if "repository" in data and common.repository_of(data) != common.REPOSITORY:
        return common.fail("前提確認", f"repository に別の値があります: {data['repository']}")
    if not common.ORIGINAL.is_file():
        # 原本は develop の worktree がマージを取り込んだ後に現れる
        if not dry_run:
            return common.fail("前提確認", f"{common.ORIGINAL} がありません")
        print(f"ワークスペースルールの原本: missing（{common.ORIGINAL}）")
    print("前提確認: ok")
    if "repository" in data:
        print("設定の追加: skipped")
        return 0

    updated = f"{current}{'' if current == '' or current.endswith(chr(10)) else chr(10)}{common.ADDED}"
    before = str(common.TARGET) if common.TARGET.exists() else "/dev/null"
    print("".join(difflib.unified_diff(current.splitlines(keepends=True), updated.splitlines(keepends=True), before, str(common.TARGET))), end="")
    if dry_run:
        print("設定の追加: changed")
        return 0

    if common.load(updated) != {**data, "repository": {"path": common.REPOSITORY}}:
        return common.fail("検証", "ほかのキーの値が変わります")
    print("検証: ok")
    if common.TARGET.exists():
        common.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y%m%d-%H%M%S")
        backup = common.BACKUP_DIR / f"settings.yaml.bak-{stamp}-pr1076"
        shutil.copy2(common.TARGET, backup)
        print(f"バックアップ: changed（{backup}）")
    common.TARGET.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=common.TARGET.parent, prefix=".settings.yaml.", suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(updated)
    if common.TARGET.exists():
        shutil.copymode(common.TARGET, temp)
    os.replace(temp, common.TARGET)
    print("設定の追加: changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
