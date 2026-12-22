"""project-index の MCP と GitHub に、読み取りだけでつながるかを確認する。"""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """対象ごとに 1 行の結果を出し、`failed` があれば 1 を返却する。"""
    failed = 0
    # 実行と同じクライアントでエントリを取得する。設定を読み込む前のサーバーは 0 件を返却する
    try:
        common.fetch_entry()
        print("project-index の MCP: ok")
    except RuntimeError as error:
        failed |= common.fail("project-index の MCP", str(error))
    # リモートの直コミットの履歴
    try:
        common.direct_commits()
        print("GitHub の API: ok")
    except RuntimeError as error:
        failed |= common.fail("GitHub の API", str(error))
    return failed


if __name__ == "__main__":
    sys.exit(main())
