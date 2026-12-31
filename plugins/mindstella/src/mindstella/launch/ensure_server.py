"""mindstella の常駐サーバーが待ち受けているかを確認し、落ちていれば systemd --user のユニットを書き込んで起動する。

依存が全て入る前のシステムの `python3` で起動するため、Python 3.8 で読み込める構文と標準ライブラリだけで書き込む。
使用方法:
# SessionStart のフックから呼ぶ（案内を標準出力に出し、どの結末も終了コード 0）
python3 entrypoints/ensure_server.py --hook
# 起動スクリプトから呼ぶ（案内を標準エラーに出し、起動できなければ終了コード 1）
python3 entrypoints/ensure_server.py
# このスクリプトのプラグインのフォルダと実行した環境の環境変数でユニットを作成し直し、待ち受けていても再起動する
python3 entrypoints/ensure_server.py --restart
# 指定したプラグインのフォルダで再起動し、停止した後の起動でもそのフォルダを使用する
python3 entrypoints/ensure_server.py --restart --plugin-dir {フォルダ}
# 起動も再起動もせず、同じコードで（前提の commit を含むコードで）動いているかを判定する
python3 entrypoints/ensure_server.py --check [--contains {commit} [--repo {フォルダ}]]
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, TextIO, cast

# 型の注釈だけで使用する（Python 3.8 の typing に TypeGuard が無いため、実行時は import しない）
if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence
    from http.client import HTTPResponse
    from typing import TypeGuard

    # 状態を確認する関数（ポートと、キーワードの timeout を受ける）と、systemctl を呼ぶ関数（引数と、キーワードの timeout を受ける）
    FetchFn = Callable[..., dict[str, object] | str | None]
    SystemctlFn = Callable[..., int]

from mindstella.launch import check_env
from mindstella.shared import wait_limits
from mindstella.shared.plugin_paths import PLUGIN_ROOT
from mindstella.shared.ports import MINDSTELLA_DEFAULT_PORT

# 待ち受けているのが mindstella かを見分ける、状態の `name`（`server.py` の同じ名前の定数と合わせる）
SERVER_NAME = "mindstella"

# 常駐サーバーの状態を読み込む GET のパス（`server.py` の同じ名前の定数と合わせる）
STATUS_PATH = "/_admin/status"

# 待ちの上限の環境変数（状態の GET 1 回・起動してから待ち受けるまで・常駐サーバーの停止・git 1 回・仮想環境の確認）
_STATUS_TIMEOUT_ENV = "MINDSTELLA_SERVER_STATUS_TIMEOUT"
_START_TIMEOUT_ENV = "MINDSTELLA_SERVER_START_TIMEOUT"
_STOP_TIMEOUT_ENV = "MINDSTELLA_SERVER_STOP_TIMEOUT"
_GIT_TIMEOUT_ENV = "MINDSTELLA_GIT_TIMEOUT"
_CHECKED_ENVS = (
    _STATUS_TIMEOUT_ENV,
    _START_TIMEOUT_ENV,
    _STOP_TIMEOUT_ENV,
    _GIT_TIMEOUT_ENV,
    "MINDSTELLA_PYTHON_PROBE_TIMEOUT",
)

# 停止の上限に対する、systemctl の終了を待つ時間の倍率（restart は、停止の上限まで停止を待つ）
STOP_COMMAND_RATIO = 1.5

# 起動を待つ間に状態を確認する間隔の秒数
START_POLL_SEC = 0.2

# 起動のロックのファイルの名前（記録のファイルと同じフォルダに配置する）
LOCK_FILE_NAME = "server.lock"

# ほかの起動・再起動が終わるのを待つ秒数
LOCK_TIMEOUT_SEC = 120.0

# 起動のロックを試みる間隔の秒数
LOCK_POLL_SEC = 0.2

# 再起動で待ち受けた後に、ユニットが書き換えられていないかの再確認を続ける秒数
UNIT_WATCH_SEC = 10.0

# 再確認を続ける間に、ユニットのファイルを確認する間隔の秒数
UNIT_WATCH_POLL_SEC = 0.2

# 書き換えられたユニットを書き直して再起動する回数の上限
UNIT_REPAIR_LIMIT = 2

# 常駐サーバーが起動直後に終わったときに示す、記録の末尾の行数
LOG_TAIL_LINES = 20

# プラグインのフォルダから常駐サーバーの起点へのパス（探す順。2 つ目は、前のバージョンのフォルダ構成の起点）
SERVER_ENTRIES = (Path("entrypoints") / "server.py", Path("skills") / "mindmap" / "scripts" / "server.py")

# プラグインのバージョンを持つファイル（フォルダからの相対パス）
_VERSION_FILE = "version.ini"

# 指定したプラグインのフォルダをユニットに記録するセクションとキー（X- で始まるセクションは systemd が無視する）
PIN_SECTION = "X-MindStella"
PIN_KEY = "PluginDir"

# ユニットの環境変数の行の頭
_ENV_PREFIX = "Environment="

# ユニットの起動するコマンドの行の頭
_EXEC_PREFIX = "ExecStart="

# systemd --user のユニットの名前
UNIT_NAME = "mindstella.service"

# 常駐サーバーが落ちたときに再起動するまでの秒数
UNIT_RESTART_SEC = 5

# ユニットが常駐サーバーへ記録のファイルを引き渡す環境変数の名前（server_log.py の同じ名前の定数と合わせる）
LOG_FILE_ENV = "MINDSTELLA_LOG_FILE"

# ユニットが標準出力と標準エラーを書き込む、記録のファイルと同じフォルダのファイルの名前（起動のたびに空にする）
START_LOG_NAME = "server-start.log"

# 再起動の上限（この秒数の間にこの回数を超えて落ちたら諦める）
UNIT_START_LIMIT = (60, 3)

# ユニットの Environment= に書き込む、呼び出し元の環境変数の名前の頭
PASS_ENV_PREFIXES = ("MINDSTELLA_",)

# ユニットの Environment= に書き込む、呼び出し元の環境変数の名前（PATH は claude-balancer・claude・tmux を探すため、TMUX_TMPDIR は利用者と同じ tmux のサーバーを使用するため）
PASS_ENV_NAMES = ("PATH", "TMUX_TMPDIR", "PROJECT_INDEX_PORT", "XDG_STATE_HOME")

# 呼んだコマンドが見つからないときの終了コード（シェルと同じ）
_COMMAND_NOT_FOUND = 127

# systemctl が上限までに終わらないときの終了コード（シェルの timeout と同じ値）
_COMMAND_TIMED_OUT = 124

# ポートはつながるが mindstella の応答でないときの fetch_status の値
PORT_IN_USE = "port_in_use"

# 起動した常駐サーバーが待ち受ける前に落ちたとみなすユニットの状態
_EXITED_UNIT_STATES = ("failed", "activating")

# 状態の GET が成り立ったときの HTTP の終了コード
_HTTP_OK = 200

# ポートの値の範囲
PORT_MIN = 1
PORT_MAX = 65535

# 案内の行の頭
_MESSAGE_PREFIX = "[mindstella] "
_ERROR_PREFIX = "[mindstella] エラー: "

# 起動したときに、会話の始まりにつなげなかったツールを再接続する案内
_RECONNECT_GUIDE = "mindstella のツールが無ければ、/mcp で mindstella につなぎ直してください"

# 旧コードの常駐サーバーが待ち受けているときの、再起動する手順の案内
_RESTART_GUIDE = (
    "{プラグインのフォルダ}/bin/mindstella server restart で常駐サーバーを起動し直してください"
)

# 指定したフォルダで動いているときの案内
_PINNED_GUIDE = "フォルダを指定して起動しています。{プラグインのフォルダ}/bin/mindstella server restart で指定を解除できます"

# ほかの再起動が終わらないときの、終わってから実行し直す案内
_LOCKED_GUIDE = "再起動が終わってから実行し直してください"

# ユニットが書き換えられ続けたときの、書き換えている会話を終えてから実行し直す案内
_OVERWRITTEN_GUIDE = (
    "更新前のプラグインの会話が書き換えている可能性があります。その会話を終えてから、"
    "{プラグインのフォルダ}/bin/mindstella server restart を実行してください"
)

# 待ち受けのポートが使用されているときの案内
_PORT_GUIDE = "環境変数 MINDSTELLA_PORT で別のポートを渡してください"

# commit を含むかを判定できないときの、取り込んでから実行し直す案内
FETCH_GUIDE = "--repo のクローンで git fetch してから実行し直してください（プラグインのフォルダ名が commit でないインストールは判定できません）"

# 動いているコードが前提の commit を含まないときの、更新してから再起動する案内
UPDATE_GUIDE = "プラグインを前提の commit を含むバージョンへ更新してから mindstella server restart を実行してください"

# `git merge-base --is-ancestor` の、含む・含まないの終了コード
_GIT_CONTAINED = 0
_GIT_NOT_CONTAINED = 1

# systemd --user が使用できないときの案内
_SYSTEMD_GUIDE = "常駐サーバーは systemd --user のユニットで動かします。systemd --user が動く端末で使ってください"

# 依存をそろえるコマンドを作れないとき（仮想環境を作る Python が古い）の案内
_PYTHON_GUIDE = "Python 3.12 以上を入れてから、スキル専用の仮想環境を作ってください"


class ServerExitedError(Exception):
    """起動した常駐サーバーが待ち受ける前に落ちた（ユニットが failed か、再起動を待っている）。"""

    def __init__(self, state: str, log_tail: list[str]) -> None:
        """ユニットの状態と、起動してから記録に追記された行の末尾を持つ。"""
        super().__init__(f"常駐サーバーが待ち受ける前に落ちました（ユニットの状態 {state}）")
        self.state = state
        self.log_tail = log_tail


class CommitCheckError(Exception):
    """`git merge-base --is-ancestor` が判定できなかった（0・1 以外で終わった、または git を起動できない）。"""

    def __init__(self, message: str, output: list[str]) -> None:
        """理由と、git の標準エラーの行を持つ。"""
        super().__init__(message)
        self.output = output


class ServerStartTimeoutError(Exception):
    """起動した常駐サーバーが、終わらないまま上限の秒数までに状態の GET へ応答しない。"""

    def __init__(self, timeout: float, *, is_cut_short: bool = False) -> None:
        """待った秒数の上限をメッセージにし、全体の期限で打ち切ったかを持つ。"""
        self.is_cut_short = is_cut_short
        super().__init__(
            f"常駐サーバーが応答しません。時間切れ: {wait_limits.describe_env(timeout, _START_TIMEOUT_ENV)}"
        )


class ServerLockTimeoutError(Exception):
    """ほかの起動・再起動がロックを持ったまま、待つ上限を過ぎた。"""

    def __init__(self, timeout: float) -> None:
        """待った秒数の上限をメッセージにする。"""
        super().__init__(f"常駐サーバーは再起動の途中です（{timeout:g} 秒待ちました）")


class PluginFolderInvalidError(Exception):
    """指定したフォルダが、プラグインのファイルのどれかを持たない。"""

    def __init__(self, folder: Path, missing: list[str]) -> None:
        """フォルダの絶対パスと、無いファイルをメッセージにする。"""
        super().__init__(
            f"プラグインのフォルダではありません: {folder}（{'・'.join(missing)} がありません）"
        )


class ServerFileError(Exception):
    """起動に使用するファイル（ロックかユニット）を開けない・読み込めない・書き込めない。"""

    def __init__(self, path: Path, error: Exception) -> None:
        """ファイルのパスと理由をメッセージにする。"""
        super().__init__(f"{path} を使用できません（{error}）")


class PortInUseError(Exception):
    """待ち受けのポートを mindstella でないプロセスが使用している。"""

    def __init__(self, port: int) -> None:
        """ポートをメッセージにする。"""
        super().__init__(f"ポート {port} は mindstella でないプロセスが使っています")


class SystemdUnavailableError(Exception):
    """systemd --user を使用できない。"""

    def __init__(self) -> None:
        """メッセージを持つ。"""
        super().__init__("systemd --user を使えません")


class SystemctlError(Exception):
    """`systemctl --user` のサブコマンドが 0 以外で終わった。"""

    def __init__(self, command: list[str], code: int) -> None:
        """引数と終了コードをメッセージにする。"""
        super().__init__(f"systemctl --user {' '.join(command)} が終了コード {code} で終わりました")


class UnitOverwrittenError(Exception):
    """修復の再起動を上限まで繰り返した後も、ユニットの内容が書き込んだ内容と異なる。"""

    def __init__(self, path: Path, repairs: int) -> None:
        """ユニットのパスと、書き直した回数をメッセージにする。"""
        super().__init__(f"ユニット {path} が書き換えられ続けています（{repairs} 回書き直しました）")


@dataclass(frozen=True)
class UnitSettings:
    """既存のユニットから引き継ぐ設定。"""

    # `Environment=` の行（書かれているままの文字列。並びを保つ）
    env_lines: tuple[str, ...]
    # `env_lines` を名前と値に戻した対応
    env: Mapping[str, str]
    # 指定して起動したプラグインのフォルダ（指定が無ければ None）
    plugin_dir: Path | None
    # `ExecStart` の `server.py` を持つプラグインのフォルダ（取得できなければ None）
    server_root: Path | None = None


class _CliArgs(argparse.Namespace):
    """argparse で解析したコマンドの引数。"""

    hook: bool
    restart: bool
    check: bool
    contains: str | None
    repo: str | None
    plugin_dir: str | None
    lock_timeout: float | None
    unit_watch: float | None


def main(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    fetch: FetchFn | None = None,
    systemctl: SystemctlFn | None = None,
    git: Callable[[list[str], Path], subprocess.CompletedProcess[str]] | None = None,
    log_file: Path | None = None,
) -> int:
    """同じコードで待ち受けていれば何もせず、違えば違いと手順を示し、落ちていればユニットを書き込んで起動して待つ。"""
    parser = argparse.ArgumentParser(description="mindstella の常駐サーバーの起動の確認")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--hook", action="store_true", help="SessionStart のフックからの呼び出し")
    mode.add_argument(
        "--restart", action="store_true", help="待ち受けていてもユニットを書き直して起動し直す"
    )
    mode.add_argument(
        "--check", action="store_true", help="起動も再起動もせず、同じコードで動いているかを判定する"
    )
    parser.add_argument("--contains", help="--check で、動いているコードが含むべき commit")
    parser.add_argument("--repo", help="--contains を判定するリポジトリのフォルダ")
    parser.add_argument("--plugin-dir", help="--restart で、起動するプラグインのフォルダ")
    parser.add_argument(
        "--lock-timeout", type=float, help="ほかの起動・再起動が終わるのを待つ秒数"
    )
    parser.add_argument(
        "--unit-watch",
        type=float,
        help="--restart で、待ち受けた後にユニットの書き換えの確認を続ける秒数",
    )
    args = parser.parse_args(argv, namespace=_CliArgs())
    # 組み合わせの誤り: --contains は --check と、--repo は --contains と一緒にだけ受ける
    if args.contains is not None and not args.check:
        parser.error("--contains は --check と一緒に指定してください")
    if args.repo is not None and args.contains is None:
        parser.error("--repo は --contains と一緒に指定してください")
    if args.plugin_dir is not None and not args.restart:
        parser.error("--plugin-dir は --restart と一緒に指定してください")
    if args.lock_timeout is not None and (args.check or args.lock_timeout < 0):
        parser.error("--lock-timeout は 0 以上の秒数で、--check と一緒には指定できません")
    if args.unit_watch is not None and (not args.restart or args.unit_watch < 0):
        parser.error("--unit-watch は 0 以上の秒数で、--restart と一緒に指定してください")
    env = os.environ if environ is None else environ
    # フックは、Claude Code が打ち切る前に全ての待ちを終える
    deadline = time.monotonic() + wait_limits.HOOK_TOTAL_SEC if args.hook else None
    read_status = fetch_status if fetch is None else fetch
    run = run_systemctl if systemctl is None else systemctl
    log_path = Path.home() / ".mindmap" / "server.log" if log_file is None else log_file

    # フックからの呼び出し: 入力を読み捨て、案内を標準出力に出し、失敗でも会話の始まりを止めない
    if args.hook:
        (sys.stdin if stdin is None else stdin).read()
        out = sys.stdout if stdout is None else stdout
        failure = 0
    elif args.check:
        # 判定だけ: 結果を標準出力に出し、不合格は終了コード 1
        out = sys.stdout if stdout is None else stdout
        failure = 1
    else:
        # 起動スクリプトからの呼び出し: 案内を標準エラーに出し、失敗は終了コード 1
        out = sys.stderr if stderr is None else stderr
        failure = 1

    def say(*lines: str) -> None:
        """案内の行を出力先へ書き込む。"""
        for line in lines:
            print(line, file=out)

    # 待ちの上限の環境変数を検証する（誤っていれば、既定値へ切り替えずに止める）
    try:
        for name in _CHECKED_ENVS:
            wait_limits.env_sec(env, name)
    except wait_limits.WaitLimitError as error:
        say(f"{_ERROR_PREFIX}{error}")
        return 1

    raw_port = env.get("MINDSTELLA_PORT") or ""
    port = _parse_port(raw_port)
    if port is None:
        say(
            f"{_ERROR_PREFIX}MINDSTELLA_PORT の値 {raw_port} は誤りです。1〜65535 の整数を渡してください"
        )
        return failure

    # 判定だけ: 起動も再起動もせず、判定の行を出して終える
    if args.check:
        code, lines = check_running(
            port,
            plugin_root=PLUGIN_ROOT,
            contains=args.contains,
            repo=Path(args.repo) if args.repo else Path.cwd(),
            fetch=read_status,
            git=run_git if git is None else git,
            environ=env,
        )
        say(*lines)
        return code

    try:
        # 指定したフォルダを、ロックを取る前に確認する
        plugin_dir = require_plugin_dir(args.plugin_dir) if args.plugin_dir else None
        status = None if args.restart else read_status(port)
        # 待ち受けている: ロックを取らずに、旧コードなら違いと手順だけを示す
        if isinstance(status, dict):
            say(*outdated_lines(status, PLUGIN_ROOT, env))
            return 0
        timeout = _until(deadline, LOCK_TIMEOUT_SEC if args.lock_timeout is None else args.lock_timeout)
        # ロックを待つ間に応答した常駐サーバーの状態
        ready: list[dict[str, object]] = []

        def is_ready() -> bool:
            """mindstella が応答したかを返却し、応答した状態を記録する。"""
            current = read_status(port)
            if isinstance(current, dict):
                ready.append(current)
            return bool(ready)

        with server_lock(
            log_path.with_name(LOCK_FILE_NAME),
            timeout=timeout,
            stop_waiting=None if args.restart else is_ready,
        ) as locked:
            # ほかの起動・再起動が待ち受けさせた: ロックを取らずに、待ち受けているときと同じく終える
            if not locked:
                say(*outdated_lines(ready[-1], PLUGIN_ROOT, env))
                return 0
            started, lines = launch_unit(
                port,
                restart=args.restart,
                plugin_dir=plugin_dir,
                environ=env,
                log_file=log_path,
                fetch=read_status,
                systemctl=run,
                unit_watch=UNIT_WATCH_SEC if args.unit_watch is None else args.unit_watch,
                deadline=deadline,
            )
    except wait_limits.WaitLimitError as error:
        # 既存のユニットに、誤った停止の上限が残っている
        say(f"{_ERROR_PREFIX}{error}", _RESTART_GUIDE)
        return 1
    except (ServerLockTimeoutError, SystemctlError, SystemdUnavailableError, ServerStartTimeoutError) as error:
        # フックの全体の上限を過ぎた: 会話の始まりを止めない
        is_cut_short = isinstance(error, ServerStartTimeoutError) and error.is_cut_short
        if is_cut_short or (deadline is not None and time.monotonic() >= deadline):
            say(
                f"{_ERROR_PREFIX}全体の上限の {wait_limits.HOOK_TOTAL_SEC:g} 秒を過ぎたため、"
                f"常駐サーバーの起動を待たずに終えます。{_RECONNECT_GUIDE}"
            )
            return 0
        say(*_timeout_lines(error, log_path, is_hook=args.hook))
        return failure
    except (
        check_env.VenvNotFoundError,
        check_env.PythonVersionError,
        check_env.DependencyMissingError,
    ) as error:
        say(*_dependency_lines(error.report))
        return failure
    except tuple(_FAILURE_GUIDES) as error:
        say(f"{_ERROR_PREFIX}{error}", *_FAILURE_GUIDES[type(error)])
        return failure
    except ServerExitedError as error:
        say(f"{_ERROR_PREFIX}{error}", *error.log_tail, f"記録: {log_path}")
        return failure
    say(*lines)
    # フックが起動した: 会話の始まりにつなげなかったツールを、つなぎ直す案内を添える
    if args.hook and started:
        say(_RECONNECT_GUIDE)
    return 0


# 理由の後に決まった案内だけを示す失敗と、その案内
_FAILURE_GUIDES: dict[type[Exception], tuple[str, ...]] = {
    PluginFolderInvalidError: (),
    ServerFileError: (),
    PortInUseError: (_PORT_GUIDE,),
    UnitOverwrittenError: (_OVERWRITTEN_GUIDE,),
}


def _timeout_lines(error: Exception, log_path: Path, *, is_hook: bool) -> list[str]:
    """待ちの途中で送出された失敗の、理由と案内の行を返却する。"""
    if isinstance(error, ServerLockTimeoutError):
        guide = _RECONNECT_GUIDE if is_hook else _LOCKED_GUIDE
    elif isinstance(error, SystemdUnavailableError):
        guide = _SYSTEMD_GUIDE
    elif isinstance(error, SystemctlError):
        guide = f"記録: {log_path}"
    else:
        guide = f"記録を確かめてください: {log_path}"
    return [f"{_ERROR_PREFIX}{error}", guide]


def _until(deadline: float | None, limit: float) -> float:
    """待つ秒数を、期限までの残り時間に収める。期限が無ければそのまま返却する。"""
    return limit if deadline is None else min(limit, max(deadline - time.monotonic(), 0.0))


@contextlib.contextmanager
def server_lock(
    path: Path,
    *,
    timeout: float = LOCK_TIMEOUT_SEC,
    clock: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
    stop_waiting: Callable[[], bool] | None = None,
) -> Generator[bool]:
    """端末に 1 つの起動のロックを取り、抜けるときに解放する。上限までに取れなければ ServerLockTimeoutError。

    取れない間に stop_waiting が真を返却したら、ロックを取らずに待ちを終える。ロックを取ったかを返却する。
    """
    now = time.monotonic if clock is None else clock
    pause = time.sleep if sleep is None else sleep
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        stream = path.open("a", encoding="utf-8")
    except OSError as error:
        raise ServerFileError(path, error) from error
    # 閉じるとロックも解放される
    with stream:
        deadline = now() + timeout
        while not _try_lock(stream):
            # 待つ理由が無くなった: ロックを取らずに戻る
            if stop_waiting is not None and stop_waiting():
                yield False
                return
            # 上限に届いた: これ以上待たない
            if now() >= deadline:
                raise ServerLockTimeoutError(timeout)
            pause(LOCK_POLL_SEC)
        yield True


def _try_lock(stream: TextIO) -> bool:
    """排他ロックを待たずに試み、取れたかを返却する。"""
    try:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def launch_unit(
    port: int,
    *,
    restart: bool = False,
    plugin_dir: Path | None = None,
    environ: Mapping[str, str],
    log_file: Path,
    fetch: FetchFn | None = None,
    systemctl: SystemctlFn | None = None,
    unit_watch: float = UNIT_WATCH_SEC,
    deadline: float | None = None,
) -> tuple[bool, list[str]]:
    """状態を再確認し、ユニットを書き込んで起動し、待ち受けるまで待つ。起動のロックを持って呼ぶ。起動したかと案内の行を返却する。

    起動の途中と、再起動で待ち受けた後の unit_watch 秒の間に書き換えられたユニットは、書き直す。
    deadline（time.monotonic の値）を過ぎたら、全ての待ちを打ち切る。
    """
    read_status = fetch_status if fetch is None else fetch
    run = run_systemctl if systemctl is None else systemctl
    status = read_status(port)
    # ポートを別のプロセスが使用している: 起動しても待ち受けられない
    if status == PORT_IN_USE:
        raise PortInUseError(port)
    # ロックを待つ間に待ち受けた: 何も書き込まない
    if isinstance(status, dict) and not restart:
        return False, outdated_lines(status, PLUGIN_ROOT, environ)

    # 再起動は呼び出し元の環境で作り直し、停止中の起動は既存のユニットの設定を引き継ぐ
    unit = None if restart else read_unit(environ)
    root, pinned, lines = _launch_root(unit, plugin_dir)
    venv = (environ if unit is None else unit.env).get("MINDSTELLA_VENV")
    venv_dir = Path(venv).expanduser() if venv else check_env.default_venv_dir()
    report = check_env.run_check_env(venv_dir)
    env_lines = (
        caller_env_lines(environ, log_file)
        if unit is None
        else inherited_env_lines(unit, port, log_file)
    )
    # 停止の上限は、常駐サーバーがユニットから参照する値と同じにする
    stop_timeout = wait_limits.env_sec(dict(map(_env_pair, env_lines)), _STOP_TIMEOUT_ENV)
    # systemd --user が使用できない: ユニットを書き込まずに止める
    if run(["show-environment"], timeout=_command_timeout(stop_timeout, deadline)) != 0:
        raise SystemdUnavailableError()
    text = unit_text(
        str(report["python_path"]), root, env_lines, log_file, pinned=pinned, stop_timeout=stop_timeout
    )
    restarts, rewrites = _start_with_repair(
        text,
        command="restart" if restart else "start",
        # 停止中の起動は、待ち受けた時点の 1 回の確認で終える
        watch=unit_watch if restart else 0,
        port=port,
        environ=environ,
        log_file=log_file,
        fetch=read_status,
        systemctl=run,
        deadline=deadline,
        stop_timeout=stop_timeout,
    )
    lines.append(
        f"{_MESSAGE_PREFIX}常駐サーバーを{'起動し直しました' if restart else '起動しました'}（ポート {port}）"
    )
    # フォルダを指定して起動した: 指定が続くことを示す
    if pinned:
        lines.append(f"  フォルダの指定: {root}")
    # 書き換えられたユニットを修復した: 修復の方法ごとに示す
    if restarts:
        lines.append(
            f"{_MESSAGE_PREFIX}書き換えられたユニットを書き直して、{restarts} 回起動し直しました"
        )
    if rewrites:
        lines.append(f"{_MESSAGE_PREFIX}書き換えられたユニットを書き直しました")
    return True, lines


def _command_timeout(stop_timeout: float, deadline: float | None) -> float:
    """systemctl の終了を待つ秒数を返却する。"""
    return _until(deadline, stop_timeout * STOP_COMMAND_RATIO)


def _start_with_repair(
    text: str,
    *,
    command: str,
    watch: float,
    port: int,
    environ: Mapping[str, str],
    log_file: Path,
    fetch: FetchFn,
    systemctl: SystemctlFn,
    deadline: float | None = None,
    stop_timeout: float,
) -> tuple[int, int]:
    """ユニットを書き込んで起動し、書き換えられていれば上限まで修復する。修復で再起動した回数と、再起動せずに書き直した回数を返却する。"""
    restarts = 0
    rewrites = 0
    _write_and_reload(text, environ, systemctl, deadline=deadline, stop_timeout=stop_timeout)
    while True:
        # 待ち受けた状態か、起動できなかった理由
        outcome: dict[str, object] | Exception
        try:
            outcome = _start_and_wait(
                command,
                port,
                log_file=log_file,
                fetch=fetch,
                systemctl=systemctl,
                deadline=deadline,
                stop_timeout=stop_timeout,
            )
        except (SystemctlError, ServerExitedError, ServerStartTimeoutError) as error:
            # 書き換えられたユニットが原因の可能性があるため、ユニットを確認してから送出する
            outcome = error
        if _is_unit_current(text, environ):
            # 正しいユニットで起動できなかった: 修復では解消しない
            if isinstance(outcome, Exception):
                raise outcome
            kept, count = _watch_unit(
                text,
                ready=outcome,
                seconds=watch,
                port=port,
                environ=environ,
                fetch=fetch,
                systemctl=systemctl,
                deadline=deadline,
                stop_timeout=stop_timeout,
            )
            rewrites += count
            # 待ち受けたプロセスのまま、再確認を終えた
            if kept:
                return restarts, rewrites
        # 修復の上限に届いた: 書き換えが続いている
        if restarts >= UNIT_REPAIR_LIMIT:
            raise UnitOverwrittenError(unit_path(environ), restarts)
        _write_and_reload(text, environ, systemctl, deadline=deadline, stop_timeout=stop_timeout)
        # 起動の回数の制限にかからないよう、数えた回数を戻す（失敗しても、続く再起動の結果で判定する）
        systemctl(["reset-failed", UNIT_NAME], timeout=_command_timeout(stop_timeout, deadline))
        command = "restart"
        restarts += 1


def _write_and_reload(
    text: str,
    environ: Mapping[str, str],
    systemctl: SystemctlFn,
    *,
    deadline: float | None = None,
    stop_timeout: float,
) -> None:
    """ユニットを書き込み、systemd に読み込ませる。"""
    write_unit(text, environ)
    command = ["daemon-reload"]
    code = systemctl(command, timeout=_command_timeout(stop_timeout, deadline))
    if code != 0:
        raise SystemctlError(command, code)


def _start_and_wait(
    command: str,
    port: int,
    *,
    log_file: Path,
    fetch: FetchFn,
    systemctl: SystemctlFn,
    deadline: float | None = None,
    stop_timeout: float,
) -> dict[str, object]:
    """systemctl で起動か再起動をし、待ち受けるまで待って状態を返却する。"""
    log_file.parent.mkdir(parents=True, exist_ok=True)
    offset = log_file.stat().st_size if log_file.exists() else 0
    arguments = [command, UNIT_NAME]
    code = systemctl(arguments, timeout=_command_timeout(stop_timeout, deadline))
    # systemctl が失敗した: 待ち受けを待たない
    if code != 0:
        raise SystemctlError(arguments, code)
    return wait_until_ready(port, log_file=log_file, log_offset=offset, fetch=fetch, deadline=deadline)


def _is_unit_current(text: str, environ: Mapping[str, str]) -> bool:
    """ユニットのファイルの内容が text と同じかを返却する。ファイルが無ければ偽。"""
    path = unit_path(environ)
    try:
        return path.read_text(encoding="utf-8") == text
    except FileNotFoundError:
        return False
    except (OSError, UnicodeDecodeError) as error:
        raise ServerFileError(path, error) from error


def _watch_unit(
    text: str,
    *,
    ready: dict[str, object],
    seconds: float,
    port: int,
    environ: Mapping[str, str],
    fetch: FetchFn,
    systemctl: SystemctlFn,
    deadline: float | None = None,
    stop_timeout: float,
) -> tuple[bool, int]:
    """seconds の間、ユニットの書き換えを確認し、待ち受けたプロセスのままなら再起動せずに書き直す。

    待ち受けたプロセスのまま終わったか（偽なら再起動での修復が要る）と、書き直した回数を返却する。
    """
    rewrites = 0
    for _ in range(round(seconds / UNIT_WATCH_POLL_SEC)):
        time.sleep(UNIT_WATCH_POLL_SEC)
        if _is_unit_current(text, environ):
            continue
        status = fetch(port)
        # 書き換えられたユニットで別のプロセスが起動したか、応答が無い
        if not isinstance(status, dict) or status.get("pid") != ready.get("pid"):
            return False, rewrites
        _write_and_reload(text, environ, systemctl, deadline=deadline, stop_timeout=stop_timeout)
        rewrites += 1
    return True, rewrites


def _launch_root(unit: UnitSettings | None, plugin_dir: Path | None) -> tuple[Path, bool, list[str]]:
    """起動するプラグインのフォルダと、指定としてユニットに記録するかと、維持できなかった指定の案内の行を返却する。"""
    if plugin_dir is not None:
        return plugin_dir, True, []
    recorded = None if unit is None else unit.plugin_dir
    if recorded is None:
        return PLUGIN_ROOT, False, []
    # 記録したフォルダがプラグインのまま残っている
    if not missing_plugin_files(recorded):
        return recorded, True, []
    return (
        PLUGIN_ROOT,
        False,
        [f"{_MESSAGE_PREFIX}指定したフォルダが無いため、インストールしたプラグインで起動します: {recorded}"],
    )


def require_plugin_dir(value: str) -> Path:
    """指定を絶対パスにし、プラグインのフォルダでなければ PluginFolderInvalidError。"""
    folder = Path(os.path.abspath(Path(value).expanduser()))
    missing = missing_plugin_files(folder)
    # プラグインのファイルが足りない
    if missing:
        raise PluginFolderInvalidError(folder, missing)
    return folder


def find_server_entry(plugin_root: Path) -> Path | None:
    """プラグインのフォルダにある常駐サーバーの起点の、フォルダからの相対パスを返却する。どの起点も無ければ None。"""
    return next((entry for entry in SERVER_ENTRIES if (plugin_root / entry).is_file()), None)


def missing_plugin_files(folder: Path) -> list[str]:
    """プラグインのフォルダが持つべきファイルのうち、無いものを返却する。"""
    missing = [] if (folder / _VERSION_FILE).is_file() else [_VERSION_FILE]
    # どちらのバージョンの起点も無い: 今のバージョンの起点を示す
    if find_server_entry(folder) is None:
        missing.append(SERVER_ENTRIES[0].as_posix())
    return missing


def outdated_lines(
    status: dict[str, object], plugin_root: Path, environ: Mapping[str, str]
) -> list[str]:
    """待ち受けている常駐サーバーが旧コードなら、違う組と再起動の手順の行を返却する。同じコードなら空。"""
    differences = is_outdated(status, plugin_root)
    if differences is None:
        return []
    return [
        f"{_MESSAGE_PREFIX}常駐サーバーは古いコードで動いています",
        *[
            f"  {name}: 動いている {running} / インストールした {installed}"
            for name, running, installed in differences
        ],
        *([_PINNED_GUIDE] if _runs_pinned(status, environ) else []),
        _RESTART_GUIDE,
    ]


def _runs_pinned(status: dict[str, object], environ: Mapping[str, str]) -> bool:
    """待ち受けている常駐サーバーが、ユニットに記録したフォルダで動いているか。ユニットを読み込めなければ偽。"""
    try:
        unit = read_unit(environ)
    except ServerFileError:
        # 案内を添えるだけなので、読み込めなくても判定を止めない
        return False
    return (
        unit is not None
        and unit.plugin_dir is not None
        and str(unit.plugin_dir) == status.get("plugin_root")
    )


def _parse_port(value: str) -> int | None:
    """`MINDSTELLA_PORT` の値をポートにする。空なら既定のポート、1〜65535 の整数でなければ None。"""
    if not value:
        return MINDSTELLA_DEFAULT_PORT
    try:
        port = int(value)
    except ValueError:
        return None
    return port if PORT_MIN <= port <= PORT_MAX else None


def _dependency_lines(report: dict[str, object]) -> list[str]:
    """依存の確認の結果から、足りないものとそろえるコマンドの案内の行を作る。"""
    packages = report.get("packages")
    rows = packages if _is_list(packages) else []
    missing = [str(row["name"]) for row in rows if _is_dict(row) and not row.get("ok")]
    # 仮想環境か Python が足りないときは、ライブラリより先に示す
    if report.get("venv_ok") is False:
        missing.insert(0, "仮想環境")
    elif report.get("python_ok") is False:
        missing.insert(0, "Python")
    command = report.get("install")
    return [
        f"{_ERROR_PREFIX}仮想環境の依存がそろっていません（{'・'.join(missing)}）",
        str(command) if command else _PYTHON_GUIDE,
    ]


def fetch_status(
    port: int, opener: urllib.request.OpenerDirector | None = None, *, timeout: float | None = None
) -> dict[str, object] | str | None:
    """`http://127.0.0.1:{port}/_admin/status` を読み込み、mindstella の状態なら返却する。

    つながらないときは None、つながるのに mindstella の応答でないときは `PORT_IN_USE` を返却する。
    timeout を省くと、環境変数の上限で打ち切る。
    """
    limit = wait_limits.env_sec(os.environ, _STATUS_TIMEOUT_ENV) if timeout is None else timeout
    # 環境変数のプロキシを通さない
    client = (
        urllib.request.build_opener(urllib.request.ProxyHandler({})) if opener is None else opener
    )
    url = f"http://127.0.0.1:{port}{STATUS_PATH}"
    try:
        with cast("HTTPResponse", client.open(url, timeout=limit)) as response:
            body = response.read()
            status_code = response.status
    except urllib.error.HTTPError:
        # 200 番台でない応答: 別のプロセスが待ち受けている
        return PORT_IN_USE
    except (OSError, urllib.error.URLError):
        # つながらない・時間切れ: 落ちているとみなす
        return None
    if status_code != _HTTP_OK:
        return PORT_IN_USE
    try:
        payload = cast("object", json.loads(body.decode("utf-8")))
    except ValueError:
        return PORT_IN_USE
    if _is_dict(payload) and payload.get("name") == SERVER_NAME:
        return payload
    return PORT_IN_USE


def _is_dict(value: object) -> TypeGuard[dict[str, object]]:
    """値がキーを全て文字列で持つ辞書か。読み込んだ値を `object` のまま絞り込む。"""
    return _is_object_dict(value) and all(isinstance(key, str) for key in value)


def _is_object_dict(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。キーと値を `object` のまま絞り込む。"""
    return isinstance(value, dict)


