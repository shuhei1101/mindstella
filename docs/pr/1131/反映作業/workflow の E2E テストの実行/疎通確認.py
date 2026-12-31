"""ユーザー自身の gh の認証・Actions のキャッシュ・systemd のユーザーのサービスに、読み取りのみでつながるかを確認する。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1131/反映作業/workflow の E2E テストの実行/疎通確認.py"
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """対象ごとに 1 行の結果を出し、`failed` があれば 1 を返却する。"""
    try:
        exists = common.workflow_exists()
        print("GitHub の API: ok")
        print(f"develop の workflow: {'ok' if exists else 'missing（マージで満たされる）'}")
        print(f"develop の依存のキャッシュ: {'ok' if common.cached() else 'missing（マージの後のジョブ cache で満たされる）'}")
        push = common.gh("api", f"repos/{common.REPO}", "--jq", ".permissions.push")
    except RuntimeError as error:
        return common.fail("GitHub の API", str(error))
    if push != "true":
        return common.fail("push と起動の権限", f"permissions.push が {push} です")
    print("push と起動の権限: ok")
    state = common.unit_state()
    if not state:
        return common.fail("systemd のユーザーのサービス", "systemctl --user が状態を返却しません")
    print(f"systemd のユーザーのサービス: ok（{common.UNIT} は {state}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
