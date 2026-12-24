"""常駐サーバーの再起動の疎通確認: 常駐サーバーの状態・インストールしたプラグイン・更新の要否・ユニットを、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1017/反映作業/常駐サーバーの再起動/疎通確認.py
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """共通処理の probe を呼ぶ。"""
    common.enter_venv()
    import reflection_restart

    return reflection_restart.probe(common.load_work())


if __name__ == "__main__":
    sys.exit(main())