def _is_list(value: object) -> TypeGuard[list[object]]:
    """値が配列か。要素を `object` のまま絞り込む。"""
    return isinstance(value, list)


def read_installed_version(plugin_root: Path) -> str:
    """プラグインのフォルダの `version.ini` の 1 行目を返却する。"""
    text = (plugin_root / "version.ini").read_text(encoding="utf-8")
    return text.splitlines()[0].strip()


def is_outdated(status: dict[str, object], plugin_root: Path) -> list[tuple[str, str, str]] | None:
    """動いている常駐サーバーとこのプラグインの、バージョンとプラグインのフォルダの末尾の名前の違う組を返却する。同じなら None。"""
    differences: list[tuple[str, str, str]] = []
    installed = read_installed_version(plugin_root)
    if status.get("version") != installed:
        differences.append(("version", str(status.get("version")), installed))
    running_root = status.get("plugin_root")
    # 末尾のフォルダ名（インストールの単位）だけを比べ、別のプロファイルの同じインストールは同じとみなす
    if running_root and Path(str(running_root)).name != plugin_root.name:
        differences.append(("plugin", Path(str(running_root)).name, plugin_root.name))
    return differences or None


def check_running(
    port: int,
    *,
    plugin_root: Path,
    contains: str | None,
    repo: Path,
    fetch: FetchFn,
    git: Callable[[list[str], Path], subprocess.CompletedProcess[str]],
    environ: Mapping[str, str],
) -> tuple[int, list[str]]:
    """起動も再起動もせず、待ち受けているか・同じコードか・指定した commit を含むかを判定し、終了コードと出す行を返却する。"""
    status = fetch(port)
    if status is None:
        return 1, [f"{_ERROR_PREFIX}ポート {port} で常駐サーバーが待ち受けていません", _RESTART_GUIDE]
    if isinstance(status, str):
        return 1, [f"{_ERROR_PREFIX}ポート {port} は mindstella でないプロセスが使っています", _PORT_GUIDE]
    outdated = outdated_lines(status, plugin_root, environ)
    # 旧コードで動いている: 違いと手順を示す
    if outdated:
        return 1, outdated
    # ユニットが別のプラグインを指している: 次の起動で、動いているコードと異なるコードに替わる
    try:
        mismatched = unit_mismatch_lines(status, environ)
    except ServerFileError as error:
        return 1, [f"{_ERROR_PREFIX}{error}"]
    if mismatched:
        return 1, mismatched
    if contains is not None:
        # 動いているコードの commit は、読み込んだプラグインのフォルダの末尾の名前
        running = Path(str(status.get("plugin_root") or "")).name
        try:
            contained = is_contained(contains, running, repo, git=git)
        except CommitCheckError as error:
            return 1, [
                f"{_ERROR_PREFIX}{contains} を含むかを判定できません（動いているコード {running}）: {error}",
                *error.output,
                FETCH_GUIDE,
            ]
        if not contained:
            return 1, [
                f"{_ERROR_PREFIX}常駐サーバーのコード {running} は {contains} を含みません",
                UPDATE_GUIDE,
            ]
    return 0, [
        f"{_MESSAGE_PREFIX}常駐サーバーはインストールしたプラグインと同じコード（{plugin_root.name}）で動いています"
    ]


