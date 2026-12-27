"""claude_input.py（まとめて送信した後の Claude Code への入力：送信先・tmux への貼り付け・会話の記録での確認）の単体テスト。"""

from __future__ import annotations

import json
import logging
import math
import subprocess
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

import claude_input
import state
from fakes import ignoring_args
from state import SessionState

if TYPE_CHECKING:
    from collections.abc import Callable

# 会話の記録の user の行に入る作業フォルダと、そのフォルダに該当する会話の記録のフォルダ名
WORK_DIR = Path("/work/ws")
WORK_FOLDER_NAME = "-work-ws"

# 届いたかの判定で探す、入力した文字列
TEXT = "[mindstella] ユーザーからのコメントが 3 件届きました。再読み込みしてください。"

# 件数 2 で入力する文字列と、その UTF-8 のバイト列
INPUT_TEXT_2 = "[mindstella] ユーザーからのコメントが 2 件届きました。再読み込みしてください。"
INPUT_BYTES_2 = INPUT_TEXT_2.encode("utf-8")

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
    ) -> None:
        """コマンドごとの応答・tmux のサブコマンドごとの結果・呼ばれたときに動かす処理を受け取る。"""
        self.commands: list[list[str]] = []
        self.kwargs: list[dict[str, object]] = []
        self._responses = ALIVE_RESPONSES if responses is None else responses
        self._outcomes = {} if outcomes is None else outcomes
        self._on_call = on_call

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

    def _enter_to_claude(*_args: object, **kwargs: object) -> bool:
        """引き渡されたターンプロンプトを記録して真を返却する。"""
        passed.append(kwargs["turn_prompt"])
        return True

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
    """同じペインには同じ入力の鍵、別のペインには別の入力の鍵を引き渡し、貼り付けの鍵は 1 本（正常系）。"""
    # 準備
    passed: list[tuple[threading.Lock | None, threading.Lock]] = []

    def _enter_to_claude(
        target: claude_input.InputTarget | None,
        count: int,
        *,
        choices: int = 0,
        turn_prompt: str = "",
        pane_lock: threading.Lock | None,
        paste_lock: threading.Lock,
    ) -> bool:
        """引き渡された鍵を記録して偽を返却する。"""
        passed.append((pane_lock, paste_lock))
        return False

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
    (lock_a, paste_a), (lock_b, paste_b), (lock_c, paste_c) = passed
    assert lock_a is not None
    assert lock_a is lock_b
    assert lock_c is not None
    assert lock_c is not lock_a
    assert paste_a is paste_b is paste_c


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


def test_paste_to_pane(tmp_path: Path) -> None:
    """3 つのコマンドを順に呼ぶ（正常系）。"""
    # 準備
    run = _Runner()
    # 実行
    result = claude_input.paste_to_pane(
        _target(tmp_path), "x", deadline=DEADLINE, run=run.binary, clock=lambda: CLOCK_BEFORE
    )
    # 検証
    assert result is None
    assert run.commands == [
        ["tmux", "-S", "/s", "load-buffer", "-b", "mindstella-input", "-"],
        ["tmux", "-S", "/s", "paste-buffer", "-p", "-d", "-b", "mindstella-input", "-t", "%3"],
        ["tmux", "-S", "/s", "send-keys", "-t", "%3", "Enter"],
    ]
    assert run.kwargs[0]["input"] == b"x"


