"""本物の配信元で外部の資料の確認: 実行が記録した観測の値と、配信元の文書が元に戻ったことを参照だけで確認する。"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))

import json  # noqa: E402

import common  # noqa: E402

# 実行の結果のファイルで true を期待するキーと、出す名前
EXPECTED_TRUE = {
    "committable": "AI の直コミットの可否",
    "listed": "資料の一覧の外部の資料",
    "body_matches": "配信元のブランチの本文",
    "favorite": "お気に入り",
    "comment": "コメント",
    "committed": "直コミットの修正",
    "reflected": "再読み込みしない本文の反映",
    "notified": "画面への書き換えの通知",
}


def main() -> int:
    """観測の値ごとに 1 行を出し、どれかが合わなければ 1 を返却する。"""
    # 実行の結果が無い
    if not common.RESULT_FILE.is_file():
        print("実行の結果: failed")
        print(f"{common.RESULT_FILE} がありません")
        return 1
    observed = json.loads(common.RESULT_FILE.read_text(encoding="utf-8"))
    failed = False
    for key, label in EXPECTED_TRUE.items():
        ok = observed.get(key) is True
        failed = failed or not ok
        print(f"{label}: {'ok' if ok else 'failed'}（{observed.get(key)}）")
    status_ok = observed.get("status") == "ok"
    failed = failed or not status_ok
    print(f"外部の資料の状態: {'ok' if status_ok else 'failed'}（{observed.get('status')}）")
    print(f"反映までの秒数: {observed.get('reflect_sec')}")
    # 配信元の文書に確認の行が残っていない
    restored = common.MARK_LINE not in common.read_body(common.import_modules())
    failed = failed or not restored
    print(f"配信元の文書の復元: {'ok' if restored else 'failed'}")
    # 確認用のワークスペースと一時のフォルダが残っていない
    cleaned = not common.WORKSPACE.exists() and not common.STATE_DIR.exists()
    failed = failed or not cleaned
    print(f"確認用のワークスペースの削除: {'ok' if cleaned else 'failed'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
