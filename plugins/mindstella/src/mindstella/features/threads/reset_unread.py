"""SessionStart のフックが呼ぶ。作業フォルダとその直下のワークスペースのスレッドの書き込みを未読へ戻す。

使用方法（フックが標準入力に `cwd` を持つ JSON を引き渡す）:
  {仮想環境の Python} entrypoints/reset_unread.py
標準出力には何も書き込まない。ホームの設定か既定値のファイルの誤りの場合のみ終了コード 1、それ以外は 0 で終える。飛ばした理由は標準エラーに書き込む。
"""

from __future__ import annotations

import fcntl
import json
import os
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, TextIO, cast

from mindstella.features.threads.threads import reset_unread
from mindstella.shared import config_defaults, wait_limits
from mindstella.shared.errors import MindmapError
from mindstella.shared.home_settings import InvalidSettingsError, home_settings_path, load_wait
from mindstella.shared.kinds import SETTINGS_FILE, records_root
from mindstella.shared.store import LOCK_FILE, as_dict

if TYPE_CHECKING:
    from collections.abc import Callable

# 取れなかったロックを試し直す間隔の秒数
LOCK_POLL_SEC = 0.05


def find_workspaces(cwd: Path) -> list[Path]:
    """作業フォルダとその直下のフォルダのうち、ワークスペースを返却する。"""
    # 作業フォルダがフォルダでない: 探すものが無い
    if not cwd.is_dir():
        return []
    candidates = [cwd]
    try:
        # 直下のフォルダ（シンボリックリンクを辿らず、`.` で始まる名前を除く）を名前の順に追加する
        candidates += sorted(
            (
                child
                for child in cwd.iterdir()
                if not child.name.startswith(".") and child.is_dir() and not child.is_symlink()
            ),
            key=lambda child: child.name,
        )
    except OSError:
        # 直下を読み込めない: 作業フォルダだけを確認する
        candidates = [cwd]
    return [path for path in candidates if (records_root(path) / SETTINGS_FILE).is_file()]


def reset_workspace(
    root: Path,
    *,
    wait_sec: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> str | None:
    """ワークスペースのロックを上限まで待って取り、書き込みを未読へ戻す。飛ばしたときは理由を返却する。"""
    limit = wait_limits.sec("unread.lock") if wait_sec is None else wait_sec
    lock_path = records_root(root) / LOCK_FILE
    try:
        stream = lock_path.open("a", encoding="utf-8")
    except OSError as error:
        return f"ロックファイルを開けませんでした: {lock_path}（{error}）"
    with stream:
        started = clock()
        # 上限までロックを試し続ける
        while True:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                # 取れない: 上限を過ぎていれば飛ばし、そうでなければ待って試し直す
                if clock() - started >= limit:
                    # 全体の残り時間で打ち切った: ロックの上限のキーは、原因ではないため示さない
                    waited = (
                        f"{round(limit, 1):g} 秒。設定のキー: unread.lock.timeout_sec"
                        if limit >= wait_limits.sec("unread.lock")
                        else f"全体の上限の {wait_limits.HOOK_TOTAL_SEC:g} 秒までの残り {round(limit, 1):g} 秒"
                    )
                    return f"ロックを取れませんでした: {lock_path}（{waited}）"
                sleep(LOCK_POLL_SEC)
        try:
            reset_unread(root)
        except MindmapError as error:
            # 読み込めない・書き込めない: 飛ばして理由を返却する
            return "\n".join(error.lines) if error.lines else str(error)
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)
    return None


def main(stdin: TextIO = sys.stdin, stderr: TextIO = sys.stderr) -> int:
    """フックの標準入力の `cwd` から見つけたワークスペースを順に未読へ戻す。ホームの設定か既定値のファイルが誤っていれば 1、それ以外は 0 を返却する。"""
    # Claude Code の上限より前に終えるための、全体の待ちの期限
    deadline = time.monotonic() + wait_limits.HOOK_TOTAL_SEC
    try:
        cwd = as_dict(cast("object", json.load(stdin)))["cwd"]
        # `cwd` が文字列でない
        if not isinstance(cwd, str):
            msg = "cwd が文字列ではありません"
            raise TypeError(msg)
    except (ValueError, KeyError, TypeError) as error:
        print(f"[mindstella] フックの入力を読めませんでした: {error!r}", file=stderr)
        return 0
    # ロックの上限のみを取り出す（ほかのキーの誤りは、常駐サーバーの起動時の検証に任せる）
    try:
        wait_limits.configure(load_wait(home_settings_path(os.environ), "unread.lock"))
    except InvalidSettingsError as error:
        print(f"[mindstella] ホームの設定が誤っているため、未読へ戻しません: {error}", file=stderr)
        return 1
    except config_defaults.InvalidDefaultsError as error:
        print(f"[mindstella] 既定値のファイルが誤っているため、未読へ戻しません: {error}", file=stderr)
        return 1
    for root in find_workspaces(Path(cwd)):
        remaining = deadline - time.monotonic()
        # 全体の上限を過ぎた: 残りのワークスペースはロックを試さない
        reason = (
            f"全体の上限の {wait_limits.HOOK_TOTAL_SEC:g} 秒を過ぎました"
            if remaining <= 0
            else reset_workspace(root, wait_sec=min(wait_limits.sec("unread.lock"), remaining))
        )
        # 飛ばした: 理由を出して次へ進む
        if reason is not None:
            print(f"[mindstella] 未読へ戻せませんでした: {root}: {reason}", file=stderr)
    return 0