def unit_mismatch_lines(status: dict[str, object], environ: Mapping[str, str]) -> list[str]:
    """ユニットの指すプラグインが、待ち受けている常駐サーバーと違えば、違う組と再起動の手順の行を返却する。同じか、ユニットが無ければ空。"""
    unit = read_unit(environ)
    # ユニットが無い: 次の起動は、インストールしたプラグインで作成する
    if unit is None:
        return []
    running = Path(str(status.get("plugin_root") or "")).name
    # 末尾のフォルダ名（インストールの単位）だけを比べる
    if unit.server_root is not None and unit.server_root.name == running:
        return []
    pointed = "不明" if unit.server_root is None else unit.server_root.name
    return [
        f"{_ERROR_PREFIX}ユニットが別のプラグインを指しています",
        f"  plugin: 動いている {running} / ユニット {pointed}",
        _RESTART_GUIDE,
    ]


def is_contained(
    commit: str,
    running: str,
    repo: Path,
    *,
    git: Callable[[list[str], Path], subprocess.CompletedProcess[str]] | None = None,
) -> bool:
    """`git merge-base --is-ancestor {commit} {running}` で、running の commit が commit を含むかを返却する。"""
    call = run_git if git is None else git
    try:
        completed = call(["merge-base", "--is-ancestor", commit, running], repo)
    except TimeoutError as error:
        raise CommitCheckError(str(error), []) from error
    except OSError as error:
        msg = f"git を起動できません（{error}）"
        raise CommitCheckError(msg, []) from error
    if completed.returncode == _GIT_CONTAINED:
        return True
    if completed.returncode == _GIT_NOT_CONTAINED:
        return False
    output = [line for line in (completed.stderr or "").splitlines() if line.strip()]
    msg = f"git が終了コード {completed.returncode} で終わりました"
    raise CommitCheckError(msg, output)