@pytest.mark.parametrize(
    ("outcomes", "clock_now", "expected_called", "expected_reason"),
    [
        pytest.param(
            {"paste-buffer": 1},
            CLOCK_BEFORE,
            ["load-buffer", "paste-buffer"],
            "paste-buffer",
            id="exit_code",
        ),
        pytest.param(
            {"load-buffer": subprocess.TimeoutExpired(cmd="tmux", timeout=0.1)},
            CLOCK_BEFORE,
            ["load-buffer"],
            "時間内に終わらない",
            id="timeout",
        ),
        pytest.param(
            {"load-buffer": OSError("tmux が無い")},
            CLOCK_BEFORE,
            ["load-buffer"],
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


def test_enter_to_claude(tmp_path: Path) -> None:
    """貼った後に会話の記録に入れば真（正常系）。"""
    # 準備
    transcript = _work_folder(tmp_path) / "session.jsonl"

    def _on_call(command: list[str]) -> None:
        """`send-keys` を受けたら、入力した文字列の user の行を会話の記録へ追記する。"""
        if command[0] == "tmux" and command[3] == "send-keys":
            _append_jsonl(
                transcript,
                json.dumps(
                    {
                        "type": "user",
                        "cwd": "/work/ws",
                        "message": {"role": "user", "content": INPUT_TEXT_2},
                    },
                    ensure_ascii=False,
                )
                + "\n",
            )

    run = _Runner(on_call=_on_call)
    fake = _FakeTime()
    # 実行
    result = claude_input.enter_to_claude(
        _target(tmp_path),
        2,
        pane_lock=threading.Lock(),
        paste_lock=threading.Lock(),
        run=run,
        clock=fake.clock,
        sleep=fake.sleep,
        proc_dir=NO_PROC_DIR,
    )
    # 検証
    assert result is True
    assert run.kwargs_of("load-buffer")["input"] == INPUT_BYTES_2


def test_enter_to_claude_when_turn_prompt(tmp_path: Path) -> None:
    """ターンプロンプトを含む入力を 1 回で貼り、件数の行で届いたかを判定する（正常系）。"""
    # 準備
    transcript = _work_folder(tmp_path) / "session.jsonl"
    count_line = "[mindstella] ユーザーからのコメントが 2 件届きました。再読み込みしてください。"
    line = json.dumps(
        {"type": "user", "cwd": "/work/ws", "message": {"role": "user", "content": count_line}}, ensure_ascii=False
    )

    def _on_call(command: list[str]) -> None:
        """`send-keys` を受けたら、件数の行のみを含む user の行を会話の記録へ追記する。"""
        if command[0] == "tmux" and command[3] == "send-keys":
            _append_jsonl(transcript, f"{line}\n")

    run = _Runner(on_call=_on_call)
    fake = _FakeTime()
    # 実行
    result = claude_input.enter_to_claude(
        _target(tmp_path),
        2,
        turn_prompt="一行目\n二行目",
        pane_lock=threading.Lock(),
        paste_lock=threading.Lock(),
        run=run,
        clock=fake.clock,
        sleep=fake.sleep,
        proc_dir=NO_PROC_DIR,
    )
    # 検証
    assert result is True
    assert run.tmux_subcommands().count("load-buffer") == 1
    assert run.kwargs_of("load-buffer")["input"] == f"{count_line}\n\n## ターンプロンプト\n\n一行目\n二行目".encode()


def test_enter_to_claude_when_outside_tmux() -> None:
    """送信先が無ければ ps・tmux を呼ばずに偽（正常系）。"""
    # 準備
    run = _Runner()
    fake = _FakeTime()
    # 実行
    result = claude_input.enter_to_claude(
        None,
        2,
        pane_lock=None,
        paste_lock=threading.Lock(),
        run=run,
        clock=fake.clock,
        sleep=fake.sleep,
        proc_dir=NO_PROC_DIR,
    )
    # 検証
    assert result is False
    assert run.commands == []


def test_enter_to_claude_when_session_ended(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """宛先のセッションが終わっていれば貼らずに偽（異常系）。"""
    # 準備
    run = _Runner(responses={**ALIVE_RESPONSES, LSTART_KEY: (1, "")})
    fake = _FakeTime()
    caplog.set_level(logging.WARNING)
    # 実行
    result = claude_input.enter_to_claude(
        _target(tmp_path),
        2,
        pane_lock=threading.Lock(),
        paste_lock=threading.Lock(),
        run=run,
        clock=fake.clock,
        sleep=fake.sleep,
        proc_dir=NO_PROC_DIR,
    )
    # 検証
    assert result is False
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
    result = claude_input.enter_to_claude(
        _target(tmp_path),
        2,
        pane_lock=threading.Lock(),
        paste_lock=threading.Lock(),
        run=run,
        clock=fake.clock,
        sleep=fake.sleep,
        proc_dir=NO_PROC_DIR,
    )
    # 検証
    assert result is False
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
    paste_lock = threading.Lock()
    held_while_sleeping: list[bool] = []

    def _sleep(seconds: float) -> None:
        """待つたびに貼り付けの鍵を持っているかを記録し、時刻を進める。"""
        held_while_sleeping.append(paste_lock.locked())
        fake.sleep(seconds)

    caplog.set_level(logging.WARNING)
    # 実行
    result = claude_input.enter_to_claude(
        _target(tmp_path),
        2,
        pane_lock=threading.Lock(),
        paste_lock=paste_lock,
        run=run,
        clock=fake.clock,
        sleep=_sleep,
        proc_dir=NO_PROC_DIR,
    )
    # 検証
    assert result is False
    assert sum(fake.sleeps) <= claude_input.CONFIRM_DEADLINE_SEC
    assert "WARNING" in caplog.text
    assert held_while_sleeping
    assert not any(held_while_sleeping)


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
    result = claude_input.enter_to_claude(
        _target(tmp_path),
        2,
        pane_lock=threading.Lock(),
        paste_lock=threading.Lock(),
        run=run,
        clock=fake.clock,
        sleep=fake.sleep,
        proc_dir=NO_PROC_DIR,
    )
    # 検証
    assert result is False
    assert math.isclose(math.fsum(fake.sleeps), claude_input.CONFIRM_DEADLINE_SEC)


def test_enter_to_claude_when_concurrent(tmp_path: Path) -> None:
    """同時の入力を重ねない（正常系）。"""
    # 準備（ペインで直に Claude Code を動かした宛先にして、1 回の入力の呼び出しを 5 つにする）
    target = _target(tmp_path)
    lock = threading.Lock()
    paste_lock = threading.Lock()
    fake = _FakeTime()
    owners: list[int] = []
    first_call_started = threading.Event()
    second_about_to_call = threading.Event()

    def _on_call(command: list[str]) -> None:
        """呼んだスレッドを記録し、最初の呼び出しでは他方のスレッドが鍵を待ち始めるまで待つ。"""
        owners.append(threading.get_ident())
        if len(owners) == 1:
            first_call_started.set()
            second_about_to_call.wait(timeout=5)
            # 他方のスレッドが鍵を待ち始める猶予
            time.sleep(0.1)

    run = _Runner(responses=DIRECT_RESPONSES, on_call=_on_call)

    def _first() -> None:
        """先に入力する。"""
        claude_input.enter_to_claude(
            target,
            2,
            pane_lock=lock,
            paste_lock=paste_lock,
            run=run,
            clock=fake.clock,
            sleep=fake.sleep,
            proc_dir=NO_PROC_DIR,
        )

    def _second() -> None:
        """先の入力が始まった後に入力する。"""
        first_call_started.wait(timeout=5)
        second_about_to_call.set()
        claude_input.enter_to_claude(
            target,
            2,
            pane_lock=lock,
            paste_lock=paste_lock,
            run=run,
            clock=fake.clock,
            sleep=fake.sleep,
            proc_dir=NO_PROC_DIR,
        )

    threads = [threading.Thread(target=_first), threading.Thread(target=_second)]
    # 実行
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    # 検証（ps・display-message・3 つの tmux のコマンドの 5 つずつが、スレッドごとにまとまる）
    assert len(owners) == 10
    assert len(set(owners[:5])) == 1
    assert len(set(owners[5:])) == 1
    assert owners[0] != owners[5]


# MindStella のセッションのワークスペースの ID
MINDSTELLA_WORKSPACE = "mindstella-家計簿-3f2a9c"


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
        claude_input, "enter_to_claude", ignoring_args(lambda: not dead or bool(calls))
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
