"""tmux のペインへの入力・画面の取得と、Claude Code の会話の記録の場所の特定。

tmux と ps を子プロセスで呼ぶ。
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from mindstella.integrations.claude_code import claude_screen
from mindstella.shared import wait_limits
from mindstella.shared.inject_session import PROC_DIR, process_started_at

if TYPE_CHECKING:
    from collections.abc import Callable

    from mindstella.integrations.claude_code.claude_screen import PaneScreen

logger = logging.getLogger("claude_input")

# 打ち切りで返却する理由（呼び出し側がプロセスの終了と区別する）
TIMEOUT_REASON = "時間切れ"

# 貼り付けに使用する tmux のバッファの名前の頭（利用者のバッファを書き換えない）
_BUFFER_PREFIX = "mindstella-"

# Claude Code のプロセスからペインのプロセスまで `ps -o ppid=` でたどる段階の上限
PARENT_DEPTH_MAX = 32

# これ以下の PID に着いたら、親をたどるのをやめる（init）
_INIT_PID = 1

# `session.claude_config_dir` が無いか空のときの Claude Code の設定のフォルダ
DEFAULT_CONFIG_DIR = Path.home() / ".claude"

# Claude Code が会話の記録のフォルダ名をそのまま使用する上限の文字数（超えると先頭この文字数に `-{パスのハッシュ}` を追加する）
TRANSCRIPT_NAME_MAX = 200

# UTF-16 で 1 単位に収まる最大のコードポイント（これを超える文字は 2 単位になる）
_UTF16_SINGLE_UNIT_MAX = 0xFFFF


@dataclass(frozen=True, slots=True, kw_only=True)
class InputTarget:
    """ペインへ入力するのに要る値がそろったセッションの宛先と会話の記録の場所。"""

    # tmux のサーバーのソケット（`session.tmux` の最初の `,` より前）
    socket: str
    # Claude Code が動くペイン
    pane: str
    # 会話の記録を引く設定のフォルダ
    config_dir: Path
    # セッションの作業フォルダ（会話の記録のフォルダ名と、行の `cwd` に使用する）
    cwd: Path
    # Claude Code のプロセスの PID（終わったか・再利用されたかの確認に使用する）
    claude_pid: int
    # そのプロセスの起動時刻
    claude_started_at: str


def default_socket() -> str:
    """利用者の既定の tmux のソケットのパスを返却する。"""
    return str(Path(os.environ.get("TMUX_TMPDIR") or "/tmp") / f"tmux-{os.getuid()}" / "default")


def is_session_alive(
    target: InputTarget,
    *,
    deadline: float,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    clock: Callable[[], float] = time.monotonic,
    proc_dir: Path = PROC_DIR,
) -> str | None:
    """宛先の Claude Code が起動時刻ごと残り、宛先のペインのプロセスかその子孫かを確認し、違えば理由を返却する。"""

    def call(command: list[str]) -> subprocess.CompletedProcess[str] | str:
        """残り時間を上限にコマンドを呼ぶ。時間切れか起動できなければ理由を返却する。"""
        remaining = deadline - clock()
        if remaining <= 0:
            return TIMEOUT_REASON
        try:
            return run(command, capture_output=True, text=True, timeout=remaining, check=False)
        except subprocess.TimeoutExpired:
            return TIMEOUT_REASON
        except OSError as error:
            return f"{' '.join(command[:2])}: {error}"

    def bounded_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        """残り時間を上限に、run へそのまま引き渡す（起動時刻を ps で求めるときに使用する）。"""
        return run(command, **{**kwargs, "timeout": deadline - clock()})

    pid = target.claude_pid
    if deadline - clock() <= 0:
        return TIMEOUT_REASON
    try:
        started = process_started_at(pid, run=bounded_run, proc_dir=proc_dir)
    except subprocess.TimeoutExpired:
        return TIMEOUT_REASON
    except OSError as error:
        return f"ps -o: {error}"
    # プロセスが無い: Claude Code が終わった
    if started is None:
        return f"Claude Code のプロセス {pid} が無い"
    # 起動時刻が違う: 同じ PID を別のプロセスが使用している
    if started != target.claude_started_at:
        return f"PID {pid} が別のプロセスに使い回された"

    pane = target.pane
    shown = call(["tmux", "-S", target.socket, "display-message", "-p", "-t", pane, "#{pane_pid}"])
    if isinstance(shown, str):
        return shown
    pane_pid = shown.stdout.strip()
    if shown.returncode != 0 or not pane_pid.isdigit():
        return f"ペイン {pane} が無い"

    # Claude Code のプロセスから親へたどり、ペインのプロセスに着けばペインの中で動いている
    current = pid
    for _ in range(PARENT_DEPTH_MAX):
        if current == int(pane_pid):
            return None
        parent = call(["ps", "-o", "ppid=", "-p", str(current)])
        if isinstance(parent, str):
            return parent
        text = parent.stdout.strip()
        # 親を引けないか init に着いた: ペインの外で動いている
        if parent.returncode != 0 or not text.isdigit() or int(text) <= _INIT_PID:
            break
        current = int(text)
    return f"Claude Code がペイン {pane} の中に無い"


def main_transcript(config_dir: Path, cwd: Path, claude_session_id: str) -> Path | None:
    """設定のフォルダと作業フォルダから、Claude Code の session_id の会話の記録を返却する。サブエージェントの記録は含めない。無ければ None。"""
    paths = (folder / f"{claude_session_id}.jsonl" for folder in _transcript_folders(config_dir, cwd))
    return next((path for path in paths if path.is_file()), None)


def transcript_dirs(target: InputTarget) -> list[Path]:
    """作業フォルダに該当する会話の記録のフォルダを、Claude Code と同じ名前の作り方で引く。"""
    return _transcript_folders(target.config_dir, target.cwd)


def _transcript_folders(config_dir: Path, cwd: Path) -> list[Path]:
    """設定のフォルダの中で、作業フォルダに該当する会話の記録のフォルダを返却する。"""
    # Claude Code は UTF-16 の単位ごとに英数字以外を `-` にする。2 単位になる文字は `--` にそろえてから置き換える
    two_units = "".join(
        "--" if ord(char) > _UTF16_SINGLE_UNIT_MAX else char for char in str(cwd)
    )
    name = re.sub(r"[^A-Za-z0-9]", "-", two_units)
    projects = config_dir / "projects"
    # 名前が上限以内: その名前のフォルダだけ（無くてもよい）
    if len(name) <= TRANSCRIPT_NAME_MAX:
        return [projects / name]
    # 上限を超える: Claude Code が末尾に追加するパスのハッシュは作らず、先頭が同じフォルダを全て引く
    if not projects.is_dir():
        return []
    prefix = f"{name[:TRANSCRIPT_NAME_MAX]}-"
    return [path for path in projects.iterdir() if path.name.startswith(prefix)]


def read_screen(
    socket: str,
    pane: str,
    *,
    deadline: float,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    clock: Callable[[], float] = time.monotonic,
) -> PaneScreen | str:
    """ペインの状態と装飾つきの描画を、1 回の tmux の呼び出しで参照する（カーソルと描画の時点をそろえる）。参照できなければ理由を返却する。"""
    remaining = deadline - clock()
    if remaining <= 0:
        return TIMEOUT_REASON
    command = [
        *("tmux", "-S", socket, "display-message", "-p", "-t", pane, claude_screen.PANE_STATE_FORMAT),
        ";",
        *("capture-pane", "-p", "-e", "-t", pane),
    ]
    try:
        completed = run(command, capture_output=True, encoding="utf-8", errors="replace", timeout=remaining, check=False)
    except subprocess.TimeoutExpired:
        return TIMEOUT_REASON
    except OSError as error:
        return f"tmux capture-pane: {error}"
    if completed.returncode != 0:
        return f"tmux capture-pane: 終了コード {completed.returncode}"
    try:
        return claude_screen.parse_screen(completed.stdout)
    except ValueError as error:
        return str(error)


def new_buffer_name() -> str:
    """貼り付けごとに重複しない、tmux のバッファの名前を返却する。

    バッファは tmux サーバーの全てのセッションで共有されるため、固定の名前にすると、同時の貼り付けで別のワークスペースの文字列が入る。
    """
    return f"{_BUFFER_PREFIX}{uuid.uuid4()}"


def paste_to_pane(
    target: InputTarget,
    text: str,
    *,
    deadline: float,
    on_entering: Callable[[], None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
    clock: Callable[[], float] = time.monotonic,
) -> str | None:
    """文字列をブラケットペーストでペインへ貼り、`Enter` で確定する。失敗の理由を返却する（成功なら None）。

    貼った後は、`deadline` を過ぎていても `Enter` を送信する（確定されない文字列を入力欄に残さない）。
    """
    # どのコマンドもソケットを `-S` で指し、環境変数 `TMUX` に頼らない
    tmux = ["tmux", "-S", target.socket]
    name = new_buffer_name()
    load = [*tmux, "load-buffer", "-b", name, "-"]
    paste = [*tmux, "paste-buffer", "-p", "-d", "-b", name, "-t", target.pane]
    # 呼ぶ前に打ち切りの時刻を過ぎている: バッファを作らない
    if deadline <= clock():
        return TIMEOUT_REASON
    timed_out = False
    reason = call_before(load, deadline=deadline, stdin=text.encode("utf-8"), run=run, clock=clock)
    if reason is None:
        try:
            reason = call_before(paste, deadline=deadline, stdin=None, run=run, clock=clock, raises_timeout=True)
        except subprocess.TimeoutExpired:
            # 貼られた可能性がある: 確定へ進む
            logger.info("paste-buffer が時間内に終わらないため、貼られたものとして確定します")
            timed_out = True
    # 貼れなかった: 確定せずに、残ったバッファを削除する
    if reason is not None:
        _delete_buffer(target, name, timeout=wait_limits.sec("claude_input.enter"), run=run)
        return reason
    if on_entering is not None:
        on_entering()
    started = clock()
    reason = press_enter(target, run=run)
    # 貼り付けが終わったかが分からない: 確定と合わせた上限までに、残ったバッファを削除する
    if timed_out:
        _delete_buffer(target, name, timeout=wait_limits.sec("claude_input.enter") - (clock() - started), run=run)
    return reason


def _delete_buffer(
    target: InputTarget, name: str, *, timeout: float, run: Callable[..., subprocess.CompletedProcess[bytes]]
) -> None:
    """貼り付けのバッファを削除する。削除できなければ記録し、送出も返却もしない。"""
    reason = "残りの時間がありません"
    if timeout > 0:
        try:
            completed = run(
                ["tmux", "-S", target.socket, "delete-buffer", "-b", name],
                timeout=timeout,
                check=False,
                capture_output=True,
            )
        except (subprocess.TimeoutExpired, OSError) as error:
            reason = str(error)
        else:
            if completed.returncode == 0:
                return
            reason = f"終了コード {completed.returncode}"
    logger.warning("tmux のバッファを削除できません（%s: %s）", name, reason)


def call_before(
    command: list[str],
    *,
    deadline: float,
    stdin: bytes | None,
    run: Callable[..., subprocess.CompletedProcess[bytes]],
    clock: Callable[[], float],
    raises_timeout: bool = False,
) -> str | None:
    """打ち切りの時刻までに tmux のコマンドを呼び、失敗の理由を返却する（成功なら None）。"""
    remaining = deadline - clock()
    # 打ち切りの時刻を過ぎた: 呼ばない
    if remaining <= 0:
        return TIMEOUT_REASON
    name = f"tmux {command[3]}"
    try:
        completed = run(command, input=stdin, timeout=remaining, check=False, capture_output=True)
    except subprocess.TimeoutExpired:
        if raises_timeout:
            raise
        return f"{name}: 時間切れ: {wait_limits.describe('claude_input.paste')}"
    except OSError as error:
        return f"{name}: {error}"
    return None if completed.returncode == 0 else f"{name}: 終了コード {completed.returncode}"


def press_enter(
    target: InputTarget,
    *,
    run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
) -> str | None:
    """ペインへ `Enter` を送信する。失敗の理由を返却する（成功なら None）。時間切れは、送信された可能性がある。"""
    command = ["tmux", "-S", target.socket, "send-keys", "-t", target.pane, "Enter"]
    try:
        completed = run(command, timeout=wait_limits.sec("claude_input.enter"), check=False, capture_output=True)
    except subprocess.TimeoutExpired:
        return TIMEOUT_REASON
    except OSError as error:
        return f"tmux send-keys: {error}"
    return None if completed.returncode == 0 else f"tmux send-keys: 終了コード {completed.returncode}"
