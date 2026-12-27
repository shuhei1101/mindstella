"""ツールの呼び出しが運んだセッションの値をワークスペースごとの宛先として持ち、まとめて送信した後にそのペインへ件数の 1 行（ターンプロンプトがあれば、その本文を続けた文字列）を貼る。

貼る前に宛先の Claude Code が生きているかを確認し、貼った後に Claude Code の会話の記録に入ったかを確認する。
tmux と ps を子プロセスで呼び、会話の記録（jsonl）を読み込む。
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import state
from inject_session import PROC_DIR, process_started_at
from prompt_files import TURN_PROMPTS_FILE, join_prompts, load_prompts
from store import is_dict, is_list

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

logger = logging.getLogger(__name__)

# `{count}` に件数を入れて貼る 1 行。`[mindstella]` は `session` が利用者の発言と見分けるマーカー
INPUT_TEMPLATE = "[mindstella] ユーザーからのコメントが {count} 件届きました。再読み込みしてください。"

# コメントと案の選択を一緒に送信したときと、案の選択だけを送信したときに貼る 1 行
MIXED_INPUT_TEMPLATE = (
    "[mindstella] ユーザーからのコメントが {count} 件と案の選択が {choices} 件届きました。"
    "再読み込みしてください。"
)
# 入力の件数の 1 行の後ろに空行を挟んで続ける、ターンプロンプトの見出しの行
TURN_PROMPT_HEADING = "## ターンプロンプト"

CHOICE_INPUT_TEMPLATE = (
    "[mindstella] ユーザーからの案の選択が {choices} 件届きました。再読み込みしてください。"
)

# 貼り付けの鍵を取ってから、生きているかの確認と tmux の 3 つのコマンドを打ち切るまでの秒数
# 端末の負荷が高いと 0.5 秒を超え、貼った文字列が確定されずに残ったため、大きく取る（#1083 で見直すまでの暫定の値）
PASTE_DEADLINE_SEC = 10.0

# tmux の 3 つのコマンドを終えてから、届いたかの確認を打ち切るまでの秒数
CONFIRM_DEADLINE_SEC = 5.0

# 打ち切りで返却する理由（呼び出し側がプロセスの終了と区別する）
TIMEOUT_REASON = "時間切れ"

# `Enter` の後、追記された行を再読み込みする間隔（秒）
DELIVERY_POLL_SEC = 0.05

# `load-buffer` と `paste-buffer` で使用する名前の付いたバッファ（利用者のバッファを書き換えない）
PASTE_BUFFER = "mindstella-input"

# Claude Code のプロセスからペインのプロセスまで `ps -o ppid=` でたどる段階の上限
PARENT_DEPTH_MAX = 32

# これ以下の PID に着いたら、親をたどるのをやめる（init）
_INIT_PID = 1

# `session.claude_config_dir` が無いか空のときの Claude Code の設定のフォルダ
DEFAULT_CONFIG_DIR = Path.home() / ".claude"

# 状態のフォルダに記録はあるが、ペインへ貼らない MindStella のセッションの宛先（クローズ待ち・止まっている）
BLOCKED = "blocked"

# ペインへ貼る MindStella のセッションの状態
_DELIVERABLE_STATUS = "running"

# Claude Code が会話の記録のフォルダ名をそのまま使用する上限の文字数（超えると先頭この文字数に `-{パスのハッシュ}` を追加する）
TRANSCRIPT_NAME_MAX = 200

# UTF-16 で 1 単位に収まる最大のコードポイント（これを超える文字は 2 単位になる）
_UTF16_SINGLE_UNIT_MAX = 0xFFFF


@dataclass(frozen=True, slots=True, kw_only=True)
class Session:
    """ツールの引数 `session` を読み込んだ、ツールを呼んだセッションの値。"""

    # セッションの作業フォルダ（絶対パス）
    cwd: Path
    # セッションの `CLAUDE_CONFIG_DIR`
    claude_config_dir: Path
    # セッションの `TMUX`（tmux の外なら None）
    tmux: str | None = None
    # セッションの `TMUX_PANE`（tmux の外なら None）
    tmux_pane: str | None = None
    # Claude Code のプロセスの PID
    claude_pid: int | None = None
    # そのプロセスの起動時刻（`inject_session.process_started_at` の値）
    claude_started_at: str | None = None
    # Claude Code のセッションの ID（フックの入力の `session_id`）
    claude_session_id: str | None = None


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


class InputTargets:
    """ワークスペースの絶対パスごとに、最後にツールを呼んだセッションの宛先を 1 つ持つ台帳。"""

    def __init__(
        self,
        *,
        state_root: Path | None = None,
        workspace_id: Callable[[Path], str] | None = None,
        restarter: Callable[[Path], bool] | None = None,
        waiter: Callable[[Path], bool] | None = None,
    ) -> None:
        """空の台帳と、台帳の鍵・ペインごとの入力の鍵・貼り付けの鍵を作る。

        `state_root` と `workspace_id`（フォルダからワークスペースの ID を引く関数）を引き渡すと、
        状態のフォルダの MindStella のセッションを、最後にツールを呼んだセッションより先に宛先にする。
        """
        self._state_root = state_root
        self._workspace_id = workspace_id
        # MindStella のセッションを契機 comment で再起動し、準備ができたかを返却する関数
        self._restarter = restarter
        # 再起動の途中の MindStella のセッションが running になるまで待ち、running になったかを返却する関数
        self._waiter = waiter
        # ワークスペース → 宛先（最後のセッションが tmux の外なら None）
        self._targets: dict[Path, InputTarget | None] = {}
        self._guard = threading.Lock()
        # (ソケット, ペイン) → ペインごとの入力の鍵（同じペインへ同時に送信された 2 回の入力と確認を重ねない）
        self._pane_locks: dict[tuple[str, str], threading.Lock] = {}
        # (ソケット, ペイン) → MCP の再接続の鍵（同じペインへの再接続を同時に 1 件だけにする）
        self._reconnect_locks: dict[tuple[str, str], threading.Lock] = {}
        # プロセスの中の 1 本の貼り付けの鍵（名前の付いたバッファを共有するため、貼り付けを重ねない）
        self._paste_lock = threading.Lock()

    @property
    def paste_lock(self) -> threading.Lock:
        """プロセスの中の 1 本の貼り付けの鍵を返却する。"""
        return self._paste_lock

    def pane_lock(self, socket: str, pane: str) -> threading.Lock:
        """同じペインへの入力を重ねないための鍵を返却する。"""
        with self._guard:
            return self._pane_locks.setdefault((socket, pane), threading.Lock())

    def reconnect_lock(self, socket: str, pane: str) -> threading.Lock:
        """同じペインへの MCP の再接続を同時に 1 件にするための鍵を返却する。"""
        with self._guard:
            return self._reconnect_locks.setdefault((socket, pane), threading.Lock())

    def remember(self, root: Path, session: Session) -> None:
        """そのワークスペースの宛先を、引き渡したセッションの宛先にする（tmux の外なら宛先を削除する）。"""
        target = input_target(session)
        with self._guard:
            self._targets[root.resolve()] = target

    def target_of(self, root: Path) -> InputTarget | str | None:
        """そのワークスペースの宛先を返却する。MindStella のセッションが貼れない状態なら `BLOCKED`。"""
        resolved = root.resolve()
        # 状態のフォルダに MindStella のセッションの記録があれば、そちらで決める
        if self._state_root is not None and self._workspace_id is not None:
            found = mindstella_session_target(
                self._state_root, self._workspace_id(resolved), cwd=resolved
            )
            if found is not None:
                return found
        with self._guard:
            return self._targets.get(resolved)

    def enter(self, root: Path, count: int, *, choices: int = 0) -> bool:
        """そのワークスペースの宛先へ、届いた件数の 1 行と、あればターンプロンプトを入力し、会話の記録に入ったかを返却する。"""
        target = self.target_of(root)
        # MindStella のセッションがクローズ待ちか止まっている: 貼らない
        if target == BLOCKED:
            logger.info(
                "MindStella のセッションがクローズ待ちか止まっているため、Claude Code へ入力しません"
            )
            return False
        # ターンプロンプト（入力するたびに読み直す）
        turn_prompt = join_prompts(load_prompts(TURN_PROMPTS_FILE, root))
        # 宛先が無い: ペインの鍵を作らない
        if target is None or isinstance(target, str):
            return enter_to_claude(
                None, count, choices=choices, turn_prompt=turn_prompt, pane_lock=None, paste_lock=self._paste_lock
            )
        pane_lock = self.pane_lock(target.socket, target.pane)
        return enter_to_claude(
            target,
            count,
            choices=choices,
            turn_prompt=turn_prompt,
            pane_lock=pane_lock,
            paste_lock=self._paste_lock,
        )

    def enter_or_restart(self, root: Path, count: int, *, choices: int = 0) -> tuple[bool, bool]:
        """宛先へ入力し、MindStella のセッションが落ちていれば再起動してから入力する。

        `(entered, restarted)` を返却する。
        """
        current = None
        if self._state_root is not None and self._workspace_id is not None:
            current = state.read_session(self._state_root, self._workspace_id(root.resolve()))
        # MindStella のセッションが無い: 再起動せずに入力する
        if current is None:
            return self.enter(root, count, choices=choices), False
        # 再起動の途中: 準備ができるのを待ってから入力する（待てなければスレッドに残す）
        if current.status == "restarting":
            if self._waiter is None or not self._waiter(root):
                return False, False
            return self.enter(root, count, choices=choices), False
        # クローズ待ち・再起動できない: 入力せずスレッドに残す
        if current.close_pending or self._restarter is None:
            return False, False
        # 貼れる状態: 入力できればそのまま（落ちていて貼れなければ再起動する）
        if current.status == _DELIVERABLE_STATUS:
            entered = self.enter(root, count, choices=choices)
            if entered:
                return True, False
        if not self._restarter(root):
            return False, False
        return self.enter(root, count, choices=choices), True


def mindstella_session_target(
    state_root: Path, workspace_id: str, *, cwd: Path, proc_dir: Path = PROC_DIR
) -> InputTarget | str | None:
    """状態のフォルダの MindStella のセッションから宛先を返却する。

    記録が running でクローズ待ちでなければ宛先、記録があって条件に合わなければ `BLOCKED`、記録が無ければ None。
    """
    current = state.read_session(state_root, workspace_id)
    if current is None:
        return None
    # 貼れる状態でない・宛先の値がそろわない: 貼らない
    if (
        current.status != _DELIVERABLE_STATUS
        or current.close_pending
        or current.pane is None
        or current.pid is None
        or current.pid_started_at is None
    ):
        return BLOCKED
    return InputTarget(
        socket=current.socket or _default_socket(),
        pane=current.pane,
        config_dir=_process_config_dir(current.pid, proc_dir),
        cwd=cwd,
        claude_pid=current.pid,
        claude_started_at=current.pid_started_at,
    )


def _default_socket() -> str:
    """利用者の既定の tmux のソケットのパスを返却する。"""
    return str(Path(os.environ.get("TMUX_TMPDIR") or "/tmp") / f"tmux-{os.getuid()}" / "default")


def _process_config_dir(pid: int, proc_dir: Path) -> Path:
    """プロセスの環境変数の CLAUDE_CONFIG_DIR を返却する。読み込めなければ既定の設定のフォルダ。"""
    try:
        raw = (proc_dir / str(pid) / "environ").read_bytes()
    except OSError:
        return DEFAULT_CONFIG_DIR
    for entry in raw.split(b"\0"):
        name, _, value = entry.partition(b"=")
        if name == b"CLAUDE_CONFIG_DIR" and value:
            return Path(value.decode("utf-8", errors="replace"))
    return DEFAULT_CONFIG_DIR


def parse_session(raw: Mapping[str, object] | None) -> Session | None:
    """ツールの引数 `session` を `Session` にする。作業フォルダが読み込めなければ None。"""
    if raw is None:
        return None
    cwd = raw.get("cwd")
    # 作業フォルダが空でない絶対パスの文字列でない: 相対パスを解けない
    if not isinstance(cwd, str) or not cwd or not Path(cwd).is_absolute():
        return None
    config_dir = _text_or_none(raw.get("claude_config_dir"))
    started_at = _text_or_none(raw.get("claude_started_at"))
    pid = raw.get("claude_pid")
    return Session(
        cwd=Path(cwd),
        claude_config_dir=Path(config_dir) if config_dir else DEFAULT_CONFIG_DIR,
        tmux=_text_or_none(raw.get("tmux")),
        tmux_pane=_text_or_none(raw.get("tmux_pane")),
        # bool は int の仲間なので除く
        claude_pid=pid if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 else None,
        claude_started_at=" ".join(started_at.split()) if started_at else None,
        claude_session_id=_text_or_none(raw.get("claude_session_id")),
    )


def _text_or_none(value: object) -> str | None:
    """空でない文字列ならそのまま、それ以外は None を返却する。"""
    return value if isinstance(value, str) and value else None


def input_target(session: Session) -> InputTarget | None:
    """セッションから送信先を作る。ペインへ入力するのに要る値が欠けていれば None。"""
    if (
        session.tmux is None
        or session.tmux_pane is None
        or session.claude_pid is None
        or session.claude_started_at is None
    ):
        return None
    return InputTarget(
        socket=session.tmux.split(",", 1)[0],
        pane=session.tmux_pane,
        config_dir=session.claude_config_dir,
        cwd=session.cwd,
        claude_pid=session.claude_pid,
        claude_started_at=session.claude_started_at,
    )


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


def transcript_dirs(target: InputTarget) -> list[Path]:
    """作業フォルダに該当する会話の記録のフォルダを、Claude Code と同じ名前の作り方で引く。"""
    # Claude Code は UTF-16 の単位ごとに英数字以外を `-` にする。2 単位になる文字は `--` にそろえてから置き換える
    two_units = "".join(
        "--" if ord(char) > _UTF16_SINGLE_UNIT_MAX else char for char in str(target.cwd)
    )
    name = re.sub(r"[^A-Za-z0-9]", "-", two_units)
    projects = target.config_dir / "projects"
    # 名前が上限以内: その名前のフォルダだけ（無くてもよい）
    if len(name) <= TRANSCRIPT_NAME_MAX:
        return [projects / name]
    # 上限を超える: Claude Code が末尾に追加するパスのハッシュは作らず、先頭が同じフォルダを全て引く
    if not projects.is_dir():
        return []
    prefix = f"{name[:TRANSCRIPT_NAME_MAX]}-"
    return [path for path in projects.iterdir() if path.name.startswith(prefix)]


def input_text(count: int, *, choices: int = 0, turn_prompt: str = "") -> str:
    """件数を入れた入力の 1 行を返却する。ターンプロンプトがあれば、見出しと本文を空行を挟んで続ける。"""
    # 案の選択が無い
    if choices == 0:
        line = INPUT_TEMPLATE.format(count=count)
    # 案の選択だけ
    elif count == 0:
        line = CHOICE_INPUT_TEMPLATE.format(choices=choices)
    else:
        line = MIXED_INPUT_TEMPLATE.format(count=count, choices=choices)
    # ターンプロンプトが無い: 件数の 1 行だけ（改行を含まない）
    if not turn_prompt:
        return line
    return f"{line}\n\n{TURN_PROMPT_HEADING}\n\n{turn_prompt}"


def snapshot_sizes(folders: list[Path]) -> dict[Path, int]:
    """フォルダごとに直下の各 jsonl の大きさを記録する（無いフォルダは飛ばす）。"""
    sizes: dict[Path, int] = {}
    for folder in folders:
        # フォルダが無い: 新規の会話が最初の行を書き込むまで jsonl を作らない
        if not folder.is_dir():
            continue
        for path in folder.glob("*.jsonl"):
            sizes[path] = path.stat().st_size
    return sizes


def find_delivery(folders: list[Path], sizes: dict[Path, int], *, cwd: Path, text: str) -> bool:
    """記録した位置より後ろへ追記された行に、入力が会話か待ち行列に入ったマーカーがあるかを返却する。"""
    return any(_is_delivery(record, cwd=cwd, text=text) for record in read_appended(folders, sizes))


def read_appended(folders: list[Path], sizes: dict[Path, int]) -> Iterator[dict[str, object]]:
    """記録した位置より後ろへ追記された会話の記録の行を、順に返却する。"""
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in folder.glob("*.jsonl"):
            # 記録した位置の後ろから読み込む（記録に無いファイルは先頭から）。書き込みかけの行（最後の改行より後ろ）は読み込まない
            with path.open("rb") as stream:
                stream.seek(sizes.get(path, 0))
                appended = stream.read()
            complete = appended[: appended.rfind(b"\n") + 1]
            for line in complete.splitlines():
                try:
                    record = cast("object", json.loads(line))
                except ValueError:
                    # 読み込めない行は飛ばす
                    continue
                if is_dict(record):
                    yield record


def _is_delivery(record: dict[str, object], *, cwd: Path, text: str) -> bool:
    """会話の記録の 1 行が、入力が入った user の行か、待ち行列へ入った行かを返却する。"""
    # 処理中で入力が待ち行列に入った（この行は本文も `cwd` も持たない）
    if record.get("type") == "queue-operation":
        return record.get("operation") == "enqueue"
    # 入力を待っていた Claude Code の会話に、入力した文字列が入った
    return (
        record.get("type") == "user"
        and record.get("cwd") == str(cwd)
        and text in message_text(record)
    )


def message_text(record: dict[str, object]) -> str:
    """user の行の本文（`message.content` の文字列か、`text` の要素の文字列）を 1 つの文字列にして返却する。"""
    message = record.get("message")
    content = message.get("content") if is_dict(message) else None
    # 本文が文字列
    if isinstance(content, str):
        return content
    # 本文が要素の並び: `text` の要素の文字列をつなぐ
    if is_list(content):
        return "".join(str(block.get("text", "")) for block in content if is_dict(block))
    return ""


def paste_to_pane(
    target: InputTarget,
    text: str,
    *,
    deadline: float,
    run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
    clock: Callable[[], float] = time.monotonic,
) -> str | None:
    """文字列をブラケットペーストでペインへ貼り、`Enter` で確定する。失敗の理由を返却する（成功なら None）。"""
    # どのコマンドもソケットを `-S` で指し、環境変数 `TMUX` に頼らない
    tmux = ["tmux", "-S", target.socket]
    pane = target.pane
    commands: list[tuple[list[str], bytes | None]] = [
        ([*tmux, "load-buffer", "-b", PASTE_BUFFER, "-"], text.encode("utf-8")),
        ([*tmux, "paste-buffer", "-p", "-d", "-b", PASTE_BUFFER, "-t", pane], None),
        ([*tmux, "send-keys", "-t", pane, "Enter"], None),
    ]
    for command, stdin in commands:
        name = f"tmux {command[3]}"
        remaining = deadline - clock()
        # 打ち切りの時刻を過ぎた: 残りを呼ばない
        if remaining <= 0:
            return TIMEOUT_REASON
        try:
            completed = run(
                command, input=stdin, timeout=remaining, check=False, capture_output=True
            )
        except subprocess.TimeoutExpired:
            return f"{name}: 時間内に終わらない"
        except OSError as error:
            return f"{name}: {error}"
        # 終了コードが 0 以外: 残りを呼ばない
        if completed.returncode != 0:
            return f"{name}: 終了コード {completed.returncode}"
    return None


def enter_to_claude(
    target: InputTarget | None,
    count: int,
    *,
    choices: int = 0,
    turn_prompt: str = "",
    pane_lock: threading.Lock | None,
    paste_lock: threading.Lock,
    run: Callable[..., subprocess.CompletedProcess[Any]] = subprocess.run,  # pyright: ignore[reportExplicitAny] subprocess.run を差し替える引数で、文字列で受ける確認とバイト列で受ける貼り付けの両方へ同じ run を引き渡す
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    proc_dir: Path = PROC_DIR,
) -> bool:
    """宛先が生きていれば届いた件数の 1 行をペインへ貼り、上限までに会話の記録に入ったかを返却する。入力できなかった理由は記録する。"""
    # 宛先が無い（セッションを受けていないか tmux の外）: ps・tmux を呼ばない
    if target is None or pane_lock is None:
        logger.info("宛先のセッションが無いか tmux の外のため、Claude Code へ入力しません")
        return False
    # 同じペインへ同時に送信された入力と確認を重ねない
    with pane_lock:
        text = input_text(count, choices=choices, turn_prompt=turn_prompt)
        # 届いたかは、利用者の記載によらない件数の行で判定する
        count_line = text.partition("\n")[0]
        sizes = snapshot_sizes(transcript_dirs(target))
        # 名前の付いたバッファを共有するため、生きているかの確認と貼り付けだけを貼り付けの鍵の中で行う
        with paste_lock:
            deadline = clock() + PASTE_DEADLINE_SEC
            ended = is_session_alive(
                target, deadline=deadline, run=run, clock=clock, proc_dir=proc_dir
            )
            # 宛先のセッションが終わった: 別のプロセスへ貼らない
            if ended is not None:
                logger.warning(
                    "宛先のセッションが終わったため、Claude Code へ入力しません（%s）", ended
                )
                return False
            reason = paste_to_pane(target, text, deadline=deadline, run=run, clock=clock)
        # 貼れなかった: 会話の記録は再読み込みしない
        if reason is not None:
            logger.warning("Claude Code へ入力できません（%s）", reason)
            return False
        # 貼り終えてから上限まで、追記された行を再読み込みする（新規の会話のフォルダが貼った後に作られても検出するため、毎回引き直す）
        # 待った秒の合計も上限を越えないよう、待った秒を誤差なく合計して残りを出す
        confirm_deadline = clock() + CONFIRM_DEADLINE_SEC
        waited: list[float] = []
        while True:
            if find_delivery(transcript_dirs(target), sizes, cwd=target.cwd, text=count_line):
                return True
            remaining = min(confirm_deadline - clock(), CONFIRM_DEADLINE_SEC - math.fsum(waited))
            if remaining <= 0:
                break
            wait = min(DELIVERY_POLL_SEC, remaining)
            sleep(wait)
            waited.append(wait)
        logger.warning("Claude Code の会話の記録に入力が入りません（%s 秒）", CONFIRM_DEADLINE_SEC)
        return False
