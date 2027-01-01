"""claude_pane.py（ペインへの入力・画面の取得と、会話の記録の場所）の単体テスト。"""

from __future__ import annotations

import logging
import subprocess
import threading
import uuid
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

from mindstella.integrations.claude_code import claude_pane
from mindstella.shared import wait_limits

if TYPE_CHECKING:
    from collections.abc import Callable

    from mindstella.integrations.claude_code.claude_screen import PaneScreen


# 会話の記録の user の行に入る作業フォルダと、そのフォルダに該当する会話の記録のフォルダ名
WORK_DIR = Path("/work/ws")

# 名前が 230 文字になる作業フォルダと、その名前の先頭 200 文字（`-` を含む）
LONG_CWD = Path("/" + "a" * 229)

LONG_PREFIX = "-" + "a" * 199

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


def _target(tmp_path: Path) -> claude_pane.InputTarget:
    """作業フォルダが `/work/ws`・設定のフォルダが tmp_path の下の送信先を作る。"""
    return claude_pane.InputTarget(
        socket=SOCKET,
        pane=PANE,
        config_dir=tmp_path / "cfg",
        cwd=WORK_DIR,
        claude_pid=CLAUDE_PID,
        claude_started_at=STARTED_AT,
    )


def _target_at(config_dir: Path, cwd: Path) -> claude_pane.InputTarget:
    """設定のフォルダと作業フォルダを決めた送信先を作る。"""
    return claude_pane.InputTarget(
        socket=SOCKET,
        pane=PANE,
        config_dir=config_dir,
        cwd=cwd,
        claude_pid=CLAUDE_PID,
        claude_started_at=STARTED_AT,
    )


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


def _make_folders(projects: Path, names: list[str] | None) -> None:
    """projects の下に、名前ごとのフォルダを作る（names が None なら projects も作らない）。"""
    if names is None:
        return
    for name in names:
        (projects / name).mkdir(parents=True)


def _names(paths: list[Path]) -> set[str]:
    """パスの最後の名前の集合を返却する。"""
    return {path.name for path in paths}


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
    result = claude_pane.is_session_alive(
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
    result = claude_pane.is_session_alive(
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
    result = claude_pane.transcript_dirs(target)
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
    result = claude_pane.transcript_dirs(target)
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
    result = claude_pane.main_transcript(tmp_path, cwd, "c1")
    # 検証
    assert result == path


def test_main_transcript_when_missing(tmp_path: Path) -> None:
    """サブエージェントの記録のみの場合と、フォルダが無い場合は None（正常系）。"""
    # 準備
    subagents = tmp_path / "projects" / "-work" / "c1" / "subagents"
    subagents.mkdir(parents=True)
    (subagents / "c1.jsonl").write_text("", encoding="utf-8")
    # 実行・検証
    assert claude_pane.main_transcript(tmp_path, Path("/work"), "c1") is None
    assert claude_pane.main_transcript(tmp_path / "none", Path("/work"), "c1") is None


def test_new_buffer_name() -> None:
    """呼ぶたびに違う名前を返却する（正常系）。"""
    # 実行
    names = [claude_pane.new_buffer_name(), claude_pane.new_buffer_name()]
    # 検証
    assert [name.startswith("mindstella-") for name in names] == [True, True]
    assert names[0] != names[1]


def test_paste_to_pane(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """3 つのコマンドを順に呼ぶ（正常系）。"""
    # 準備
    run = _Runner()
    monkeypatch.setattr(uuid, "uuid4", lambda: "u1")
    # 実行
    result = claude_pane.paste_to_pane(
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
    result = claude_pane.paste_to_pane(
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
    result = claude_pane.paste_to_pane(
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
        result = claude_pane.paste_to_pane(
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
            claude_pane.paste_to_pane(target, text, deadline=DEADLINE, run=_run, clock=lambda: CLOCK_BEFORE)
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
    result = claude_pane.press_enter(_target(tmp_path), run=run.binary)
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
    result = claude_pane.read_screen(
        SOCKET, PANE, deadline=DEADLINE, run=run.text, clock=lambda: CLOCK_BEFORE
    )
    # 検証
    assert _screen_state(result) == expected
    assert len(run.commands) == 1