def run_git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    """`git -C {cwd} {引数}` を子プロセスで呼び、終了コードと出力を返却する（git が無ければ OSError をそのまま、上限までに終わらなければ TimeoutError を送出する）。"""
    timeout = wait_limits.env_sec(os.environ, _GIT_TIMEOUT_ENV)
    try:
        return subprocess.run(
            ["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False, timeout=timeout
        )
    except subprocess.TimeoutExpired as error:
        limit = wait_limits.describe_env(timeout, _GIT_TIMEOUT_ENV)
        msg = f"git {args[0]} が終わりません。時間切れ: {limit}"
        raise TimeoutError(msg) from error


def unit_text(
    python_path: str,
    plugin_root: Path,
    env_lines: Sequence[str],
    log_file: Path,
    *,
    pinned: bool = False,
    stop_timeout: float,
) -> str:
    """`mindstella.service` の中身を返却する。`pinned` が真なら、起動するフォルダを指定として記録する。"""
    interval, burst = UNIT_START_LIMIT
    entry = find_server_entry(plugin_root) or SERVER_ENTRIES[0]
    lines = [
        "[Unit]",
        "Description=MindStella の常駐サーバー",
        f"StartLimitIntervalSec={interval}",
        f"StartLimitBurst={burst}",
        "",
        "[Service]",
        "Type=exec",
        f"{_EXEC_PREFIX}{_unit_quote(python_path)} {_unit_quote(str(plugin_root / entry))}",
        *env_lines,
        # 記録のファイルは常駐サーバーが自分で書き込み、起動の際の出力だけを別のファイルに残す
        f"StandardOutput=truncate:{log_file.with_name(START_LOG_NAME)}",
        "StandardError=inherit",
        "Restart=on-failure",
        f"RestartSec={UNIT_RESTART_SEC}",
        # 常駐サーバーは、同じ値の Environment= から終了時の待ちの長さを決める
        f"TimeoutStopSec={stop_timeout:g}",
        # 常駐サーバーが起動した tmux のサーバー（MindStella のセッション）を、再起動で止めない
        "KillMode=process",
        "",
        "[Install]",
        "WantedBy=default.target",
        *(["", f"[{PIN_SECTION}]", f"{PIN_KEY}={plugin_root}"] if pinned else []),
        "",
    ]
    return "\n".join(lines)


def _is_passed_name(name: str) -> bool:
    """ユニットの Environment= に書き込む環境変数の名前か。"""
    return name.startswith(PASS_ENV_PREFIXES) or name in PASS_ENV_NAMES


def _env_line(name: str, value: str) -> str:
    """環境変数 1 つの `Environment=` の行を作る。"""
    return f"{_ENV_PREFIX}{_unit_quote(f'{name}={value}')}"


def caller_env_lines(environ: Mapping[str, str], log_file: Path) -> list[str]:
    """呼び出し元の環境変数のうち引き渡す名前の値を、名前の順の `Environment=` の行にする。"""
    passed = sorted(
        (name, value)
        for name, value in environ.items()
        if _is_passed_name(name) and name != LOG_FILE_ENV and value
    )
    return [
        *(_env_line(name, value) for name, value in passed),
        _env_line(LOG_FILE_ENV, str(log_file)),
    ]


def inherited_env_lines(unit: UnitSettings, port: int, log_file: Path) -> list[str]:
    """既存のユニットの `Environment=` の行から、ポートと記録のファイルの行だけを入れ替える。"""
    replaced = ("MINDSTELLA_PORT", LOG_FILE_ENV)
    kept = [line for line in unit.env_lines if _env_pair(line)[0] not in replaced]
    return [
        *kept,
        _env_line("MINDSTELLA_PORT", str(port)),
        _env_line(LOG_FILE_ENV, str(log_file)),
    ]


def restart_environ(unit: UnitSettings, environ: Mapping[str, str]) -> dict[str, str]:
    """再起動でユニットの設定を維持するために指定する環境変数を作る。ユニットに書き込まない名前は `environ` の値を残す。"""
    kept = {name: value for name, value in environ.items() if not _is_passed_name(name)}
    return {**kept, **{name: value for name, value in unit.env.items() if name != LOG_FILE_ENV}}


def unit_path(environ: Mapping[str, str]) -> Path:
    """ユニットのファイルの場所を返却する。"""
    base = environ.get("XDG_CONFIG_HOME") or ""
    return (Path(base) if base else Path.home() / ".config") / "systemd" / "user" / UNIT_NAME


def read_unit(environ: Mapping[str, str]) -> UnitSettings | None:
    """既存のユニットから、環境変数の行とその値・指定したフォルダ・起動するプラグインのフォルダを取得する。ファイルが無ければ None。"""
    path = unit_path(environ)
    if not path.exists():
        return None
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise ServerFileError(path, error) from error
    env_lines = tuple(line for line in lines if line.startswith(_ENV_PREFIX))
    pinned = [line[len(PIN_KEY) + 1 :] for line in lines if line.startswith(f"{PIN_KEY}=")]
    return UnitSettings(
        env_lines=env_lines,
        env=dict(map(_env_pair, env_lines)),
        plugin_dir=Path(pinned[0]) if pinned else None,
        server_root=_server_root(lines),
    )


def _server_root(lines: list[str]) -> Path | None:
    """`ExecStart=` の最後の引数が常駐サーバーの起点なら、それを持つプラグインのフォルダを返却する。"""
    commands = [line[len(_EXEC_PREFIX) :] for line in lines if line.startswith(_EXEC_PREFIX)]
    if not commands:
        return None
    # `unit_text` は、空白か引用符を含む引数だけを二重引用符で囲む
    quoted = re.search(r'"(?:[^"\\]|\\.)*"$', commands[0])
    argument = quoted.group(0) if quoted else commands[0].rpartition(" ")[2]
    entry = Path(_unit_unquote(argument))
    for known in SERVER_ENTRIES:
        depth = len(known.parts)
        if entry.parts[-depth:] == known.parts:
            return entry.parents[depth - 1]
    return None


def _env_pair(line: str) -> tuple[str, str]:
    """`Environment=` の行を名前と値に戻す。"""
    name, _separator, value = _unit_unquote(line[len(_ENV_PREFIX) :]).partition("=")
    return name, value


def write_unit(text: str, environ: Mapping[str, str]) -> bool:
    """ユニットのファイルを書き込む。中身が同じなら書き込まずに False を返却する。書き込めなければ ServerFileError。"""
    path = unit_path(environ)
    try:
        # 中身が同じ: 書き込まない
        if path.exists() and path.read_text(encoding="utf-8") == text:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f".{UNIT_NAME}.tmp")
        temp.write_text(text, encoding="utf-8")
        os.replace(str(temp), str(path))
    except (OSError, UnicodeDecodeError) as error:
        raise ServerFileError(path, error) from error
    return True


