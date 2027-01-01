"""ユーザー自身の gh の認証・Actions のキャッシュ・systemd のユーザーのサービスに、読み取りのみでつながるかを確認する。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1164/反映作業/workflow の E2E テストの実行/疎通確認.py"
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """対象ごとに 1 行の結果を出し、`failed` があれば 1 を返却する。"""
    status = 0
    try:
        missing = common.missing_caches(common.develop_deps_key())
        push = common.gh("api", f"repos/{common.REPO}", "--jq", ".permissions.push")
    except RuntimeError as error:
        status = common.fail("GitHub の API", str(error))
    else:
        print("GitHub の API: ok")
        # マージで起動するジョブ cache が保存するまでは無い
        print(f"develop の依存のキャッシュ: {f'missing（{missing}）' if missing else 'ok'}")
        if push == "true":
            print("push と起動の権限: ok")
        else:
            status = common.fail("push と起動の権限", f"permissions.push が {push} です")
    state = common.unit_state()
    if state:
        print(f"systemd のユーザーのサービス: ok（{common.UNIT} は {state}）")
    else:
        status = common.fail("systemd のユーザーのサービス", "systemctl --user が状態を返却しません")
    return status


if __name__ == "__main__":
    sys.exit(main())
