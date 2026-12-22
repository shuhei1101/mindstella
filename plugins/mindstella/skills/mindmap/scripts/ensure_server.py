"""mindstella の常駐サーバーが待ち受けているかを確認し、落ちていれば systemd --user のユニットを書き込んで起動する。

依存が統一される前のシステムの `python3` で起動するため、Python 3.8 で読み込める構文と標準ライブラリだけで書き込む。
使用方法:
# SessionStart のフックから呼ぶ（案内を標準出力に出し、どの結末も終了コード 0）
python3 ensure_server.py --hook
# 起動スクリプトから呼ぶ（案内を標準エラーに出し、起動できなければ終了コード 1）
python3 ensure_server.py
# このスクリプトのプラグインのフォルダでユニットを書き直し、待ち受けていても再起動する
python3 ensure_server.py --restart
# 起動も再起動もせず、同じコードで（前提の commit を含むコードで）動いているかを判定する
python3 ensure_server.py --check [--contains {commit} [--repo {フォルダ}]]
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

# 型の注釈だけで使用する（Python 3.8 の typing に TypeGuard が無いため、実行時は import しない）
if TYPE_CHECKING:
    from typing import TypeGuard

import check_env
from ports import MINDSTELLA_DEFAULT_PORT

# 待ち受けているのが mindstella かを見分ける、状態の `name`（`server.py` の同じ名前の定数と合わせる）
SERVER_NAME = "mindstella"

# 常駐サーバーの状態を読み込む GET のパス（`server.py` の同じ名前の定数と合わせる）
STATUS_PATH = "/_admin/status"

# 状態の GET 1 回を打ち切る秒数
STATUS_TIMEOUT_SEC = 1.0

# 起動してから待ち受けるまで待つ秒数
START_TIMEOUT_SEC = 10.0

# 起動を待つ間に状態を確認する間隔の秒数
START_POLL_SEC = 0.2

# 常駐サーバーが起動直後に終わったときに示す、記録の末尾の行数
LOG_TAIL_LINES = 20

# プラグインのフォルダ（`version.ini` を持つ）
PLUGIN_ROOT = Path(__file__).resolve().parents[3]

# プラグインのフォルダから常駐サーバーの起点へのパス
_SERVER_ENTRY = Path("skills") / "mindmap" / "scripts" / "server.py"

# systemd --user のユニットの名前
UNIT_NAME = "mindstella.service"

# 常駐サーバーが落ちたときに再起動するまでの秒数
UNIT_RESTART_SEC = 5

# ユニットが常駐サーバーへ記録のファイルを引き渡す環境変数の名前（server_log.py の同じ名前の定数と合わせる）
LOG_FILE_ENV = "MINDSTELLA_LOG_FILE"

# ユニットが標準出力と標準エラーを書き込む、記録のファイルと同じフォルダのファイルの名前（起動のたびに空にする）
START_LOG_NAME = "server-start.log"

# 再起動しの上限（この秒数の間にこの回数を超えて落ちたら諦める）
UNIT_START_LIMIT = (60, 3)

# ユニットの Environment= に書き込む、呼び出し元の環境変数の名前の頭
PASS_ENV_PREFIXES = ("MINDSTELLA_",)

# ユニットの Environment= に書き込む、呼び出し元の環境変数の名前（PATH は claude-balancer・claude・tmux を探すため、TMUX_TMPDIR は利用者と同じ tmux のサーバーを使用するため）
PASS_ENV_NAMES = ("PATH", "TMUX_TMPDIR", "PROJECT_INDEX_PORT", "XDG_STATE_HOME")

# 呼んだコマンドが見つからないときの終了コード（シェルと同じ）
_COMMAND_NOT_FOUND = 127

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

# 起動したときに、会話の始まりにつなげなかったツールをつなぎ修正する案内
_RECONNECT_GUIDE = "mindstella のツールが無ければ、/mcp で mindstella につなぎ直してください"

# 旧コードの常駐サーバーが待ち受けているときの、再起動する手順の案内
_RESTART_GUIDE = (
    "{プラグインのフォルダ}/bin/mindstella server restart で常駐サーバーを起動し直してください"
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
    """起動した常駐サーバーが待ち受ける前に落ちた（ユニットが failed か、再起動しを待っている）。"""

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

    def __init__(self) -> None:
        """待った秒数の上限をメッセージにする。"""
        super().__init__(f"常駐サーバーが {START_TIMEOUT_SEC:g} 秒以内に応答しません")


def main(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    fetch: Callable[[int], dict[str, object] | str | None] | None = None,
    systemctl: Callable[[list[str]], int] | None = None,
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
    args = parser.parse_args(argv)
    # 組み合わせの誤り: --contains は --check と、--repo は --contains と一緒にだけ受ける
    if args.contains is not None and not args.check:
        parser.error("--contains は --check と一緒に指定してください")
    if args.repo is not None and args.contains is None:
        parser.error("--repo は --contains と一緒に指定してください")
    env = os.environ if environ is None else environ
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
        )
        say(*lines)
        return code

    status = read_status(port)
    # ポートを別のプロセスが使用している: 起動しても待ち受けられないので起動しない
    if status == PORT_IN_USE:
        say(f"{_ERROR_PREFIX}ポート {port} は mindstella でないプロセスが使っています", _PORT_GUIDE)
        return failure
    # 待ち受けている（再起動しでない）: バージョンとプラグインのフォルダを比べる
    if isinstance(status, dict) and not args.restart:
        differences = is_outdated(status, PLUGIN_ROOT)
        # 同じコード: 何もしない
        if differences is None:
            return 0
        # 旧コード: 並行する別のセッションが使用しているため再起動せず、違いと手順を示す
        say(
            f"{_MESSAGE_PREFIX}常駐サーバーは古いコードで動いています",
            *[
                f"  {name}: 動いている {running} / インストールした {installed}"
                for name, running, installed in differences
            ],
            _RESTART_GUIDE,
        )
        return 0

    # 落ちているか再起動する: 依存を確認してからユニットを書き込んで起動する
    venv = env.get("MINDSTELLA_VENV") or ""
    venv_dir = Path(venv).expanduser() if venv else check_env.default_venv_dir()
    try:
        report = check_env.run_check_env(venv_dir)
    except (
        check_env.VenvNotFoundError,
        check_env.PythonVersionError,
        check_env.DependencyMissingError,
    ) as error:
        say(*_dependency_lines(error.report))
        return failure

    # systemd --user が使用できない: ユニットを書き込まずに止める
    if run(["show-environment"]) != 0:
        say(f"{_ERROR_PREFIX}systemd --user を使えません", _SYSTEMD_GUIDE)
        return failure
    log_path.parent.mkdir(parents=True, exist_ok=True)
    offset = log_path.stat().st_size if log_path.exists() else 0
    write_unit(unit_text(str(report["python_path"]), PLUGIN_ROOT, env, log_path), env)
    action = "restart" if args.restart else "start"
    for command in (["daemon-reload"], [action, UNIT_NAME]):
        code = run(command)
        if code != 0:
            say(
                f"{_ERROR_PREFIX}systemctl --user {' '.join(command)} が終了コード {code} で終わりました",
                f"記録: {log_path}",
            )
            return failure
    try:
        wait_until_ready(port, log_file=log_path, log_offset=offset, fetch=read_status)
    except ServerExitedError as error:
        say(f"{_ERROR_PREFIX}{error}", *error.log_tail, f"記録: {log_path}")
        return failure
    except ServerStartTimeoutError as error:
        say(f"{_ERROR_PREFIX}{error}", f"記録を確かめてください: {log_path}")
        return failure

    started = f"{_MESSAGE_PREFIX}常駐サーバーを{'起動し直しました' if args.restart else '起動しました'}（ポート {port}）"
    # フックからの呼び出しだけ、つなぎ修正する案内を添える
    if args.hook:
        say(started, _RECONNECT_GUIDE)
    else:
        say(started)
    return 0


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
    port: int, opener: urllib.request.OpenerDirector | None = None
) -> dict[str, object] | str | None:
    """`http://127.0.0.1:{port}/_admin/status` を読み込み、mindstella の状態なら返却する。

    つながらないときは None、つながるのに mindstella の応答でないときは `PORT_IN_USE` を返却する。
    """
    # 環境変数のプロキシを通さない
    client = (
        urllib.request.build_opener(urllib.request.ProxyHandler({})) if opener is None else opener
    )
    url = f"http://127.0.0.1:{port}{STATUS_PATH}"
    try:
        with client.open(url, timeout=STATUS_TIMEOUT_SEC) as response:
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
        payload = json.loads(body.decode("utf-8"))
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
    fetch: Callable[[int], dict[str, object] | str | None],
    git: Callable[[list[str], Path], subprocess.CompletedProcess[str]],
) -> tuple[int, list[str]]:
    """起動も再起動もせず、待ち受けているか・同じコードか・指定した commit を含むかを判定し、終了コードと出す行を返却する。"""
    status = fetch(port)
    if status is None:
        return 1, [f"{_ERROR_PREFIX}ポート {port} で常駐サーバーが待ち受けていません", _RESTART_GUIDE]
    if isinstance(status, str):
        return 1, [f"{_ERROR_PREFIX}ポート {port} は mindstella でないプロセスが使っています", _PORT_GUIDE]
    differences = is_outdated(status, plugin_root)
    if differences is not None:
        return 1, [
            f"{_MESSAGE_PREFIX}常駐サーバーは古いコードで動いています",
            *[
                f"  {name}: 動いている {running} / インストールした {installed}"
                for name, running, installed in differences
            ],
            _RESTART_GUIDE,
        ]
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
    except OSError as error:
        raise CommitCheckError(f"git を起動できません（{error}）", []) from error
    if completed.returncode == _GIT_CONTAINED:
        return True
    if completed.returncode == _GIT_NOT_CONTAINED:
        return False
    output = [line for line in (completed.stderr or "").splitlines() if line.strip()]
    raise CommitCheckError(f"git が終了コード {completed.returncode} で終わりました", output)


def run_git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    """`git -C {cwd} {引数}` を子プロセスで呼び、終了コードと出力を返却する（git が無ければ OSError をそのまま送出する）。"""
    return subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False
    )


def unit_text(
    python_path: str, plugin_root: Path, environ: Mapping[str, str], log_file: Path
) -> str:
    """`mindstella.service` の中身を返却する。"""
    interval, burst = UNIT_START_LIMIT
    passed = sorted(
        (name, value)
        for name, value in environ.items()
        if (name.startswith(PASS_ENV_PREFIXES) or name in PASS_ENV_NAMES)
        and name != LOG_FILE_ENV
        and value
    )
    lines = [
        "[Unit]",
        "Description=MindStella の常駐サーバー",
        f"StartLimitIntervalSec={interval}",
        f"StartLimitBurst={burst}",
        "",
        "[Service]",
        "Type=exec",
        f"ExecStart={_unit_quote(python_path)} {_unit_quote(str(plugin_root / _SERVER_ENTRY))}",
        *[f"Environment={_unit_quote(f'{name}={value}')}" for name, value in passed],
        # 記録のファイルは常駐サーバーが自分で書き込み、起動の際の出力だけを別のファイルに残す
        f"Environment={_unit_quote(f'{LOG_FILE_ENV}={log_file}')}",
        f"StandardOutput=truncate:{log_file.with_name(START_LOG_NAME)}",
        "StandardError=inherit",
        "Restart=on-failure",
        f"RestartSec={UNIT_RESTART_SEC}",
        # 常駐サーバーが起動した tmux のサーバー（MindStella のセッション）を、再起動しで止めない
        "KillMode=process",
        "",
        "[Install]",
        "WantedBy=default.target",
        "",
    ]
    return "\n".join(lines)


def write_unit(text: str, environ: Mapping[str, str]) -> bool:
    """ユニットのファイルを書き込む。中身が同じなら書き込まずに False を返却する。"""
    base = environ.get("XDG_CONFIG_HOME") or ""
    path = (Path(base) if base else Path.home() / ".config") / "systemd" / "user" / UNIT_NAME
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{UNIT_NAME}.tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(str(temp), str(path))
    return True


def run_systemctl(args: list[str]) -> int:
    """`systemctl --user {引数}` を子プロセスで呼び、終了コードを返却する。`systemctl` が無ければ 127。"""
    try:
        completed = subprocess.run(["systemctl", "--user", *args], capture_output=True, check=False)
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
        )
    except OSError:
        return ""
    return completed.stdout.strip()


def wait_until_ready(
    port: int,
    *,
    log_file: Path,
    log_offset: int,
    fetch: Callable[[int], dict[str, object] | str | None] | None = None,
    unit_state: Callable[[], str] | None = None,
    clock: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> dict[str, object]:
    """起動した常駐サーバーが状態の GET に応答するまで待ち、落ちたか上限を過ぎたら理由の例外を送信する。"""
    read_status = fetch_status if fetch is None else fetch
    read_state = read_unit_state if unit_state is None else unit_state
    now = time.monotonic if clock is None else clock
    pause = time.sleep if sleep is None else sleep
    deadline = now() + START_TIMEOUT_SEC
    # 待つ回数の上限（待った秒の合計が上限を越えない回数）
    waits_left = int(START_TIMEOUT_SEC // START_POLL_SEC) - 1
    while True:
        status = read_status(port)
        if isinstance(status, dict):
            return status
        state = read_state()
        # 待ち受ける前に落ちた: 起動の際の出力と追記された記録の末尾を添える
        if state in _EXITED_UNIT_STATES:
            raise ServerExitedError(state, _read_log_tail(log_file, log_offset))
        # 上限に届いた: これ以上待たない
        if waits_left <= 0 or now() >= deadline:
            raise ServerStartTimeoutError()
        pause(START_POLL_SEC)
        waits_left -= 1


def _unit_quote(value: str) -> str:
    """`%` を書き換え、空白か引用符を含む値を systemd のユニットの二重引用符で囲む。"""
    value = value.replace("%", "%%")
    if not any(char in value for char in " \t\"'\\"):
        return value
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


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


if __name__ == "__main__":
    sys.exit(main())
