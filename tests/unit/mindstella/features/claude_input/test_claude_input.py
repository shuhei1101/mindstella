"""claude_input.py（まとめて送信した後の Claude Code への入力：送信先・tmux への貼り付け・会話の記録での確認）の単体テスト。"""

from __future__ import annotations

import json
import logging
import math
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

from fakes import ignoring_args
from mindstella.features.claude_input import claude_input, first_message_records, input_records
from mindstella.features.claude_input.claude_input import InputPlan
from mindstella.features.claude_input.claude_screen import PaneScreen, parse_screen
from mindstella.features.claude_input.first_message_records import FirstMessageRecord
from mindstella.features.claude_input.input_records import (
    ChoiceSend,
    CommentSend,
    InputRecord,
    LastInput,
)
from mindstella.shared import state, wait_limits
from mindstella.shared.errors import SchemaMismatchError
from mindstella.shared.state import SessionState
from wait_helpers import set_waits

if TYPE_CHECKING:
    from collections.abc import Callable

    from mindstella.features.claude_input.claude_screen import BoxState
    from mindstella.features.claude_input.first_message_records import FirstMessageStatus
    from mindstella.features.claude_input.input_records import Send
    from mindstella.features.claude_input.response_state import InputOutcome

# 会話の記録の user の行に入る作業フォルダと、そのフォルダに該当する会話の記録のフォルダ名
WORK_DIR = Path("/work/ws")
WORK_FOLDER_NAME = "-work-ws"

# 届いたかの判定で探す、入力した文字列
TEXT = "[mindstella] ユーザーからのコメントが 3 件届きました。再読み込みしてください。"

# 件数 2 で入力する文字列と、その UTF-8 のバイト列
INPUT_TEXT_2 = "[mindstella] ユーザーからのコメントが 2 件届きました。再読み込みしてください。"
INPUT_BYTES_2 = INPUT_TEXT_2.encode("utf-8")

# 起動の後に入力する起動メッセージ
FIRST_MESSAGE = "[mindstella] MindStella のセッションを起動しました"

# 名前が 230 文字になる作業フォルダと、その名前の先頭 200 文字（`-` を含む）
LONG_CWD = Path("/" + "a" * 229)
LONG_PREFIX = "-" + "a" * 199

# tmux の送信先（セッションの TMUX と、その最初の , より前のソケット）
TMUX = "/s,1,0"
SOCKET = "/s"
PANE = "%3"

# 宛先の Claude Code のプロセスの PID と、空白を 1 つにつめた起動時刻
CLAUDE_PID = 40
STARTED_AT = "Mon Nov 2 10:00:00 2026"

# 生きている宛先に ps・tmux が返却する値（`ps -o lstart=` は空白の並びを含む）
ALIVE_RESPONSES: dict[tuple[str, ...], tuple[int, str]] = {
    ("ps", "-o", "lstart=", "-p", "40"): (0, "Mon Nov  2 10:00:00 2026\n"),
    ("tmux", "-S", "/s", "display-message", "-p", "-t", "%3", "#{pane_pid}"): (0, "10\n"),
    ("ps", "-o", "ppid=", "-p", "40"): (0, "   20\n"),
    ("ps", "-o", "ppid=", "-p", "20"): (0, "   10\n"),
}

# ペインで直に Claude Code を動かした宛先に ps・tmux が返却する値
DIRECT_RESPONSES: dict[tuple[str, ...], tuple[int, str]] = {
    ("ps", "-o", "lstart=", "-p", "40"): (0, "Mon Nov  2 10:00:00 2026\n"),
    ("tmux", "-S", "/s", "display-message", "-p", "-t", "%3", "#{pane_pid}"): (0, "40\n"),
}

# 宛先が生きているかを確認するコマンドの鍵
LSTART_KEY = ("ps", "-o", "lstart=", "-p", "40")

# 無い /proc（起動時刻を ps -o lstart= で求めさせる）
NO_PROC_DIR = Path("/nonexistent/proc")
DISPLAY_KEY = ("tmux", "-S", "/s", "display-message", "-p", "-t", "%3", "#{pane_pid}")
PPID_40_KEY = ("ps", "-o", "ppid=", "-p", "40")
PPID_20_KEY = ("ps", "-o", "ppid=", "-p", "20")

# 呼び出しの打ち切り時刻と、その手前の時刻・過ぎた時刻
DEADLINE = 1.0
CLOCK_BEFORE = 0.0
CLOCK_AFTER = 2.0

# 会話の記録の行（jsonl の 1 行。改行で終わる）
USER_LINE = (
    json.dumps(
        {
            "type": "user",
            "cwd": "/work/ws",
            "message": {"role": "user", "content": TEXT},
        },
        ensure_ascii=False,
    )
    + "\n"
)
USER_LINE_BLOCKS = (
    json.dumps(
        {
            "type": "user",
            "cwd": "/work/ws",
            "message": {"role": "user", "content": [{"type": "text", "text": TEXT}]},
        },
        ensure_ascii=False,
    )
    + "\n"
)
USER_LINE_OTHER_CWD = (
    json.dumps(
        {"type": "user", "cwd": "/other", "message": {"role": "user", "content": TEXT}},
        ensure_ascii=False,
    )
    + "\n"
)
USER_LINE_OTHER_TEXT = (
    json.dumps(
        {
            "type": "user",
            "cwd": "/work/ws",
            "message": {"role": "user", "content": "別の発言"},
        },
        ensure_ascii=False,
    )
    + "\n"
)
ENQUEUE_LINE = json.dumps({"type": "queue-operation", "operation": "enqueue"}) + "\n"
DEQUEUE_LINE = json.dumps({"type": "queue-operation", "operation": "dequeue"}) + "\n"
PARTIAL_USER_LINE = USER_LINE.rstrip("\n")

# 入力欄の枠線
BORDER = "─" * 40


def _screen(typed: str = "", *, visible: bool = True, in_mode: int = 0) -> str:
    """入力欄に typed がある画面の、状態の行と描画を作る。visible が偽なら、入力欄の無い画面になる。"""
    return f"{int(visible)} 2 {in_mode}\n会話\n{BORDER}\n❯\xa0{typed}\n{BORDER}\n  状態"


def _screen_state(screen: PaneScreen | str) -> tuple[bool, int, bool] | None:
    """画面のカーソルとモードの状態を返却する。理由の文字列なら None。"""
    if isinstance(screen, str):
        return None
    return screen.cursor_visible, screen.cursor_row, screen.in_mode


def _plan(text: str) -> Callable[[], InputPlan | None]:
    """text を、記録なしで入力する内容を返却する関数を作る。"""
    return lambda: InputPlan(text=text, record=None)


def _record(
    *, newlines: int, delivered: bool = False, prompt_id: str | None = None, interrupted: str | None = None
) -> InputRecord:
    """最後の入力の結果を決めた入力の状況を作る。"""
    return InputRecord(
        session="S-0123456789ab",
        last_input=LastInput(
            claude_session_id="c1",
            sends=(CommentSend(id="TH-0-1"),),
            newlines=newlines,
            delivered=delivered,
            prompt_id=prompt_id,
        ),
        interrupted_prompt_id=interrupted,
        notified=frozenset(),
    )


def _target(tmp_path: Path) -> claude_input.InputTarget:
    """作業フォルダが `/work/ws`・設定のフォルダが tmp_path の下の送信先を作る。"""
    return claude_input.InputTarget(
        socket=SOCKET,
        pane=PANE,
        config_dir=tmp_path / "cfg",
        cwd=WORK_DIR,
        claude_pid=CLAUDE_PID,
        claude_started_at=STARTED_AT,
    )


def _target_at(config_dir: Path, cwd: Path) -> claude_input.InputTarget:
    """設定のフォルダと作業フォルダを決めた送信先を作る。"""
    return claude_input.InputTarget(
        socket=SOCKET,
        pane=PANE,
        config_dir=config_dir,
        cwd=cwd,
        claude_pid=CLAUDE_PID,
        claude_started_at=STARTED_AT,
    )


def _session(**values: object) -> claude_input.Session:
    """作業フォルダが `/work/ws`・設定のフォルダが `/c` で、values を追加したセッションを作る。"""
    return replace(claude_input.Session(cwd=WORK_DIR, claude_config_dir=Path("/c")), **values)


def _tmux_session(pane: str) -> claude_input.Session:
    """ペインへ入力するのに要る値がそろったセッションを作る。"""
    return _session(tmux=TMUX, tmux_pane=pane, claude_pid=CLAUDE_PID, claude_started_at=STARTED_AT)


def _work_folder(tmp_path: Path) -> Path:
    """作業フォルダに該当する会話の記録のフォルダ（まだ作らない）を返却する。"""
    return tmp_path / "cfg" / "projects" / WORK_FOLDER_NAME


class _FakeTime:
    """時刻を記録し、待つと待った分だけ進む偽の時計と待ち。"""

    def __init__(self) -> None:
        """時刻を 0 から始め、待った秒を記録する入れ物を作る。"""
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        """今の時刻を返却する。"""
        return self.now

    def sleep(self, seconds: float) -> None:
        """待たずに、待った秒を記録して時刻を進める。"""
        self.sleeps.append(seconds)
        self.now += seconds


