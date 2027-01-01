"""常駐サーバーの再起動の共通処理: 4 つのスクリプトが使用する ReflectionWork を返却する。

プラグインの更新・再起動・確認・切り戻しは、リポジトリの `reflection_restart.py` が行う。
再開の動作は、応答が API のエラーで止まったセッションが無ければ観測できないため、作業に固有の処理は持たない。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True

# 反映作業を実行するリポジトリの共通処理を読み込む（インストールしたプラグインは、更新するまで共通処理を持たない場合がある）
REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT / "plugins" / "mindstella" / "src"))

from mindstella.reflection import reflection_restart


def load_work() -> reflection_restart.ReflectionWork:
    """この反映作業を返却する。"""
    return reflection_restart.ReflectionWork(
        pr_number=1158,
        name="常駐サーバーの再起動",
        folder=Path(__file__).resolve().parent,
        snapshot=None,
        restore=None,
        verify=None,
        read_check=None,
    )