def run_systemctl(
    args: list[str],
    *,
    timeout: float = wait_limits.ENV_WAITS[_STOP_TIMEOUT_ENV] * STOP_COMMAND_RATIO,
) -> int:
    """`systemctl --user {引数}` を子プロセスで呼び、終了コードを返却する。`systemctl` が無ければ 127、上限を過ぎたら 124。"""
    try:
        completed = subprocess.run(
            ["systemctl", "--user", *args], capture_output=True, check=False, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        limit = wait_limits.describe_env(timeout, _STOP_TIMEOUT_ENV)
        sys.stderr.write(f"{_MESSAGE_PREFIX}systemctl {args[0]} が終わりません。時間切れ: {limit}\n")
        return _COMMAND_TIMED_OUT
    except OSError:
        return _COMMAND_NOT_FOUND
    return completed.returncode


def read_unit_state() -> str:
    """`systemctl --user is-active mindstella.service` の出力を返却する。"""
    try:
        completed = subprocess.run(
            ["systemctl", "--user", "is-active", UNIT_NAME],
            capture_output=True,
            text=True,
            check=False,
            timeout=wait_limits.env_sec(os.environ, _STATUS_TIMEOUT_ENV),
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return completed.stdout.strip()


def wait_until_ready(
    port: int,
    *,
    log_file: Path,
    log_offset: int,
    fetch: FetchFn | None = None,
    unit_state: Callable[[], str] | None = None,
    clock: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
    deadline: float | None = None,
) -> dict[str, object]:
    """起動した常駐サーバーが状態の GET に応答するまで待ち、落ちたか上限を過ぎたら理由の例外を送出する。"""
    read_status = fetch_status if fetch is None else fetch
    read_state = read_unit_state if unit_state is None else unit_state
    now = time.monotonic if clock is None else clock
    pause = time.sleep if sleep is None else sleep
    limit = wait_limits.env_sec(os.environ, _START_TIMEOUT_ENV)
    # 全体の期限が先に来る: 残り時間を上限にする
    is_cut_short = deadline is not None and deadline - now() < limit
    if deadline is not None and is_cut_short:
        limit = max(deadline - now(), 0.0)
    status_limit = wait_limits.env_sec(os.environ, _STATUS_TIMEOUT_ENV)
    end = now() + limit
    # 待つ回数の上限（待った秒の合計が上限を越えない回数）
    waits_left = int(limit // START_POLL_SEC) - 1
    while True:
        # 1 回の確認も、起動を待つ残り時間を超えない（残り時間が無いときも 1 回は確認する）
        status = read_status(port, timeout=min(status_limit, max(end - now(), START_POLL_SEC)))
        if isinstance(status, dict):
            return status
        state = read_state()
        # 待ち受ける前に落ちた: 起動の際の出力と追記された記録の末尾を添える
        if state in _EXITED_UNIT_STATES:
            raise ServerExitedError(state, _read_log_tail(log_file, log_offset))
        # 上限に届いた: これ以上待たない
        if waits_left <= 0 or now() >= end:
            raise ServerStartTimeoutError(limit, is_cut_short=is_cut_short)
        pause(START_POLL_SEC)
        waits_left -= 1


def _unit_quote(value: str) -> str:
    """`%` を書き換え、空白か引用符を含む値を systemd のユニットの二重引用符で囲む。"""
    value = value.replace("%", "%%")
    if not any(char in value for char in " \t\"'\\"):
        return value
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _unit_unquote(value: str) -> str:
    """`_unit_quote` の逆。囲んだ二重引用符と書き換えた文字を戻す。"""
    # 二重引用符で囲んだ値: 囲みを外し、書き換えた文字を戻す
    if len(value) > 1 and value.startswith('"') and value.endswith('"'):
        value = value[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return value.replace("%%", "%")


def _read_log_tail(log_file: Path, offset: int) -> list[str]:
    """起動の際の出力の行の後に、記録のファイルの offset より後ろに追記された行を並べた、末尾 `LOG_TAIL_LINES` 行を返却する。"""
    # 今の大きさが起動する前より小さい（世代を移したか切り詰めた）: 先頭から読み込む
    start = offset if log_file.exists() and log_file.stat().st_size >= offset else 0
    lines = [*_read_lines(log_file.with_name(START_LOG_NAME), 0), *_read_lines(log_file, start)]
    return lines[-LOG_TAIL_LINES:]


def _read_lines(path: Path, offset: int) -> list[str]:
    """ファイルの offset より後ろの行を返却する。ファイルが無ければ空。"""
    if not path.exists():
        return []
    with path.open("rb") as log:
        log.seek(offset)
        return log.read().decode("utf-8", errors="replace").splitlines()