class _Runner:
    """ps・tmux の呼び出しを記録し、決めた結果を返却する偽の `run`。

    `responses` にあるコマンドはその終了コードと標準出力を返却する。
    無い tmux のコマンドはサブコマンドの名前ごとの `outcomes`（既定 0）、無い ps は終了コード 1 を返却する。
    """

    def __init__(
        self,
        *,
        responses: dict[tuple[str, ...], tuple[int, str]] | None = None,
        outcomes: dict[str, int | Exception] | None = None,
        on_call: Callable[[list[str]], None] | None = None,
        screens: list[str] | None = None,
    ) -> None:
        """コマンドごとの応答・tmux のサブコマンドごとの結果・呼ばれたときに動かす処理・順に返却する画面を受け取る。"""
        self.commands: list[list[str]] = []
        self.kwargs: list[dict[str, object]] = []
        self._responses = ALIVE_RESPONSES if responses is None else responses
        self._outcomes = {} if outcomes is None else outcomes
        self._on_call = on_call
        self._screens = [_screen()] if screens is None else list(screens)

    def __call__(self, command: list[str], **kwargs: object) -> subprocess.CompletedProcess[object]:
        """呼ばれた引数を記録し、決めた結果（終了コードと標準出力・例外）を返却する。"""
        returncode, stdout = self._record(command, kwargs)
        return subprocess.CompletedProcess(
            args=command, returncode=returncode, stdout=_as_output(stdout, kwargs)
        )

    def text(self, command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        """標準出力を文字列で受ける呼び出し元へ引き渡す `run`。"""
        returncode, stdout = self._record(command, kwargs)
        return subprocess.CompletedProcess(args=command, returncode=returncode, stdout=stdout)

    def binary(self, command: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        """標準出力をバイト列で受ける呼び出し元へ引き渡す `run`。"""
        returncode, stdout = self._record(command, kwargs)
        return subprocess.CompletedProcess(
            args=command, returncode=returncode, stdout=stdout.encode("utf-8")
        )

    def _record(self, command: list[str], kwargs: dict[str, object]) -> tuple[int, str]:
        """呼ばれた引数を記録し、決めた終了コードと標準出力を返却する。"""
        self.commands.append(command)
        self.kwargs.append(kwargs)
        if self._on_call is not None:
            self._on_call(command)
        return self._result_of(command)

    def _result_of(self, command: list[str]) -> tuple[int, str]:
        """コマンドの終了コードと標準出力を決める（tmux の決めた例外は送出する）。"""
        # 応答を決めたコマンド: その値
        if tuple(command) in self._responses:
            return self._responses[tuple(command)]
        # 応答を決めていない ps: プロセスが無い
        if command[0] == "ps":
            return 1, ""
        # tmux の書き込みのコマンド: サブコマンドごとの結果
        outcome = self._outcomes.get(command[3], 0)
        if isinstance(outcome, Exception):
            raise outcome
        # 画面の参照: 次の画面（最後の画面は繰り返し返却する）
        if "capture-pane" in command:
            return outcome, self._screens.pop(0) if len(self._screens) > 1 else self._screens[0]
        return outcome, ""

    def tmux_subcommands(self) -> list[str]:
        """呼ばれた tmux のサブコマンドの名前を順に返却する。"""
        return [command[3] for command in self.commands if command[0] == "tmux"]

    def kwargs_of(self, subcommand: str) -> dict[str, object]:
        """最初に呼ばれた tmux のサブコマンドのキーワード引数を返却する。"""
        for command, kwargs in zip(self.commands, self.kwargs, strict=True):
            if command[0] == "tmux" and command[3] == subcommand:
                return kwargs
        msg = f"{subcommand} が呼ばれていません"
        raise AssertionError(msg)

    def called_with(self, word: str) -> bool:
        """word を引数に持つコマンドが呼ばれたかを返却する。"""
        return any(word in command for command in self.commands)


def _as_output(text: str, kwargs: dict[str, object]) -> object:
    """text か encoding で呼ばれたら文字列、無ければバイト列で標準出力を返却する。"""
    is_text = bool(kwargs.get("text") or kwargs.get("encoding") or kwargs.get("universal_newlines"))
    return text if is_text else text.encode("utf-8")


def _write_jsonl(path: Path, text: str) -> None:
    """jsonl に text をそのまま書き込む（フォルダが無ければ作る）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _append_jsonl(path: Path, text: str) -> None:
    """jsonl の末尾に text をそのまま追記する（フォルダが無ければ作る）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(text)


def _make_folders(projects: Path, names: list[str] | None) -> None:
    """projects の下に、名前ごとのフォルダを作る（names が None なら projects も作らない）。"""
    if names is None:
        return
    for name in names:
        (projects / name).mkdir(parents=True)


def _names(paths: list[Path]) -> set[str]:
    """パスの最後の名前の集合を返却する。"""
    return {path.name for path in paths}


def _prepare_transcripts(
    folder: Path, existing: str, appended: str, *, folder_exists: bool
) -> dict[Path, int]:
    """会話の記録のフォルダに、記録の前の行を書き込んで大きさを記録し、後ろの行を追記する。フォルダが無いときは何も作らず空の記録を返却する。"""
    if not folder_exists:
        return {}
    _write_jsonl(folder / "a.jsonl", existing)
    sizes = {folder / "a.jsonl": (folder / "a.jsonl").stat().st_size}
    _append_jsonl(folder / "a.jsonl", appended)
    return sizes


def test_remember() -> None:
    """後から呼んだセッションの宛先にする（正常系）。"""
    # 準備
    targets = claude_input.InputTargets()
    root = Path("/work/ws")
    # 実行・検証
    targets.remember(root, _tmux_session("%3"))
    first = targets.target_of(root)
    assert isinstance(first, claude_input.InputTarget)
    assert first.pane == "%3"
    targets.remember(root, _tmux_session("%5"))
    second = targets.target_of(root)
    assert isinstance(second, claude_input.InputTarget)
    assert second.pane == "%5"
    targets.remember(root, _session())
    assert targets.target_of(root) is None


def _write_prompt(path: Path, text: str) -> None:
    """フォルダを作って、プロンプトのファイルに書き込む。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{text}\n", encoding="utf-8")


def test_enter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """セッションを受けていないワークスペースには入力しない（正常系）。"""
    # 準備
    run = _Runner()
    monkeypatch.setattr(claude_input.subprocess, "run", run)
    targets = claude_input.InputTargets()
    # 実行
    result = targets.enter(tmp_path, 1)
    # 検証
    assert result is False
    assert run.commands == []


@pytest.mark.parametrize(
    ("files", "changed", "first", "second"),
    [
        pytest.param(
            {"config/mindstella/turn-prompts.md": "共通"},
            "config/mindstella/turn-prompts.md",
            "共通",
            "書き換え",
            id="common",
        ),
        pytest.param(
            {"config/mindstella/turn-prompts.md": "共通", "ws/.mindstella/turn-prompts.md": "固有"},
            "ws/.mindstella/turn-prompts.md",
            "共通\n\n固有",
            "共通\n\n書き換え",
            id="both",
        ),
        pytest.param(
            {"config/mindstella/session-prompts.md": "起動"},
            "ws/.mindstella/turn-prompts.md",
            "",
            "書き換え",
            id="session_only",
        ),
    ],
)
def test_enter_when_turn_prompt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    files: dict[str, str],
    changed: str,
    first: str,
    second: str,
) -> None:
    """呼ぶたびに、共通とワークスペースのターンプロンプトを読み込んで指定する（正常系）。"""
    # 準備
    passed: list[object] = []

    def _enter_to_claude(
        _target: object, plan: Callable[[], InputPlan | None], **_kwargs: object
    ) -> InputOutcome:
        """引き渡された入力の文字列のうち、件数の行と見出しの後ろを記録する。"""
        planned = plan()
        assert planned is not None
        passed.append(planned.text.partition("\n\n## ターンプロンプト\n\n")[2])
        return "delivered"

    monkeypatch.setattr(claude_input, "enter_to_claude", _enter_to_claude)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for name, text in files.items():
        _write_prompt(tmp_path / name, text)
    targets = claude_input.InputTargets()
    targets.remember(tmp_path / "ws", _tmux_session("%3"))
    # 実行
    targets.enter(tmp_path / "ws", 1)
    _write_prompt(tmp_path / changed, "書き換え")
    targets.enter(tmp_path / "ws", 1)
    # 検証
    assert passed == [first, second]


def test_enter_when_pane_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    """同じペインには同じ入力の鍵、別のペインには別の入力の鍵を引き渡す（正常系）。"""
    # 準備
    passed: list[threading.Lock | None] = []

    def _enter_to_claude(
        _target: object, _plan: object, *, pane_lock: threading.Lock | None, **_kwargs: object
    ) -> InputOutcome:
        """引き渡された鍵を記録して unconfirmed を返却する。"""
        passed.append(pane_lock)
        return "unconfirmed"

    monkeypatch.setattr(claude_input, "enter_to_claude", _enter_to_claude)
    targets = claude_input.InputTargets()
    roots = [Path("/work/a"), Path("/work/b"), Path("/work/c")]
    targets.remember(roots[0], _tmux_session("%3"))
    targets.remember(roots[1], _tmux_session("%3"))
    targets.remember(roots[2], _tmux_session("%5"))
    # 実行
    for root in roots:
        targets.enter(root, 1)
    # 検証
    lock_a, lock_b, lock_c = passed
    assert lock_a is not None
    assert lock_a is lock_b
    assert lock_c is not None
    assert lock_c is not lock_a


def test_parse_session() -> None:
    """全ての値を読み込む（正常系）。"""
    # 準備
    raw = {
        "cwd": "/w",
        "claude_config_dir": "/c",
        "tmux": "/s,1,0",
        "tmux_pane": "%3",
        "claude_pid": 42,
        "claude_started_at": "Mon Nov  2 10:00:00 2026",
    }
    # 実行
    session = claude_input.parse_session(raw)
    # 検証
    assert session is not None
    assert session.cwd == Path("/w")
    assert session.claude_config_dir == Path("/c")
    assert session.tmux == "/s,1,0"
    assert session.tmux_pane == "%3"
    assert session.claude_pid == 42
    assert session.claude_started_at == "Mon Nov 2 10:00:00 2026"


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param({"cwd": "/w"}, id="cwd_only"),
        pytest.param({"cwd": "/w", "tmux": "", "claude_pid": "42"}, id="empty_and_string_pid"),
        pytest.param({"cwd": "/w", "claude_pid": True}, id="bool_pid"),
    ],
)
def test_parse_session_when_partial(raw: dict[str, object]) -> None:
    """足りない値・構造の違う値は None にする（正常系）。"""
    # 実行
    session = claude_input.parse_session(raw)
    # 検証
    assert session is not None
    assert session.cwd == Path("/w")
    assert session.claude_config_dir == claude_input.DEFAULT_CONFIG_DIR
    assert session.tmux is None
    assert session.tmux_pane is None
    assert session.claude_pid is None
    assert session.claude_started_at is None


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(None, id="none"),
        pytest.param({}, id="empty"),
        pytest.param({"cwd": "w"}, id="relative_cwd"),
        pytest.param({"cwd": 1}, id="cwd_not_string"),
    ],
)
def test_parse_session_when_invalid(raw: dict[str, object] | None) -> None:
    """作業フォルダが読み込めなければ None（正常系）。"""
    # 実行
    session = claude_input.parse_session(raw)
    # 検証
    assert session is None


def test_input_target() -> None:
    """ソケットは TMUX の最初の , より前（正常系）。"""
    # 準備
    session = _session(
        tmux="/tmp/tmux-1000/default,1234,0",
        tmux_pane="%3",
        claude_pid=CLAUDE_PID,
        claude_started_at=STARTED_AT,
    )
    # 実行
    target = claude_input.input_target(session)
    # 検証
    assert target is not None
    assert target.socket == "/tmp/tmux-1000/default"
    assert target.pane == "%3"


@pytest.mark.parametrize(
    "values",
    [
        pytest.param(
            {"tmux_pane": "%3", "claude_pid": CLAUDE_PID, "claude_started_at": STARTED_AT},
            id="no_tmux",
        ),
        pytest.param(
            {"tmux": TMUX, "claude_pid": CLAUDE_PID, "claude_started_at": STARTED_AT},
            id="no_pane",
        ),
        pytest.param(
            {"tmux": TMUX, "tmux_pane": "%3", "claude_started_at": STARTED_AT}, id="no_pid"
        ),
        pytest.param(
            {"tmux": TMUX, "tmux_pane": "%3", "claude_pid": CLAUDE_PID}, id="no_started_at"
        ),
    ],
)
def test_input_target_when_missing(values: dict[str, object]) -> None:
    """値が欠けていれば None（正常系）。"""
    # 実行
    target = claude_input.input_target(_session(**values))
    # 検証
    assert target is None


@pytest.mark.parametrize(
    ("responses", "calls_ppid"),
    [
        pytest.param(ALIVE_RESPONSES, True, id="descendant"),
        pytest.param(DIRECT_RESPONSES, False, id="pane_process"),
    ],
)
def test_is_session_alive(
    tmp_path: Path, responses: dict[tuple[str, ...], tuple[int, str]], *, calls_ppid: bool
) -> None:
    """起動時刻が一致し、ペインのプロセスの子孫なら生きている（正常系）。"""
    # 準備
    run = _Runner(responses=responses)
    # 実行
    result = claude_input.is_session_alive(
        _target(tmp_path),
        deadline=DEADLINE,
        run=run.text,
        clock=lambda: CLOCK_BEFORE,
        proc_dir=NO_PROC_DIR,
    )
    # 検証
    assert result is None
    assert run.called_with("ppid=") is calls_ppid


@pytest.mark.parametrize(
    ("responses", "clock_now", "expected", "runs"),
    [
        pytest.param(
            {**ALIVE_RESPONSES, LSTART_KEY: (1, "")},
            CLOCK_BEFORE,
            "Claude Code のプロセス 40 が無い",
            True,
            id="process_missing",
        ),
        pytest.param(
            {**ALIVE_RESPONSES, LSTART_KEY: (0, "Mon Nov  2 11:00:00 2026\n")},
            CLOCK_BEFORE,
            "PID 40 が別のプロセスに使い回された",
            True,
            id="pid_reused",
        ),
        pytest.param(
            {**ALIVE_RESPONSES, DISPLAY_KEY: (1, "")},
            CLOCK_BEFORE,
            "ペイン %3 が無い",
            True,
            id="pane_missing",
        ),
        pytest.param(
            {**ALIVE_RESPONSES, PPID_20_KEY: (0, "    1\n")},
            CLOCK_BEFORE,
            "Claude Code がペイン %3 の中に無い",
            True,
            id="reached_init",
        ),
        pytest.param(
            {**ALIVE_RESPONSES, PPID_40_KEY: (0, "   40\n")},
            CLOCK_BEFORE,
            "Claude Code がペイン %3 の中に無い",
            True,
            id="depth_limit",
        ),
        pytest.param(ALIVE_RESPONSES, CLOCK_AFTER, "時間切れ", False, id="deadline_passed"),
    ],
)
def test_is_session_alive_when_ended(
    tmp_path: Path,
    responses: dict[tuple[str, ...], tuple[int, str]],
    clock_now: float,
    expected: str,
    *,
    runs: bool,
) -> None:
    """プロセス・起動時刻・ペイン・親子のどれかが違えば理由を返却する（異常系）。"""
    # 準備
    run = _Runner(responses=responses)
    # 実行
    result = claude_input.is_session_alive(
        _target(tmp_path),
        deadline=DEADLINE,
        run=run.text,
        clock=lambda: clock_now,
        proc_dir=NO_PROC_DIR,
    )
    # 検証
    assert result == expected
    assert (run.commands != []) is runs


@pytest.mark.parametrize(
    ("cwd", "expected"),
    [
        pytest.param(
            Path("/home/u/repo/my_ws.v2"),
            [Path("/c/projects/-home-u-repo-my-ws-v2")],
            id="symbols",
        ),
        pytest.param(Path("/home/u/話し合い"), [Path("/c/projects/-home-u-----")], id="japanese"),
        pytest.param(
            Path("/home/u/a😀b"),
            [Path("/c/projects/-home-u-a--b")],
            id="surrogate_pair",
        ),
    ],
)
def test_transcript_dirs(cwd: Path, expected: list[Path]) -> None:
    """英数字以外を - にした名前のフォルダ（正常系）。"""
    # 準備
    target = _target_at(Path("/c"), cwd)
    # 実行
    result = claude_input.transcript_dirs(target)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("created", "expected_names"),
    [
        pytest.param(
            [f"{LONG_PREFIX}-abc", f"{LONG_PREFIX}-def", LONG_PREFIX[:-1] + "x-ghi"],
            {f"{LONG_PREFIX}-abc", f"{LONG_PREFIX}-def"},
            id="prefixed_folders",
        ),
        pytest.param(None, set[str](), id="no_projects"),
    ],
)
def test_transcript_dirs_when_long(
    tmp_path: Path, created: list[str] | None, expected_names: set[str]
) -> None:
    """名前が上限を超えると先頭で始まるフォルダを全て引く（正常系）。"""
    # 準備
    _make_folders(tmp_path / "cfg" / "projects", created)
    target = _target_at(tmp_path / "cfg", LONG_CWD)
    # 実行
    result = claude_input.transcript_dirs(target)
    # 検証
    assert _names(result) == expected_names


@pytest.mark.parametrize(
    "cwd", [pytest.param(Path("/work/家計簿"), id="short"), pytest.param(LONG_CWD, id="long")]
)
def test_main_transcript(tmp_path: Path, cwd: Path) -> None:
    """作業フォルダに該当するフォルダから、会話の記録を返却する（正常系）。"""
    # 準備
    names = {Path("/work/家計簿"): "-work----", LONG_CWD: f"{LONG_PREFIX}-abc"}
    path = tmp_path / "projects" / names[cwd] / "c1.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("", encoding="utf-8")
    # 実行
    result = claude_input.main_transcript(tmp_path, cwd, "c1")
    # 検証
    assert result == path


def test_main_transcript_when_missing(tmp_path: Path) -> None:
    """サブエージェントの記録のみの場合と、フォルダが無い場合は None（正常系）。"""
    # 準備
    subagents = tmp_path / "projects" / "-work" / "c1" / "subagents"
    subagents.mkdir(parents=True)
    (subagents / "c1.jsonl").write_text("", encoding="utf-8")
    # 実行・検証
    assert claude_input.main_transcript(tmp_path, Path("/work"), "c1") is None
    assert claude_input.main_transcript(tmp_path / "none", Path("/work"), "c1") is None


def test_input_text() -> None:
    """件数を入れた 1 行（正常系）。"""
    # 準備・実行
    result = claude_input.input_text(3)
    # 検証
    assert result == TEXT


@pytest.mark.parametrize(
    ("count", "choices", "expected"),
    [
        pytest.param(
            2,
            3,
            "[mindstella] ユーザーからのコメントが 2 件と案の選択が 3 件届きました。再読み込みしてください。",
            id="mixed",
        ),
        pytest.param(
            0,
            3,
            "[mindstella] ユーザーからの案の選択が 3 件届きました。再読み込みしてください。",
            id="choices_only",
        ),
    ],
)
def test_input_text_when_choices(count: int, choices: int, expected: str) -> None:
    """案の選択を含むときは案の選択の件数を入れた文面にする（正常系）。"""
    # 準備・実行
    result = claude_input.input_text(count, choices=choices)
    # 検証
    assert result == expected


def test_input_text_when_turn_prompt() -> None:
    """ターンプロンプトがあれば、件数の 1 行に見出しと本文を続ける（正常系）。"""
    # 準備・実行
    result = claude_input.input_text(2, turn_prompt="返信で聞かない\n\n{count} はそのまま")
    # 検証
    assert result == (
        "[mindstella] ユーザーからのコメントが 2 件届きました。再読み込みしてください。\n"
        "\n"
        "## ターンプロンプト\n"
        "\n"
        "返信で聞かない\n"
        "\n"
        "{count} はそのまま"
    )


def test_snapshot_sizes(tmp_path: Path) -> None:
    """jsonl だけの大きさを記録する（正常系）。"""
    # 準備
    first = tmp_path / "first"
    second = tmp_path / "second"
    _write_jsonl(first / "a.jsonl", "0123456789")
    _write_jsonl(first / "c.txt", "not jsonl")
    _write_jsonl(second / "b.jsonl", "")
    # 実行
    result = claude_input.snapshot_sizes([first, second])
    # 検証
    assert result == {first / "a.jsonl": 10, second / "b.jsonl": 0}


@pytest.mark.parametrize(
    "folders",
    [
        pytest.param([Path("/no/such/folder")], id="missing_folder"),
        pytest.param([], id="no_folders"),
    ],
)
def test_snapshot_sizes_when_missing(folders: list[Path]) -> None:
    """無いフォルダは飛ばす（正常系）。"""
    # 準備・実行
    result = claude_input.snapshot_sizes(folders)
    # 検証
    assert result == {}


@pytest.mark.parametrize(
    ("existing", "appended", "new_file"),
    [
        pytest.param("", USER_LINE, "", id="user_line_text"),
        pytest.param("", USER_LINE_BLOCKS, "", id="user_line_blocks"),
        pytest.param("", ENQUEUE_LINE, "", id="enqueue"),
        pytest.param("", "", USER_LINE, id="new_file"),
    ],
)
def test_find_delivery(tmp_path: Path, existing: str, appended: str, new_file: str) -> None:
    """会話か待ち行列に入った行を届いたと数える（正常系）。"""
    # 準備
    folder = tmp_path / "folder"
    sizes = _prepare_transcripts(folder, existing, appended, folder_exists=True)
    _write_jsonl(folder / "b.jsonl", new_file)
    # 実行
    result = claude_input.find_delivery([folder], sizes, cwd=WORK_DIR, text=TEXT)
    # 検証
    assert result is True


@pytest.mark.parametrize(
    ("existing", "appended", "folder_exists"),
    [
        pytest.param(USER_LINE, "", True, id="only_before_snapshot"),
        pytest.param("", USER_LINE_OTHER_CWD, True, id="other_cwd"),
        pytest.param("", USER_LINE_OTHER_TEXT, True, id="other_text"),
        pytest.param("", DEQUEUE_LINE, True, id="dequeue"),
        pytest.param("", PARTIAL_USER_LINE, True, id="partial_line"),
        pytest.param("", "読めない行\n", True, id="unreadable_line"),
        pytest.param("", "", False, id="no_folder"),
    ],
)
def test_find_delivery_when_not_found(
    tmp_path: Path, existing: str, appended: str, *, folder_exists: bool
) -> None:
    """該当しない行だけなら届いていない（正常系）。"""
    # 準備
    folder = tmp_path / "folder"
    sizes = _prepare_transcripts(folder, existing, appended, folder_exists=folder_exists)
    # 実行
    result = claude_input.find_delivery([folder], sizes, cwd=WORK_DIR, text=TEXT)
    # 検証
    assert result is False


def test_new_buffer_name() -> None:
    """呼ぶたびに違う名前を返却する（正常系）。"""
    # 実行
    names = [claude_input.new_buffer_name(), claude_input.new_buffer_name()]
    # 検証
    assert [name.startswith("mindstella-") for name in names] == [True, True]
    assert names[0] != names[1]


def test_paste_to_pane(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """3 つのコマンドを順に呼ぶ（正常系）。"""
    # 準備
    run = _Runner()
    monkeypatch.setattr(uuid, "uuid4", lambda: "u1")
    # 実行
    result = claude_input.paste_to_pane(
        _target(tmp_path), "x", deadline=DEADLINE, run=run.binary, clock=lambda: CLOCK_BEFORE
    )
    # 検証
    assert result is None
    assert run.commands == [
        ["tmux", "-S", "/s", "load-buffer", "-b", "mindstella-u1", "-"],
        ["tmux", "-S", "/s", "paste-buffer", "-p", "-d", "-b", "mindstella-u1", "-t", "%3"],
        ["tmux", "-S", "/s", "send-keys", "-t", "%3", "Enter"],
    ]
    assert run.kwargs[0]["input"] == b"x"


@pytest.mark.parametrize(
    ("outcomes", "clock_now", "expected_called", "expected_reason"),
    [
        pytest.param(
            {"paste-buffer": 1},
            CLOCK_BEFORE,
            ["load-buffer", "paste-buffer", "delete-buffer"],
            "paste-buffer",
            id="exit_code",
        ),
        pytest.param(
            {"load-buffer": subprocess.TimeoutExpired(cmd="tmux", timeout=0.1)},
            CLOCK_BEFORE,
            ["load-buffer", "delete-buffer"],
            "時間切れ: 10 秒（設定のキー: claude_input.paste.timeout_sec）",
            id="timeout",
        ),
        pytest.param(
            {"load-buffer": OSError("tmux が無い")},
            CLOCK_BEFORE,
            ["load-buffer", "delete-buffer"],
            "load-buffer",
            id="os_error",
        ),
        pytest.param({}, CLOCK_AFTER, [], "時間切れ", id="deadline_passed"),
    ],
)
def test_paste_to_pane_when_failed(
    tmp_path: Path,
    outcomes: dict[str, int | Exception],
    clock_now: float,
    expected_called: list[str],
    expected_reason: str,
) -> None:
    """失敗したら残りを呼ばずに理由を返却する（異常系）。"""
    # 準備
    run = _Runner(outcomes=outcomes)
    # 実行
    result = claude_input.paste_to_pane(
        _target(tmp_path), "x", deadline=DEADLINE, run=run.binary, clock=lambda: clock_now
    )
    # 検証
    assert result is not None
    assert expected_reason in result
    assert run.tmux_subcommands() == expected_called
    # 読み込みから削除までの、バッファの名前（`-b` の次の引数）が同じ
    assert len({command[command.index("-b") + 1] for command in run.commands}) == min(len(expected_called), 1)


@pytest.mark.parametrize(
    ("outcomes", "expected_called"),
    [
        pytest.param({}, ["load-buffer", "paste-buffer", "send-keys"], id="deadline_passed"),
        pytest.param(
            {"paste-buffer": subprocess.TimeoutExpired(cmd="tmux", timeout=0.1)},
            ["load-buffer", "paste-buffer", "send-keys", "delete-buffer"],
            id="paste_timeout",
        ),
    ],
)
def test_paste_to_pane_when_deadline_passed_after_paste(
    tmp_path: Path, outcomes: dict[str, int | Exception], expected_called: list[str]
) -> None:
    """貼った後に上限を過ぎても Enter を送信する（正常系）。"""
    # 準備
    fake = _FakeTime()

    def _on_call(command: list[str]) -> None:
        """`paste-buffer` を受けたら打ち切りの時刻を過ぎ、`send-keys` を受けたら 0.5 秒進める。"""
        if command[3] == "paste-buffer":
            fake.now = CLOCK_AFTER
        if command[3] == "send-keys":
            fake.now += 0.5

    run = _Runner(outcomes=outcomes, on_call=_on_call)
    # 実行
    result = claude_input.paste_to_pane(
        _target(tmp_path), "x", deadline=DEADLINE, run=run.binary, clock=fake.clock
    )
    # 検証
    assert result is None
    assert run.tmux_subcommands() == expected_called
    assert run.kwargs_of("send-keys")["timeout"] == wait_limits.sec("claude_input.enter")
    assert [kwargs["timeout"] for kwargs in run.kwargs[3:]] == [
        pytest.approx(wait_limits.sec("claude_input.enter") - 0.5) for _ in expected_called[3:]
    ]


@pytest.mark.parametrize(
    ("deleted", "enter_seconds", "expected_deletes"),
    [
        pytest.param(1, 0.0, 1, id="exit_code"),
        pytest.param(subprocess.TimeoutExpired(cmd="tmux", timeout=0.1), 0.0, 1, id="timeout"),
        pytest.param(OSError("tmux が無い"), 0.0, 1, id="os_error"),
        pytest.param(0, 100.0, 0, id="no_time_left"),
    ],
)
def test_paste_to_pane_when_delete_failed(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    deleted: int | Exception,
    enter_seconds: float,
    expected_deletes: int,
) -> None:
    """バッファの削除の失敗は結果を変えない（異常系）。"""
    # 準備
    fake = _FakeTime()

    def _on_call(command: list[str]) -> None:
        """`send-keys` を受けたら、送信に掛かった秒だけ進める。"""
        if command[3] == "send-keys":
            fake.now += enter_seconds

    run = _Runner(
        outcomes={"paste-buffer": subprocess.TimeoutExpired(cmd="tmux", timeout=0.1), "delete-buffer": deleted},
        on_call=_on_call,
    )
    # 実行
    with caplog.at_level(logging.WARNING):
        result = claude_input.paste_to_pane(
            _target(tmp_path), "x", deadline=DEADLINE, run=run.binary, clock=fake.clock
        )
    # 検証
    assert result is None
    assert run.tmux_subcommands().count("delete-buffer") == expected_deletes
    assert len([record for record in caplog.records if "バッファを削除" in record.getMessage()]) == 1


def test_paste_to_pane_when_concurrent(tmp_path: Path) -> None:
    """同時の貼り付けでも、それぞれの文字列を貼る（正常系）。"""
    # 準備
    loaded = threading.Barrier(2, timeout=10)
    buffers: dict[str, bytes] = {}
    pasted: dict[str, bytes] = {}
    results: list[str | None] = []

    def _run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        """名前ごとの中身を保持し、2 つの `load-buffer` が終わるまで `paste-buffer` を待たせる。"""
        if command[3] == "load-buffer":
            buffers[command[5]] = cast("bytes", kwargs["input"])
        if command[3] == "paste-buffer":
            loaded.wait()
            pasted[command[-1]] = buffers[command[command.index("-b") + 1]]
        return subprocess.CompletedProcess(command, 0, b"", b"")

    def _paste(pane: str, text: str) -> None:
        """1 つのペインへ貼る。"""
        target = replace(_target(tmp_path), pane=pane)
        results.append(
            claude_input.paste_to_pane(target, text, deadline=DEADLINE, run=_run, clock=lambda: CLOCK_BEFORE)
        )

    pastes = [threading.Thread(target=_paste, args=args) for args in (("%3", "a"), ("%5", "b"))]
    # 実行
    for thread in pastes:
        thread.start()
    for thread in pastes:
        thread.join(timeout=10)
    # 検証
    assert results == [None, None]
    assert pasted == {"%3": b"a", "%5": b"b"}


@pytest.mark.parametrize(
    ("outcomes", "expected"),
    [
        pytest.param({}, None, id="success"),
        pytest.param({"send-keys": 1}, "tmux send-keys: 終了コード 1", id="exit_code"),
        pytest.param(
            {"send-keys": subprocess.TimeoutExpired(cmd="tmux", timeout=0.1)}, "時間切れ", id="timeout"
        ),
    ],
)
def test_press_enter(
    tmp_path: Path, outcomes: dict[str, int | Exception], expected: str | None
) -> None:
    """Enter だけを送信する（正常系）。"""
    # 準備
    run = _Runner(outcomes=outcomes)
    # 実行
    result = claude_input.press_enter(_target(tmp_path), run=run.binary)
    # 検証
    assert result == expected
    assert run.commands == [["tmux", "-S", "/s", "send-keys", "-t", "%3", "Enter"]]


@pytest.mark.parametrize(
    ("screen", "outcomes", "expected"),
    [
        pytest.param(_screen(), {}, (True, 2, False), id="success"),
        pytest.param(_screen(), {"display-message": 1}, None, id="exit_code"),
        pytest.param(
            _screen(),
            {"display-message": subprocess.TimeoutExpired(cmd="tmux", timeout=0.1)},
            None,
            id="timeout",
        ),
        pytest.param("壊れた行\n", {}, None, id="broken"),
    ],
)
def test_read_screen(
    screen: str, outcomes: dict[str, int | Exception], expected: tuple[bool, int, bool] | None
) -> None:
    """1 回の呼び出しで参照する（正常系）。"""
    # 準備
    run = _Runner(outcomes=outcomes, screens=[screen])
    # 実行
    result = claude_input.read_screen(
        SOCKET, PANE, deadline=DEADLINE, run=run.text, clock=lambda: CLOCK_BEFORE
    )
    # 検証
    assert _screen_state(result) == expected
    assert len(run.commands) == 1


@pytest.mark.parametrize(
    ("screen", "expected"),
    [
        pytest.param(_screen(), "empty", id="empty"),
        pytest.param(_screen("\x1b[2mTry something\x1b[0m"), "empty", id="faint_hint"),
        pytest.param(_screen(INPUT_TEXT_2), "notice", id="comments"),
        pytest.param(
            _screen("[mindstella] ユーザーからの案の選択が 1 件届きました。再読み込みしてください。"),
            "notice",
            id="choices",
        ),
        pytest.param(
            _screen(
                "[mindstella] ユーザーからのコメントが 2 件と案の選択が 1 件届きました。再読み込みしてください。"
            ),
            "notice",
            id="mixed",
        ),
        pytest.param(
            _screen("[mindstella] ユーザーからのコメントが 2 件\n  届きました。再読み込みしてください。"),
            "notice",
            id="wrapped",
        ),
        pytest.param(_screen(f"{INPUT_TEXT_2} 追記"), "draft", id="notice_with_text"),
        pytest.param(_screen(FIRST_MESSAGE), "first_message", id="first_message"),
        pytest.param(_screen(f"{FIRST_MESSAGE} 確認中"), "draft", id="first_message_with_text"),
        pytest.param(_screen("あとで書く"), "draft", id="draft"),
        pytest.param(_screen(visible=False), "dialog", id="dialog"),
    ],
)
def test_classify_input(screen: str, expected: BoxState) -> None:
    """画面と記録から分類する（正常系）。"""
    # 実行
    result = claude_input.classify_input(parse_screen(screen), None)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        pytest.param(None, "draft", id="no_record"),
        pytest.param(_record(newlines=4), "notice", id="not_delivered"),
        pytest.param(
            _record(newlines=4, delivered=True, prompt_id="p1", interrupted="p1"), "notice", id="interrupted"
        ),
        pytest.param(_record(newlines=4, delivered=True), "draft", id="delivered"),
        pytest.param(_record(newlines=5), "draft", id="other_lines"),
    ],
)
def test_classify_input_when_collapsed(record: InputRecord | None, expected: BoxState) -> None:
    """省略された通知を記録で見分ける（正常系）。"""
    # 準備
    screen = parse_screen(_screen("[Pasted text #1 +4 lines]"))
    # 実行
    result = claude_input.classify_input(screen, record)
    # 検証
    assert result == expected


def _user_row(prompt_id: str, content: object) -> dict[str, object]:
    """応答の ID を持つ、会話の記録の user の行を作る。"""
    return {"type": "user", "promptId": prompt_id, "message": {"role": "user", "content": content}}


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        pytest.param([_user_row("p1", INPUT_TEXT_2)], "p1", id="waiting"),
        pytest.param(
            [
                _user_row("p0", "前の依頼"),
                {"type": "queue-operation", "operation": "enqueue", "content": INPUT_TEXT_2},
                {"type": "queue-operation", "operation": "dequeue"},
                _user_row("p1", INPUT_TEXT_2),
            ],
            "p1",
            id="dequeued",
        ),
        pytest.param(
            [
                {"type": "queue-operation", "operation": "enqueue", "content": INPUT_TEXT_2},
                _user_row("p0", [{"type": "tool_result", "content": "結果"}]),
                {"type": "queue-operation", "operation": "remove"},
                {"type": "attachment", "attachment": {"type": "queued_command", "prompt": INPUT_TEXT_2}},
            ],
            "p0",
            id="taken_while_responding",
        ),
        pytest.param(
            [
                _user_row("p0", [{"type": "tool_result", "content": "結果"}]),
                {"type": "queue-operation", "operation": "enqueue", "content": INPUT_TEXT_2},
            ],
            None,
            id="queued",
        ),
        pytest.param(
            [_user_row("p1", f'<pasted_content id="a1">\n{INPUT_TEXT_2}\n\n本文\n</pasted_content>')],
            "p1",
            id="pasted_content",
        ),
    ],
)
def test_find_notice_prompt_id(rows: list[dict[str, object]], expected: str | None) -> None:
    """応答の始まり方ごとに求める（正常系）。"""
    # 実行
    result = claude_input.find_notice_prompt_id(rows)
    # 検証
    assert result == expected


def _enter(
    target: claude_input.InputTarget | None,
    run: _Runner,
    fake: _FakeTime,
    *,
    text: str = INPUT_TEXT_2,
    pane_lock: threading.Lock | None = None,
    sleep: Callable[[float], None] | None = None,
    on_judged: Callable[[BoxState, PaneScreen], None] | None = None,
    on_entering: Callable[[dict[Path, int]], None] | None = None,
    on_enter_failed: Callable[[], None] | None = None,
    plan: Callable[[], InputPlan | None] | None = None,
    is_first_message_delivered: Callable[[], bool] | None = None,
) -> InputOutcome:
    """偽のコマンドと時計で enter_to_claude を呼ぶ。省いた鍵は新規に作る。"""
    return claude_input.enter_to_claude(
        target,
        plan or _plan(text),
        pane_lock=pane_lock or threading.Lock(),
        is_first_message_delivered=is_first_message_delivered,
        on_judged=on_judged,
        on_entering=on_entering,
        on_enter_failed=on_enter_failed,
        run=run,
        clock=fake.clock,
        sleep=sleep or fake.sleep,
        proc_dir=NO_PROC_DIR,
    )


def _deliver_on_enter(tmp_path: Path, content: str) -> Callable[[list[str]], None]:
    """`send-keys` を受けたら、content を本文に持つ user の行を会話の記録へ追記する関数を返却する。"""
    line = json.dumps(
        {"type": "user", "cwd": "/work/ws", "message": {"role": "user", "content": content}},
        ensure_ascii=False,
    )

    def _on_call(command: list[str]) -> None:
        """`send-keys` のときだけ追記する。"""
        if command[0] == "tmux" and command[3] == "send-keys":
            _append_jsonl(_work_folder(tmp_path) / "session.jsonl", f"{line}\n")

    return _on_call


def test_enter_to_claude(tmp_path: Path) -> None:
    """貼った後に会話の記録に入れば真（正常系）。"""
    # 準備
    run = _Runner(on_call=_deliver_on_enter(tmp_path, INPUT_TEXT_2))
    # 実行
    result = _enter(_target(tmp_path), run, _FakeTime())
    # 検証
    assert result == "delivered"
    assert run.kwargs_of("load-buffer")["input"] == INPUT_BYTES_2


def test_enter_to_claude_when_turn_prompt(tmp_path: Path) -> None:
    """ターンプロンプトを含む入力を 1 回で貼り、件数の行で届いたかを判定する（正常系）。"""
    # 準備
    text = f"{INPUT_TEXT_2}\n\n## ターンプロンプト\n\n一行目\n二行目"
    run = _Runner(on_call=_deliver_on_enter(tmp_path, INPUT_TEXT_2))
    # 実行
    result = _enter(_target(tmp_path), run, _FakeTime(), text=text)
    # 検証
    assert result == "delivered"
    assert run.tmux_subcommands().count("load-buffer") == 1
    assert run.kwargs_of("load-buffer")["input"] == text.encode()


def test_enter_to_claude_when_outside_tmux() -> None:
    """送信先が無ければ ps・tmux を呼ばずに偽（正常系）。"""
    # 準備
    run = _Runner()
    # 実行
    result = _enter(None, run, _FakeTime())
    # 検証
    assert result == "ended"
    assert run.commands == []


def test_enter_to_claude_when_session_ended(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """宛先のセッションが終わっていれば貼らずに偽（異常系）。"""
    # 準備
    run = _Runner(responses={**ALIVE_RESPONSES, LSTART_KEY: (1, "")})
    caplog.set_level(logging.WARNING)
    # 実行
    result = _enter(_target(tmp_path), run, _FakeTime())
    # 検証
    assert result == "ended"
    assert "WARNING" in caplog.text
    assert "Claude Code のプロセス" in caplog.text
    assert "load-buffer" not in run.tmux_subcommands()


def test_enter_to_claude_when_paste_failed(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """貼れなければ偽と理由の記録（異常系）。"""
    # 準備
    run = _Runner(outcomes={"paste-buffer": 1})
    fake = _FakeTime()
    caplog.set_level(logging.WARNING)
    # 実行
    result = _enter(_target(tmp_path), run, fake)
    # 検証
    assert result == "failed"
    assert "WARNING" in caplog.text
    assert "paste-buffer" in caplog.text
    assert fake.sleeps == []


def test_enter_to_claude_when_not_delivered(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """上限までに入らなければ偽（正常系）。"""
    # 準備
    run = _Runner()
    fake = _FakeTime()
    caplog.set_level(logging.WARNING)
    # 実行
    result = _enter(_target(tmp_path), run, fake)
    # 検証
    assert result == "unconfirmed"
    assert sum(fake.sleeps) <= wait_limits.sec("claude_input.confirm")
    assert "WARNING" in caplog.text


def test_enter_to_claude_when_paste_slow(tmp_path: Path) -> None:
    """確認の上限は貼り終えてから数える（正常系）。"""
    # 準備
    fake = _FakeTime()

    def _on_call(command: list[str]) -> None:
        """tmux の 3 つのコマンドを受けるたびに時刻を 0.1 秒進める。"""
        if command[0] == "tmux" and command[3] in ("load-buffer", "paste-buffer", "send-keys"):
            fake.now += 0.1

    run = _Runner(on_call=_on_call)
    # 実行
    result = _enter(_target(tmp_path), run, fake)
    # 検証
    assert result == "unconfirmed"
    assert math.isclose(math.fsum(fake.sleeps), wait_limits.sec("claude_input.confirm"))


def test_enter_to_claude_when_concurrent(tmp_path: Path) -> None:
    """同時の入力を重ねない（正常系）。"""
    # 準備（ペインで直に Claude Code を動かした宛先にして、1 回の入力の呼び出しを 6 つにする）
    target = _target(tmp_path)
    pane_lock = threading.Lock()
    fake = _FakeTime()
    owners: list[int] = []
    first_call_started = threading.Event()
    second_about_to_call = threading.Event()

    def _on_call(command: list[str]) -> None:
        """呼んだスレッドを記録し、最初の呼び出しでは他方のスレッドが鍵を待ち始めるまで待つ。"""
        owners.append(threading.get_ident())
        if len(owners) == 1:
            first_call_started.set()
            second_about_to_call.wait(timeout=10)
            # 他方のスレッドが鍵を待ち始める猶予
            time.sleep(0.1)

    run = _Runner(responses=DIRECT_RESPONSES, on_call=_on_call)

    def _second() -> None:
        """先の入力が始まった後に入力する。"""
        first_call_started.wait(timeout=10)
        second_about_to_call.set()
        _enter(target, run, fake, pane_lock=pane_lock)

    threads = [
        threading.Thread(target=lambda: _enter(target, run, fake, pane_lock=pane_lock)),
        threading.Thread(target=_second),
    ]
    # 実行
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    # 検証（ps・display-message・画面の参照・3 つの tmux のコマンドの 6 つずつが、スレッドごとにまとまる）
    assert len(owners) == 12
    assert len(set(owners[:6])) == 1
    assert len(set(owners[6:])) == 1
    assert owners[0] != owners[6]


def test_enter_to_claude_when_in_mode(tmp_path: Path) -> None:
    """モードを解除してから貼る（正常系）。"""
    # 準備
    run = _Runner(
        screens=[_screen(in_mode=1), _screen()], on_call=_deliver_on_enter(tmp_path, INPUT_TEXT_2)
    )
    # 実行
    result = _enter(_target(tmp_path), run, _FakeTime())
    # 検証
    assert result == "delivered"
    called = run.tmux_subcommands()
    assert called.count("copy-mode") == 1
    assert called.index("copy-mode") < called.index("load-buffer")
    assert ["tmux", "-S", "/s", "copy-mode", "-q", "-t", "%3"] in run.commands


def test_enter_to_claude_when_notice_remains(tmp_path: Path) -> None:
    """残った通知は Enter だけで確定する（正常系）。"""
    # 準備
    remaining = "[mindstella] ユーザーからのコメントが 1 件届きました。再読み込みしてください。"
    run = _Runner(screens=[_screen(remaining)], on_call=_deliver_on_enter(tmp_path, remaining))
    # 実行
    result = _enter(_target(tmp_path), run, _FakeTime())
    # 検証
    assert result == "delivered"
    called = run.tmux_subcommands()
    assert "load-buffer" not in called
    assert called.count("send-keys") == 1


@pytest.mark.parametrize(
    ("delivered", "expected"),
    [
        pytest.param([False, False, True], "delivered", id="delivered"),
        pytest.param([], "unconfirmed", id="unconfirmed"),
    ],
)
def test_enter_to_claude_when_first_message_remains(
    tmp_path: Path, delivered: list[bool], expected: InputOutcome
) -> None:
    """残った起動メッセージは Enter だけで確定し、届いたかを確認する（正常系）。"""
    # 準備
    run = _Runner(screens=[_screen(FIRST_MESSAGE)])
    states: list[str] = []
    answers = iter(delivered)
    # 実行
    result = _enter(
        _target(tmp_path),
        run,
        _FakeTime(),
        on_judged=lambda box, _screen: states.append(box),
        is_first_message_delivered=lambda: next(answers, False),
    )
    # 検証
    assert result == expected
    assert states == ["first_message"]
    called = run.tmux_subcommands()
    assert "load-buffer" not in called
    assert called.count("send-keys") == 1


def test_enter_to_claude_when_first_message_not_accepted(tmp_path: Path) -> None:
    """届いたかを確認できない入力では、起動メッセージを確定しない（正常系）。"""
    # 準備
    run = _Runner(screens=[_screen(FIRST_MESSAGE)])
    # 実行
    result = _enter(_target(tmp_path), run, _FakeTime())
    # 検証
    assert result == "draft"
    assert "send-keys" not in run.tmux_subcommands()


@pytest.mark.parametrize(
    ("screen", "expected", "keys"),
    [
        pytest.param(_screen(FIRST_MESSAGE), "delivered", 1, id="remains"),
        pytest.param(_screen(), "skipped", 0, id="empty"),
        pytest.param(_screen(INPUT_TEXT_2), "skipped", 0, id="notice"),
        pytest.param(_screen("あとで書く"), "skipped", 0, id="draft"),
    ],
)
def test_enter_to_claude_when_first_message_only(
    tmp_path: Path, screen: str, expected: InputOutcome, keys: int
) -> None:
    """起動メッセージのみの確定では、残っていなければ入力しない（正常系）。"""
    # 準備
    run = _Runner(screens=[screen])
    # 実行
    result = _enter(
        _target(tmp_path),
        run,
        _FakeTime(),
        plan=lambda: InputPlan(text="", record=None, confirms_first_message_only=True),
        is_first_message_delivered=lambda: True,
    )
    # 検証
    assert result == expected
    assert "load-buffer" not in run.tmux_subcommands()
    assert run.tmux_subcommands().count("send-keys") == keys


@pytest.mark.parametrize(
    ("screen", "outcomes", "expected", "judged"),
    [
        pytest.param(_screen("あとで書く"), {}, "draft", ["draft"], id="draft"),
        pytest.param(_screen(visible=False), {}, "dialog", ["dialog"], id="dialog"),
        pytest.param(_screen(), {"display-message": 1}, "failed", [], id="unreadable"),
    ],
)
def test_enter_to_claude_when_blocked(
    tmp_path: Path,
    screen: str,
    outcomes: dict[str, int | Exception],
    expected: InputOutcome,
    judged: list[str],
) -> None:
    """入力できない画面では何も送信しない（正常系）。"""
    # 準備
    run = _Runner(screens=[screen], outcomes=outcomes)
    states: list[str] = []
    entering: list[object] = []
    # 実行
    result = _enter(
        _target(tmp_path), run, _FakeTime(), on_judged=lambda box, _screen: states.append(box), on_entering=entering.append
    )
    # 検証
    assert result == expected
    assert states == judged
    assert entering == []
    assert "load-buffer" not in run.tmux_subcommands()
    assert "send-keys" not in run.tmux_subcommands()


def test_enter_to_claude_when_plan_changed(tmp_path: Path) -> None:
    """鍵を待つ間に状況が変われば入力しない（正常系）。"""
    # 準備
    run = _Runner()
    pane_lock = threading.Lock()
    planned: list[bool] = []
    results: list[InputOutcome] = []

    def _changed_plan() -> None:
        """入力しないと決め、呼ばれた時点で鍵を持っているかを記録する。"""
        planned.append(pane_lock.locked())

    def _call() -> None:
        """鍵を待ってから入力する。"""
        results.append(
            claude_input.enter_to_claude(
                _target(tmp_path),
                _changed_plan,
                pane_lock=pane_lock,
                run=run,
            )
        )

    thread = threading.Thread(target=_call)
    # 実行
    with pane_lock:
        thread.start()
        time.sleep(0.1)
        before = list(planned)
    thread.join(timeout=10)
    # 検証
    assert before == []
    assert planned == [True]
    assert results == ["skipped"]
    assert run.commands == []


@pytest.mark.parametrize(
    ("outcomes", "expected"),
    [
        pytest.param({}, ["entering", "send-keys"], id="success"),
        pytest.param({"send-keys": 1}, ["entering", "send-keys", "failed"], id="exit_code"),
        pytest.param(
            {"send-keys": subprocess.TimeoutExpired(cmd="tmux", timeout=0.1)},
            ["entering", "send-keys"],
            id="timeout",
        ),
    ],
)
def test_enter_to_claude_when_entering(
    tmp_path: Path, outcomes: dict[str, int | Exception], expected: list[str]
) -> None:
    """Enter の送信の直前に記録し、失敗したら取り消す（正常系）。"""
    # 準備
    events: list[str] = []

    def _on_entering(_sizes: dict[Path, int]) -> None:
        """Enter を送信する直前に呼ばれた順を記録する。"""
        events.append("entering")

    def _on_call(command: list[str]) -> None:
        """`send-keys` を受けた順を記録する。"""
        if command[0] == "tmux" and command[3] == "send-keys":
            events.append("send-keys")

    run = _Runner(outcomes=outcomes, on_call=_on_call)
    # 実行
    _enter(
        _target(tmp_path),
        run,
        _FakeTime(),
        on_entering=_on_entering,
        on_enter_failed=lambda: events.append("failed"),
    )
    # 検証
    assert events == expected


# MindStella のセッションのワークスペースの ID
MINDSTELLA_WORKSPACE = "mindstella-家計簿-3f2a9c"

# MindStella のセッションの ID
SESSION_ID = "S-0123456789ab"

# 取り込んでいない送信（コメント 2 件と案の選択 1 件）
SENDS: tuple[Send, ...] = (
    CommentSend(id="TH-1-1"),
    CommentSend(id="TH-2-1"),
    ChoiceSend(decision="D-1", at="2026-12-27T04:23:00+00:00"),
)


@dataclass
class _Managed:
    """状態のフォルダに起動中の MindStella のセッションを持つワークスペースと、宛先の台帳。"""

    state_root: Path
    folder: Path
    targets: claude_input.InputTargets
    sends: tuple[Send, ...] = SENDS

    def write_session(self, **changes: object) -> None:
        """MindStella のセッションを書き込む。"""
        written = SessionState(
            session=SESSION_ID,
            status="running",
            pane=PANE,
            pid=CLAUDE_PID,
            pid_started_at=STARTED_AT,
            socket=SOCKET,
            started_at="2026-11-15T00:00:00+00:00",
            claude_session_id="c1",
        ).replace(**changes)
        state.update_session(self.state_root, MINDSTELLA_WORKSPACE, lambda _current: written)

    def session(self) -> SessionState:
        """今の MindStella のセッションを返却する。"""
        current = state.read_session(self.state_root, MINDSTELLA_WORKSPACE)
        assert current is not None
        return current

    def record(self) -> InputRecord | None:
        """今の入力の状況を返却する。"""
        return input_records.read_input_record(self.state_root, MINDSTELLA_WORKSPACE, self.session())

    def write_record(self, *records: InputRecord) -> None:
        """入力の状況を順に書き込む（無ければ書き込まない）。"""
        for record in records:
            input_records.update_input_record(
                self.state_root,
                MINDSTELLA_WORKSPACE,
                self.session(),
                lambda _record, value=record: value,
            )

    def first_message(self) -> FirstMessageStatus | None:
        """今の起動メッセージの状況を返却する。"""
        record = first_message_records.read_first_message_record(
            self.state_root, MINDSTELLA_WORKSPACE, self.session()
        )
        return None if record is None else record.status

    def write_first_message(self, *statuses: FirstMessageStatus) -> None:
        """起動メッセージの状況を順に書き込む（無ければ書き込まない）。"""
        for status in statuses:
            record = FirstMessageRecord(
                session=SESSION_ID, status=status, prompt_id=None, input_failed_notified=False
            )
            first_message_records.update_first_message_record(
                self.state_root,
                MINDSTELLA_WORKSPACE,
                self.session(),
                lambda _record, value=record: value,
            )

    def observe(self) -> str:
        """応答していない画面での、応答の段階を返却する。"""
        return self.targets.responses.observe(
            SESSION_ID, recorded=lambda: self.session().responding, showing=False
        )


@pytest.fixture
def managed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Managed:
    """取り込んでいない送信が 3 件ある、起動中の MindStella のセッション。"""
    folder = tmp_path / "ws"
    folder.mkdir()
    prepared = _Managed(
        state_root=tmp_path / "state",
        folder=folder,
        targets=claude_input.InputTargets(
            state_root=tmp_path / "state", workspace_id=lambda _root: MINDSTELLA_WORKSPACE
        ),
    )
    prepared.write_session()
    monkeypatch.setattr(input_records, "pending_sends", ignoring_args(lambda: prepared.sends))
    monkeypatch.setattr(claude_input, "is_session_alive", ignoring_args(lambda: None))
    set_waits(monkeypatch, {"claude_input.confirm": 0.0})
    return prepared


def _use_runner(monkeypatch: pytest.MonkeyPatch, run: _Runner) -> None:
    """claude_input の関数が既定で使用する `subprocess.run` を、偽に差し替える。"""
    original = claude_input.enter_to_claude
    monkeypatch.setattr(claude_input, "enter_to_claude", partial(original, run=run))


def _entering(
    outcome: InputOutcome, judged: BoxState | None = "empty", *, enters: bool = True
) -> Callable[..., InputOutcome]:
    """画面の分類・Enter の送信の直前の関数を呼び、決めた結果を返却する enter_to_claude の偽を作る。"""

    def _enter_to_claude(
        _target: object,
        plan: Callable[[], object],
        *,
        on_judged: Callable[[BoxState, PaneScreen], None] | None = None,
        on_entering: Callable[[dict[Path, int]], None] | None = None,
        **_kwargs: object,
    ) -> InputOutcome:
        """引き渡された関数を、入力の順に呼ぶ。"""
        plan()
        if on_judged is not None and judged is not None:
            on_judged(judged, parse_screen(_screen()))
        if on_entering is not None and enters:
            on_entering({})
        return outcome

    return _enter_to_claude


@pytest.mark.parametrize(
    ("is_managed", "recorded"), [pytest.param(True, True, id="managed"), pytest.param(False, False, id="remembered")]
)
def test_enter_when_mindstella_session(
    managed: _Managed, monkeypatch: pytest.MonkeyPatch, *, is_managed: bool, recorded: bool
) -> None:
    """MindStella のセッションでは入力の状況を記録する（正常系）。"""
    # 準備
    monkeypatch.setattr(claude_input, "enter_to_claude", _entering("delivered"))
    other = claude_input.InputTargets()
    other.remember(managed.folder, _tmux_session(PANE))
    targets = {True: managed.targets, False: other}[is_managed]
    # 実行
    result = targets.enter(managed.folder, 2, choices=1)
    # 検証
    assert result is True
    assert (managed.record() is not None) is recorded


@pytest.mark.parametrize(
    ("name", "error"),
    [
        pytest.param("pending_sends", SchemaMismatchError(["threads.yaml: 壊れている"]), id="sends"),
        pytest.param("read_input_record", ValueError("壊れている"), id="record"),
    ],
)
def test_enter_when_records_unreadable(
    managed: _Managed,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    name: str,
    error: Exception,
) -> None:
    """記録を参照できなくても入力を続ける（異常系）。"""
    # 準備
    def _raise(*_args: object) -> None:
        """記録を参照できない。"""
        raise error

    managed.write_record(_record(newlines=9))
    before = state.read_input_watch(managed.state_root, MINDSTELLA_WORKSPACE)
    monkeypatch.setattr(input_records, name, _raise)
    run = _Runner()
    _use_runner(monkeypatch, run)
    # 実行
    result = managed.targets.enter(managed.folder, 2, choices=1)
    # 検証
    assert result is False
    assert "send-keys" in run.tmux_subcommands()
    assert "mindstella.input_record.read_failed" in caplog.text
    assert state.read_input_watch(managed.state_root, MINDSTELLA_WORKSPACE) == before


def test_retry(managed: _Managed, monkeypatch: pytest.MonkeyPatch) -> None:
    """件数を数え直して入力する（正常系）。"""
    # 準備
    run = _Runner()
    _use_runner(monkeypatch, run)
    record = input_records.reset_for_sends(None, managed.session(), SENDS)
    managed.write_record(record)
    # 実行
    result = managed.targets.retry(managed.folder, record)
    # 検証
    assert result == "unconfirmed"
    assert run.kwargs_of("load-buffer")["input"] == (
        "[mindstella] ユーザーからのコメントが 2 件と案の選択が 1 件届きました。再読み込みしてください。"
    ).encode()


def _delivered(managed: _Managed) -> None:
    """待つ間に、別の入力が通知を届ける。"""
    record = managed.record()
    assert record is not None
    managed.write_record(replace(record, last_input=replace(record.last_input, delivered=True)))


def _taken(managed: _Managed) -> None:
    """待つ間に、送信が取り込まれる。"""
    managed.sends = ()


def _responding(managed: _Managed) -> None:
    """待つ間に、応答が始まる。"""
    managed.write_session(responding=True)


def _confirmed(managed: _Managed) -> None:
    """待つ間に、別の入力が確定される。"""
    managed.targets.responses.input_confirmed(SESSION_ID, "notice")


def _closing(managed: _Managed) -> None:
    """待つ間に、クローズ待ちになる。"""
    managed.write_session(close_pending=True)


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(_delivered, id="delivered"),
        pytest.param(_taken, id="taken"),
        pytest.param(_responding, id="responding"),
        pytest.param(_confirmed, id="confirmed"),
        pytest.param(_closing, id="closing"),
    ],
)
def test_retry_when_changed_while_waiting(
    managed: _Managed, monkeypatch: pytest.MonkeyPatch, change: Callable[[_Managed], None]
) -> None:
    """鍵を待つ間に状況が変われば入力しない（正常系）。"""
    # 準備
    run = _Runner()
    _use_runner(monkeypatch, run)
    record = input_records.reset_for_sends(None, managed.session(), SENDS)
    managed.write_record(record)
    results: list[InputOutcome] = []
    thread = threading.Thread(
        target=lambda: results.append(managed.targets.retry(managed.folder, record))
    )
    # 実行
    with managed.targets.pane_lock(SOCKET, PANE):
        thread.start()
        # 見回りのスレッドが鍵を待ち始める猶予
        time.sleep(0.1)
        change(managed)
    thread.join(timeout=10)
    # 検証
    assert results == ["skipped"]
    assert run.tmux_subcommands() == []


@pytest.mark.parametrize(
    ("screen", "expected", "keys"),
    [
        pytest.param(_screen(), "unconfirmed", 1, id="empty"),
        pytest.param(_screen(INPUT_TEXT_2), "draft", 0, id="notice"),
    ],
)
def test_enter_text(
    managed: _Managed,
    monkeypatch: pytest.MonkeyPatch,
    screen: str,
    expected: InputOutcome,
    keys: int,
) -> None:
    """空の入力欄にだけ入力する（正常系）。"""
    # 準備
    run = _Runner(screens=[screen])
    _use_runner(monkeypatch, run)
    # 実行
    result = managed.targets.enter_text(managed.folder, "同じ ID の項目")
    # 検証
    assert result == expected
    assert run.tmux_subcommands().count("send-keys") == keys
    assert managed.record() is None
    # ほかの入力として記録するため、通知が届いた扱いにならない
    assert managed.targets.responses.response_started(SESSION_ID) == {1: "other", 0: None}[keys]


@pytest.mark.parametrize(
    ("judged", "outcome", "enters", "newlines", "delivered", "started"),
    [
        pytest.param("empty", "delivered", True, 4, True, "notice", id="empty"),
        pytest.param("notice", "unconfirmed", True, 9, False, "notice", id="notice"),
        pytest.param("draft", "draft", False, 9, False, None, id="draft"),
    ],
)
def test_enter_recorded(
    managed: _Managed,
    monkeypatch: pytest.MonkeyPatch,
    judged: BoxState,
    outcome: InputOutcome,
    *,
    enters: bool,
    newlines: int,
    delivered: bool,
    started: str | None,
) -> None:
    """画面の状態ごとに記録する（正常系）。"""
    # 準備（ターンプロンプト 1 行で、改行が 4 つの文字列になる）
    _write_prompt(managed.folder / ".mindstella" / "turn-prompts.md", "一行目")
    managed.write_record(_record(newlines=9, delivered=True))
    monkeypatch.setattr(claude_input, "enter_to_claude", _entering(outcome, judged, enters=enters))
    # 実行
    managed.targets.enter(managed.folder, 2, choices=1)
    # 検証
    record = managed.record()
    assert record is not None
    assert record.last_input.newlines == newlines
    assert record.last_input.delivered is delivered
    assert record.last_input.sends == SENDS
    assert managed.targets.responses.response_started(SESSION_ID) == started


def test_enter_recorded_when_write_failed(
    managed: _Managed, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """記録の失敗で入力を止めない（異常系）。"""
    # 準備
    def _raise(*_args: object) -> None:
        """記録を書き込めない。"""
        msg = "書き込めません"
        raise OSError(msg)

    monkeypatch.setattr(claude_input, "enter_to_claude", _entering("delivered"))
    monkeypatch.setattr(input_records, "update_input_record", _raise)
    # 実行
    result = managed.targets.enter(managed.folder, 2, choices=1)
    # 検証
    assert result is True
    assert "mindstella.input_record.write_failed" in caplog.text


@pytest.mark.parametrize(
    "statuses",
    [
        pytest.param(["pending"], id="pending"),
        pytest.param(["interrupted"], id="interrupted"),
        pytest.param([], id="no_record"),
    ],
)
def test_enter_when_first_message_remains(
    managed: _Managed, monkeypatch: pytest.MonkeyPatch, statuses: list[FirstMessageStatus]
) -> None:
    """残った起動メッセージを確定し、送信は届いたものにしない（正常系）。"""
    # 準備
    managed.write_first_message(*statuses)
    managed.write_record(_record(newlines=9, delivered=True))
    during: list[FirstMessageStatus | None] = []

    def _on_call(command: list[str]) -> None:
        """`send-keys` を受けた時点の状況を記録し、届いたことにする。"""
        if command[3] == "send-keys":
            during.append(managed.first_message())
            managed.write_first_message("delivered")

    run = _Runner(screens=[_screen(FIRST_MESSAGE)], on_call=_on_call)
    _use_runner(monkeypatch, run)
    # 実行
    result = managed.targets.enter(managed.folder, 2, choices=1)
    # 検証
    assert result is True
    assert during == ["pending"]
    assert run.tmux_subcommands().count("send-keys") == 1
    assert "load-buffer" not in run.tmux_subcommands()
    record = managed.record()
    assert record is not None
    assert (record.last_input.sends, record.last_input.delivered) == (SENDS, False)
    # 通知の確定として記録しないため、応答の始まりで、送信が届いた扱いにならない
    assert managed.targets.responses.response_started(SESSION_ID) == "other"


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        # 割り込みの後に応答の途中の記録が残っている: 今回の確定が届いたかを確認する
        pytest.param("会話", (False, "pending"), id="not_showing"),
        pytest.param("✻ Mustering… (5s)", (True, "delivered"), id="showing"),
    ],
)
def test_enter_when_first_message_returned_while_responding(
    managed: _Managed,
    monkeypatch: pytest.MonkeyPatch,
    rows: str,
    expected: tuple[bool, FirstMessageStatus],
) -> None:
    """応答の途中の記録が残っていても、画面に応答中の表示が無ければ、届いていない状況にする（正常系）。"""
    # 準備
    managed.write_session(responding=True)
    managed.write_first_message("delivered")
    run = _Runner(screens=[_screen(FIRST_MESSAGE).replace("会話", rows)])
    _use_runner(monkeypatch, run)
    # 実行
    result = managed.targets.enter(managed.folder, 2, choices=1)
    # 検証
    assert (result, managed.first_message()) == expected
    assert run.tmux_subcommands().count("send-keys") == 1


@pytest.mark.parametrize(
    ("judged", "outcome", "expected"),
    [
        pytest.param("empty", "delivered", "delivered", id="empty"),
        pytest.param("dialog", "dialog", "pending", id="dialog"),
        pytest.param("draft", "draft", "delivered", id="draft"),
    ],
)
def test_enter_when_first_message_interrupted(
    managed: _Managed,
    monkeypatch: pytest.MonkeyPatch,
    judged: BoxState,
    outcome: InputOutcome,
    expected: FirstMessageStatus,
) -> None:
    """割り込みの後の送信で、止めた状況を解除する（正常系）。"""
    # 準備
    managed.write_first_message("interrupted")
    monkeypatch.setattr(claude_input, "enter_to_claude", _entering(outcome, judged, enters=False))
    # 実行
    managed.targets.enter(managed.folder, 2, choices=1)
    # 検証
    assert managed.first_message() == expected


def test_enter_when_first_message_unwritable(
    managed: _Managed, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """起動メッセージの記録の失敗で入力を止めない（異常系）。"""
    # 準備
    def _raise(*_args: object) -> None:
        """記録を書き込めない。"""
        msg = "書き込めません"
        raise OSError(msg)

    monkeypatch.setattr(claude_input, "enter_to_claude", _entering("delivered"))
    monkeypatch.setattr(first_message_records, "update_first_message_record", _raise)
    # 実行
    result = managed.targets.enter(managed.folder, 2, choices=1)
    # 検証
    assert result is True
    assert "mindstella.first_message.write_failed" in caplog.text


def test_retry_when_first_message_remains(
    managed: _Managed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """通知の入力のやり直しでは、起動メッセージを確定しない（正常系）。"""
    # 準備
    run = _Runner(screens=[_screen(FIRST_MESSAGE)])
    _use_runner(monkeypatch, run)
    record = input_records.reset_for_sends(None, managed.session(), SENDS)
    managed.write_record(record)
    # 実行
    result = managed.targets.retry(managed.folder, record)
    # 検証
    assert result == "draft"
    assert "send-keys" not in run.tmux_subcommands()


@pytest.mark.parametrize(
    ("exit_code", "expected", "started"),
    [
        pytest.param(0, "delivered", "other", id="success"),
        pytest.param(1, "failed", None, id="failed"),
    ],
)
def test_confirm_first_message(
    managed: _Managed,
    monkeypatch: pytest.MonkeyPatch,
    exit_code: int,
    expected: InputOutcome,
    started: str | None,
) -> None:
    """残った起動メッセージを確定する（正常系）。"""
    # 準備
    managed.write_first_message("pending")

    def _on_call(command: list[str]) -> None:
        """`send-keys` を受けたら、届いたことにする。"""
        if command[3] == "send-keys":
            managed.write_first_message("delivered")

    run = _Runner(
        screens=[_screen(FIRST_MESSAGE)], outcomes={"send-keys": exit_code}, on_call=_on_call
    )
    _use_runner(monkeypatch, run)
    # 実行
    result = managed.targets.confirm_first_message(managed.folder)
    # 検証
    assert result == expected
    assert "load-buffer" not in run.tmux_subcommands()
    assert run.tmux_subcommands().count("send-keys") == 1
    assert managed.record() is None
    assert managed.targets.responses.response_started(SESSION_ID) == started


def _first_message_delivered(managed: _Managed) -> None:
    """待つ間に、起動メッセージが届く。"""
    managed.write_first_message("delivered")


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        pytest.param(_first_message_delivered, "skipped", id="delivered"),
        pytest.param(_responding, "skipped", id="responding"),
        pytest.param(_confirmed, "skipped", id="confirmed"),
        pytest.param(_closing, "ended", id="closing"),
    ],
)
def test_confirm_first_message_when_changed(
    managed: _Managed,
    monkeypatch: pytest.MonkeyPatch,
    change: Callable[[_Managed], None],
    expected: InputOutcome,
) -> None:
    """状況が変わっていれば入力しない（正常系）。"""
    # 準備
    managed.write_first_message("pending")
    run = _Runner(screens=[_screen(FIRST_MESSAGE)])
    _use_runner(monkeypatch, run)
    change(managed)
    # 実行
    result = managed.targets.confirm_first_message(managed.folder)
    # 検証
    assert result == expected
    assert run.tmux_subcommands() == []


def test_confirm_first_message_when_not_managed(tmp_path: Path) -> None:
    """MindStella のセッションが無ければ入力しない（正常系）。"""
    # 準備
    targets = claude_input.InputTargets()
    # 実行
    result = targets.confirm_first_message(tmp_path)
    # 検証
    assert result == "ended"


def _unchanged(_managed: _Managed) -> None:
    """状況を変えない。"""


# 再開の文
RESUME_MESSAGE = "[mindstella] 途切れた作業を続けてください。"


@pytest.mark.parametrize(
    ("screen", "expected"),
    [
        pytest.param(_screen(RESUME_MESSAGE), True, id="remains"),
        pytest.param(_screen(f"{RESUME_MESSAGE} 確認中"), False, id="with_text"),
        pytest.param(_screen(), False, id="empty"),
        pytest.param(_screen(visible=False), False, id="dialog"),
    ],
)
def test_is_resume_message_remaining(screen: str, *, expected: bool) -> None:
    """入力欄に再開の文のみが残っている場合のみ真（正常系）。"""
    # 実行
    result = claude_input.is_resume_message_remaining(parse_screen(screen), RESUME_MESSAGE)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("screen", "confirms_only", "exit_code", "expected", "pasted", "started"),
    [
        pytest.param(_screen(), False, 0, "delivered", 1, "other", id="empty"),
        pytest.param(_screen(RESUME_MESSAGE), False, 0, "delivered", 0, "other", id="remains"),
        pytest.param(_screen(RESUME_MESSAGE), True, 0, "delivered", 0, "other", id="confirms_only"),
        pytest.param(_screen(), False, 1, "failed", 1, None, id="failed"),
    ],
)
def test_enter_resume_message(
    managed: _Managed,
    monkeypatch: pytest.MonkeyPatch,
    screen: str,
    exit_code: int,
    expected: InputOutcome,
    pasted: int,
    started: str | None,
    *,
    confirms_only: bool,
) -> None:
    """空の入力欄には貼り、残った再開の文は Enter のみで確定する（正常系）。"""
    # 準備
    entered: list[str] = []

    def _on_call(command: list[str]) -> None:
        """`send-keys` を受けたら、届いたことにする。"""
        if command[3] == "send-keys":
            entered.append("Enter")

    run = _Runner(screens=[screen], outcomes={"send-keys": exit_code}, on_call=_on_call)
    _use_runner(monkeypatch, run)
    # 実行
    result = managed.targets.enter_resume_message(
        managed.folder,
        RESUME_MESSAGE,
        can_enter=lambda: True,
        is_delivered=lambda: bool(entered),
        confirms_only=confirms_only,
    )
    # 検証
    assert result == expected
    assert run.tmux_subcommands().count("load-buffer") == pasted
    assert run.tmux_subcommands().count("send-keys") == 1
    assert managed.record() is None
    assert managed.targets.responses.response_started(SESSION_ID) == started


@pytest.mark.parametrize(
    ("screen", "confirms_only", "expected"),
    [
        pytest.param(_screen("あとで書く"), False, "draft", id="draft"),
        pytest.param(_screen(f"{RESUME_MESSAGE} 確認中"), False, "draft", id="with_text"),
        pytest.param(_screen(INPUT_TEXT_2), False, "draft", id="notice"),
        pytest.param(_screen(FIRST_MESSAGE), False, "draft", id="first_message"),
        pytest.param(_screen(visible=False), False, "dialog", id="dialog"),
        pytest.param(_screen(), True, "skipped", id="confirms_only_empty"),
    ],
)
def test_enter_resume_message_when_blocked(
    managed: _Managed,
    monkeypatch: pytest.MonkeyPatch,
    screen: str,
    expected: InputOutcome,
    *,
    confirms_only: bool,
) -> None:
    """入力できる画面でなければ、貼り付けも確定もしない（正常系）。"""
    # 準備
    run = _Runner(screens=[screen])
    _use_runner(monkeypatch, run)
    # 実行
    result = managed.targets.enter_resume_message(
        managed.folder,
        RESUME_MESSAGE,
        can_enter=lambda: True,
        is_delivered=lambda: False,
        confirms_only=confirms_only,
    )
    # 検証
    assert result == expected
    assert "send-keys" not in run.tmux_subcommands()
    assert "load-buffer" not in run.tmux_subcommands()


@pytest.mark.parametrize(
    ("change", "can_enter", "expected"),
    [
        pytest.param(_responding, True, "skipped", id="responding"),
        pytest.param(_confirmed, True, "skipped", id="confirmed"),
        pytest.param(_closing, True, "ended", id="closing"),
        pytest.param(_unchanged, False, "skipped", id="refused"),
    ],
)
def test_enter_resume_message_when_changed(
    managed: _Managed,
    monkeypatch: pytest.MonkeyPatch,
    change: Callable[[_Managed], None],
    expected: InputOutcome,
    *,
    can_enter: bool,
) -> None:
    """状況が変わっていれば入力しない（正常系）。"""
    # 準備
    run = _Runner(screens=[_screen()])
    _use_runner(monkeypatch, run)
    change(managed)
    # 実行
    result = managed.targets.enter_resume_message(
        managed.folder, RESUME_MESSAGE, can_enter=lambda: can_enter, is_delivered=lambda: False
    )
    # 検証
    assert result == expected
    assert run.tmux_subcommands() == []


def _keep(_managed: _Managed) -> None:
    """Enter の送信中に、何も起きない。"""


def _start_response(managed: _Managed) -> None:
    """Enter の送信中に、応答の始まりが届く。"""
    managed.targets.responses.response_started(SESSION_ID)


@pytest.mark.parametrize(
    ("outcomes", "during", "after"),
    [
        pytest.param({}, _keep, "responding", id="success"),
        pytest.param({"send-keys": 1}, _keep, "idle", id="exit_code"),
        pytest.param({}, _start_response, "idle", id="started_while_entering"),
    ],
)
def test_enter_recorded_when_entering(
    managed: _Managed,
    monkeypatch: pytest.MonkeyPatch,
    outcomes: dict[str, int | Exception],
    during: Callable[[_Managed], None],
    after: str,
) -> None:
    """Enter の送信中も応答の途中と判定する（正常系）。"""
    # 準備
    observed: list[str] = []

    def _on_call(command: list[str]) -> None:
        """`send-keys` を受けた時点の応答の段階を記録する。"""
        if command[3] == "send-keys":
            observed.append(managed.observe())
            during(managed)

    _use_runner(monkeypatch, _Runner(outcomes=outcomes, on_call=_on_call))
    # 実行
    managed.targets.enter(managed.folder, 2, choices=1)
    # 検証
    assert observed == ["responding"]
    assert managed.observe() == after


@pytest.mark.parametrize(
    ("enters", "known", "expected", "reads"),
    [
        pytest.param(True, None, "p1", 1, id="position"),
        pytest.param(False, None, None, 0, id="no_position"),
        pytest.param(True, "p0", "p0", 0, id="known"),
    ],
)
def test_resolve_prompt_id(
    managed: _Managed,
    monkeypatch: pytest.MonkeyPatch,
    *,
    enters: bool,
    known: str | None,
    expected: str | None,
    reads: int,
) -> None:
    """位置がある場合だけ求める（正常系）。"""
    # 準備
    monkeypatch.setattr(claude_input, "enter_to_claude", _entering("delivered", enters=enters))
    managed.targets.enter(managed.folder, 2, choices=1)
    record = managed.record()
    assert record is not None
    managed.write_record(replace(record, last_input=replace(record.last_input, prompt_id=known)))
    read: list[object] = []

    def _read_appended(folders: list[Path], _sizes: object) -> list[dict[str, object]]:
        """参照したことを記録し、通知を処理した応答の行を返却する。"""
        read.append(folders)
        return [_user_row("p1", INPUT_TEXT_2)]

    monkeypatch.setattr(claude_input, "read_appended", _read_appended)
    # 実行
    managed.targets.resolve_prompt_id(managed.folder)
    # 検証
    resolved = managed.record()
    assert resolved is not None
    assert resolved.last_input.prompt_id == expected
    assert len(read) == reads


@pytest.mark.parametrize(
    ("judged", "outcome"),
    [
        pytest.param("draft", "draft", id="draft"),
        pytest.param("dialog", "dialog", id="dialog"),
        pytest.param("empty", "failed", id="failed"),
    ],
)
def test_resolve_prompt_id_when_not_entered(
    managed: _Managed, monkeypatch: pytest.MonkeyPatch, judged: BoxState, outcome: InputOutcome
) -> None:
    """前の通知の応答の ID を、入力しなかった新規の送信に使用しない（正常系）。"""
    # 準備（前の通知は届き、応答 p1 が始まっている。新規の送信は Enter を送信しない）
    monkeypatch.setattr(
        claude_input, "read_appended", ignoring_args(lambda: [_user_row("p1", INPUT_TEXT_2)])
    )
    managed.sends = SENDS[:1]
    monkeypatch.setattr(claude_input, "enter_to_claude", _entering("delivered"))
    managed.targets.enter(managed.folder, 1)
    managed.targets.resolve_prompt_id(managed.folder)
    first = managed.record()
    managed.sends = SENDS
    monkeypatch.setattr(claude_input, "enter_to_claude", _entering(outcome, judged, enters=False))
    managed.targets.enter(managed.folder, 1, choices=1)
    # 実行
    managed.targets.resolve_prompt_id(managed.folder)
    # 検証
    assert first is not None
    assert first.last_input.prompt_id == "p1"
    record = managed.record()
    assert record is not None
    assert (record.last_input.sends, record.last_input.prompt_id) == (SENDS, None)


def test_resolve_prompt_id_when_record_changed(
    managed: _Managed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """会話の記録の参照中に最後の入力が変われば書き込まない（正常系）。"""
    # 準備
    managed.sends = SENDS[:1]
    monkeypatch.setattr(claude_input, "enter_to_claude", _entering("delivered"))
    managed.targets.enter(managed.folder, 1)
    changed = input_records.reset_for_sends(managed.record(), managed.session(), SENDS)

    def _read_appended(*_args: object) -> list[dict[str, object]]:
        """参照している間に、新規の送信が入力の状況を初期化する。"""
        managed.write_record(changed)
        return [_user_row("p1", INPUT_TEXT_2)]

    monkeypatch.setattr(claude_input, "read_appended", _read_appended)
    # 実行
    managed.targets.resolve_prompt_id(managed.folder)
    # 検証
    assert managed.record() == changed


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        pytest.param({"status": "running", "close_pending": False}, "target", id="running"),
        pytest.param({"status": "running", "close_pending": True}, "blocked", id="close_pending"),
        pytest.param({"status": "stopped", "close_pending": False}, "blocked", id="stopped"),
        pytest.param(None, None, id="no_record"),
    ],
)
def test_mindstella_session_target(
    tmp_path: Path, values: dict[str, object] | None, expected: str | None
) -> None:
    """状態のフォルダの MindStella のセッションで宛先を決める（正常系）。"""
    # 準備
    if values is not None:
        written = SessionState(
            session="S-0123456789ab",
            status="running",
            pane=f"{MINDSTELLA_WORKSPACE}:0.0",
            pid=CLAUDE_PID,
            pid_started_at=STARTED_AT,
            socket="/tmp/mst/tmux-1000/default",
            started_at="2026-11-15T00:00:00+00:00",
        ).replace(**values)
        state.update_session(tmp_path, MINDSTELLA_WORKSPACE, lambda _current: written)
    # 実行
    target = claude_input.mindstella_session_target(tmp_path, MINDSTELLA_WORKSPACE, cwd=tmp_path)
    # 検証
    if expected is None:
        assert target is None
    elif expected == "blocked":
        assert target is claude_input.BLOCKED
    else:
        assert isinstance(target, claude_input.InputTarget)
        assert target.socket == "/tmp/mst/tmux-1000/default"
        assert (target.pane, target.claude_pid, target.claude_started_at) == (
            f"{MINDSTELLA_WORKSPACE}:0.0",
            CLAUDE_PID,
            STARTED_AT,
        )


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        pytest.param(b"HOME=/h\0CLAUDE_CONFIG_DIR=/c/a\0", Path("/c/a"), id="set"),
        pytest.param(b"HOME=/h\0", claude_input.DEFAULT_CONFIG_DIR, id="not-set"),
        pytest.param(None, claude_input.DEFAULT_CONFIG_DIR, id="unreadable"),
    ],
)
def test_mindstella_session_target_when_config_dir(
    tmp_path: Path, environ: bytes | None, expected: Path
) -> None:
    """宛先の設定のフォルダは、プロセスの CLAUDE_CONFIG_DIR か既定のフォルダ（正常系）。"""
    # 準備
    proc_dir = tmp_path / "proc"
    if environ is not None:
        (proc_dir / str(CLAUDE_PID)).mkdir(parents=True)
        (proc_dir / str(CLAUDE_PID) / "environ").write_bytes(environ)
    written = SessionState(
        session="S-0123456789ab",
        status="running",
        pane=f"{MINDSTELLA_WORKSPACE}:0.0",
        pid=CLAUDE_PID,
        pid_started_at=STARTED_AT,
        started_at="2026-11-15T00:00:00+00:00",
    )
    state.update_session(tmp_path, MINDSTELLA_WORKSPACE, lambda _current: written)
    # 実行
    target = claude_input.mindstella_session_target(
        tmp_path, MINDSTELLA_WORKSPACE, cwd=tmp_path, proc_dir=proc_dir
    )
    # 検証
    assert isinstance(target, claude_input.InputTarget)
    assert target.config_dir == expected


@pytest.mark.parametrize(
    ("status", "close_pending", "restarted_ok", "waiter_ok", "expected", "restarter_calls"),
    [
        pytest.param("running", False, True, False, (True, False), 0, id="running"),
        pytest.param("running-dead", False, True, False, (True, True), 1, id="running-dead"),
        pytest.param("restarting", False, True, True, (True, False), 0, id="restarting-ready"),
        pytest.param("restarting", False, True, False, (False, False), 0, id="restarting-timeout"),
        pytest.param("crashed", False, True, False, (True, True), 1, id="crashed-restarted"),
        pytest.param("crashed", False, False, False, (False, False), 1, id="crashed-failed"),
        pytest.param("crashed", True, True, False, (False, False), 0, id="close-pending"),
    ],
)
def test_enter_or_restart(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    *,
    close_pending: bool,
    restarted_ok: bool,
    waiter_ok: bool,
    expected: tuple[bool, bool],
    restarter_calls: int,
) -> None:
    """落ちていれば再起動してから入力し、再起動の途中なら準備を待ってから入力する（正常系）。"""
    # 準備
    dead = status == "running-dead"
    written = SessionState(
        session="S-0123456789ab",
        status="running" if dead else status,
        close_pending=close_pending,
        pane=f"{MINDSTELLA_WORKSPACE}:0.0",
        pid=CLAUDE_PID,
        pid_started_at=STARTED_AT,
        started_at="2026-11-15T00:00:00+00:00",
    )
    state.update_session(tmp_path, MINDSTELLA_WORKSPACE, lambda _current: written)
    calls: list[Path] = []
    # running のまま落ちている: 再起動するまで貼れない
    monkeypatch.setattr(
        claude_input, "enter_to_claude", ignoring_args(lambda: "delivered" if not dead or calls else "ended")
    )

    def _restarter(root: Path) -> bool:
        """呼ばれたフォルダを記録し、成功なら running にする。"""
        calls.append(root)
        if restarted_ok:
            state.update_session(
                tmp_path,
                MINDSTELLA_WORKSPACE,
                lambda current: None if current is None else current.replace(status="running"),
            )
        return restarted_ok

    def _waiter(_root: Path) -> bool:
        """準備ができたら running にする（wait_until_running は running を確認してから真を返却する）。"""
        if waiter_ok:
            state.update_session(
                tmp_path,
                MINDSTELLA_WORKSPACE,
                lambda current: None if current is None else current.replace(status="running"),
            )
        return waiter_ok

    targets = claude_input.InputTargets(
        state_root=tmp_path,
        workspace_id=lambda _root: MINDSTELLA_WORKSPACE,
        restarter=_restarter,
        waiter=_waiter,
    )
    # 実行
    result = targets.enter_or_restart(tmp_path, 1)
    # 検証
    assert result == expected
    assert len(calls) == restarter_calls


def test_pane_lock() -> None:
    """ペインごとに 1 つの鍵を返却する（正常系）。"""
    # 準備
    targets = claude_input.InputTargets()
    # 実行
    pane_lock = targets.pane_lock(SOCKET, PANE)
    reconnect_lock = targets.reconnect_lock(SOCKET, PANE)
    # 検証
    assert targets.pane_lock(SOCKET, PANE) is pane_lock
    assert targets.reconnect_lock(SOCKET, PANE) is reconnect_lock
    assert targets.pane_lock(SOCKET, "%5") is not pane_lock
    assert targets.reconnect_lock(SOCKET, "%5") is not reconnect_lock
    assert pane_lock is not reconnect_lock


def test_read_appended(tmp_path: Path) -> None:
    """記録した大きさより後ろの完全な行のみを返却する（正常系）。"""
    # 準備
    folder = tmp_path / "a"
    before = '{"n": 0}\n'
    _write_jsonl(folder / "a.jsonl", before + '{"n": 1}\n読み込めない行\n[1]\n{"n": 2}\n{"n": 3}')
    _write_jsonl(folder / "b.jsonl", '{"n": 4}\n')
    sizes = {folder / "a.jsonl": len(before)}
    # 実行
    records = list(claude_input.read_appended([folder, tmp_path / "missing"], sizes))
    # 検証
    assert sorted(records, key=str) == [{"n": 1}, {"n": 2}, {"n": 4}]


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        pytest.param({"message": {"content": "本文"}}, "本文", id="text"),
        pytest.param(
            {"message": {"content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]}}, "ab", id="blocks"
        ),
        pytest.param({"type": "queue-operation"}, "", id="no_message"),
    ],
)
def test_message_text(record: dict[str, object], expected: str) -> None:
    """本文の構造ごとに文字列にする（正常系）。"""
    # 実行
    result = claude_input.message_text(record)
    # 検証
    assert result == expected
