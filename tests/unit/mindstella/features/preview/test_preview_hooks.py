"""preview_hooks.py（配信のフックの呼び出しと、外の入口の登録の確認・呼び直し・見回り）の単体テスト。"""

from __future__ import annotations

import sys
import threading
import time
from typing import TYPE_CHECKING

import pytest

from mindstella.features.preview import preview_hooks
from mindstella.shared import wait_limits
from mindstella.shared.errors import ApiError
from wait_helpers import set_defaults, set_waits

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Callable
    from pathlib import Path

# 子プロセスやスレッドの終わりを待つ上限秒数
HTTP_TIMEOUT_SEC = 60

# テストのワークスペースの ID
WORKSPACE_A = "mindstella-家計簿-3f2a9c"
WORKSPACE_B = "mindstella-台本-7b1e04"

# 登録の確認を記録するイベント名
LOST_EVENT = "mindstella.preview.registration_lost"
CHECK_FAILED_EVENT = "mindstella.preview.registration_check_failed"
CHECK_RECOVERED_EVENT = "mindstella.preview.registration_check_recovered"


def test_run_hook(tmp_path: Path) -> None:
    """末尾にポート・名前・画面のパスを追加して起動する（正常系）。"""
    # 準備
    written = tmp_path / "written.txt"
    command = (
        sys.executable,
        "-c",
        "import sys,pathlib; "
        "pathlib.Path(sys.argv[1]).write_text(' '.join(sys.argv[2:]), encoding='utf-8')",
        str(written),
    )
    # 実行
    process = preview_hooks.run_hook(command, 8784, "家計簿", "/w/mindstella-x-1/")
    # 検証
    assert process is not None
    assert process.wait(timeout=HTTP_TIMEOUT_SEC) == 0
    assert written.read_text(encoding="utf-8") == "8784 家計簿 /w/mindstella-x-1/"


def test_run_hook_when_command_missing() -> None:
    """コマンドが無ければ None で例外を送出しない（異常系）。"""
    # 実行
    process = preview_hooks.run_hook(("mindstella-no-such-command",), 8784, "家計簿", "/w/mindstella-x-1/")
    # 検証
    assert process is None


def _hook_target() -> preview_hooks.HookTarget:
    """起動時のフックの対象（ワークスペース kakeibo）。"""
    return preview_hooks.HookTarget(
        kind="start",
        name="kakeibo",
        path="/w/mindstella-x-1/",
        title="家計簿",
        url="http://127.0.0.1:8784/w/mindstella-x-1/",
    )


def _record_reports(
    monkeypatch: pytest.MonkeyPatch, thread: threading.Thread | None = None
) -> list[tuple[str, str, str]]:
    """preview_hooks.report_hook_failure を、種類・理由・詳細を記録して thread を返却する関数に差し替え、記録する入れ物を返却する。"""
    reports: list[tuple[str, str, str]] = []

    def _report(target: preview_hooks.HookTarget, reason: str, detail: str) -> threading.Thread | None:
        """通知せずに、指定された値だけを記録する。"""
        reports.append((target.kind, reason, detail))
        return thread

    monkeypatch.setattr(preview_hooks, "report_hook_failure", _report)
    return reports


def _python_hook(code: str) -> tuple[str, ...]:
    """code を実行する Python のコマンド（末尾の引数は読み捨てる）。"""
    return (sys.executable, "-c", code)


def test_watch_hook_when_exit_code(monkeypatch: pytest.MonkeyPatch) -> None:
    """0 以外で終了したら終了コードで報告する（正常系）。"""
    # 準備
    reports = _record_reports(monkeypatch)
    process = preview_hooks.run_hook(
        _python_hook("raise SystemExit(2)"), 8784, "kakeibo", "/w/mindstella-x-1/"
    )
    # 実行
    thread = preview_hooks.watch_hook(process, _hook_target())
    thread.join(timeout=HTTP_TIMEOUT_SEC)
    # 検証
    assert thread.daemon is True
    assert reports == [("start", "exit_code", "2")]


def test_watch_hook_when_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """終了コード 0 なら報告しない（正常系）。"""
    # 準備
    reports = _record_reports(monkeypatch)
    process = preview_hooks.run_hook(
        _python_hook("raise SystemExit(0)"), 8784, "kakeibo", "/w/mindstella-x-1/"
    )
    # 実行
    thread = preview_hooks.watch_hook(process, _hook_target())
    thread.join(timeout=HTTP_TIMEOUT_SEC)
    # 検証
    assert reports == []


def test_watch_hook_when_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """上限まで終了しなければ時間切れで報告し、プロセスは止めない（正常系）。"""
    # 準備
    reports = _record_reports(monkeypatch)
    process = preview_hooks.run_hook(
        _python_hook("import time; time.sleep(5)"), 8784, "kakeibo", "/w/mindstella-x-1/"
    )
    assert process is not None
    # 実行
    thread = preview_hooks.watch_hook(process, _hook_target(), timeout=0.2)
    thread.join(timeout=HTTP_TIMEOUT_SEC)
    # 検証
    assert reports == [("start", "timeout", "0")]
    assert process.poll() is None
    process.kill()
    process.wait()


def test_watch_hook_when_not_started(monkeypatch: pytest.MonkeyPatch) -> None:
    """起動できなかったら起動できないで報告する（正常系）。"""
    # 準備
    reports = _record_reports(monkeypatch)
    # 実行
    thread = preview_hooks.watch_hook(None, _hook_target())
    thread.join(timeout=HTTP_TIMEOUT_SEC)
    # 検証
    assert reports == [("start", "not_started", "")]


def test_wait_hooks(monkeypatch: pytest.MonkeyPatch) -> None:
    """失敗したフックだけを報告する（正常系）。"""
    # 準備
    reports = _record_reports(monkeypatch)
    succeeded = preview_hooks.run_hook(_python_hook("raise SystemExit(0)"), 8784, "a", "/w/a/")
    failed = preview_hooks.run_hook(_python_hook("raise SystemExit(2)"), 8784, "b", "/w/b/")
    # 実行
    preview_hooks.wait_hooks(
        [(succeeded, _hook_target()), (failed, _hook_target()), (None, _hook_target())]
    )
    # 検証
    assert sorted(reports) == [("start", "exit_code", "2"), ("start", "not_started", "")]


def test_wait_hooks_when_many_time_out(monkeypatch: pytest.MonkeyPatch) -> None:
    """終了しないフックが何件あっても、待つのは 1 つの期限まで（正常系）。"""
    # 準備
    sleeping = threading.Thread(target=time.sleep, args=(5,), daemon=True)
    sleeping.start()
    reports = _record_reports(monkeypatch, sleeping)
    processes = [
        preview_hooks.run_hook(_python_hook("import time; time.sleep(5)"), 8784, name, f"/w/{name}/")
        for name in ("a", "b", "c")
    ]
    started = time.monotonic()
    # 実行
    preview_hooks.wait_hooks(
        [(process, _hook_target()) for process in processes], timeout=0.3, send_timeout=0.3
    )
    elapsed = time.monotonic() - started
    # 検証
    assert reports == [("start", "timeout", "0")] * 3
    assert elapsed < 1.5
    for process in processes:
        assert process is not None
        process.kill()
        process.wait()


def test_wait_hooks_when_stop_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    """停止の時刻を過ぎたら、フックも通知も待たない（正常系）。"""
    # 準備
    sleeping = threading.Thread(target=time.sleep, args=(5,), daemon=True)
    sleeping.start()
    _record_reports(monkeypatch, sleeping)
    process = preview_hooks.run_hook(_python_hook("import time; time.sleep(5)"), 8784, "a", "/w/a/")
    started = time.monotonic()
    # 実行
    preview_hooks.wait_hooks([(process, _hook_target())], stop_deadline=started + 0.3)
    elapsed = time.monotonic() - started
    # 検証
    assert elapsed < 1.0
    assert process is not None
    process.kill()
    process.wait()


def test_report_hook_failure(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ログに記録して通知を呼ぶ（正常系）。"""
    # 準備
    notified: list[tuple[str, str, str, str, str | None]] = []

    def _notify(name: str, kind: str, reason: str, detail: str, url: str | None) -> None:
        """送信せずに、指定された値だけを記録する。"""
        notified.append((name, kind, reason, detail, url))

    monkeypatch.setattr(preview_hooks.notify, "notify_hook_failed", _notify)
    caplog.set_level("WARNING")
    # 実行
    preview_hooks.report_hook_failure(_hook_target(), "exit_code", "2")
    # 検証
    assert "mindstella.preview.hook_failed" in caplog.text
    assert "start" in caplog.text
    assert "kakeibo" in caplog.text
    assert "exit_code" in caplog.text
    assert "2" in caplog.text
    assert notified == [
        ("家計簿", "start", "exit_code", "2", "http://127.0.0.1:8784/w/mindstella-x-1/")
    ]


class _EndedProcess:
    """指定の終了コードで終了済みのフックの子プロセスの代わり。"""

    def __init__(self, returncode: int) -> None:
        """終了コードを受け取る。"""
        self.returncode = returncode

    def wait(self, timeout: float | None = None) -> int:
        """終了済みなので、すぐ終了コードを返却する。"""
        return self.returncode

    def poll(self) -> int:
        """終了済みの終了コードを返却する。"""
        return self.returncode


class _FakeHooks:
    """コマンドごとに決めた終了コードを順に返却し、受け取った引数を記録するフック。None は起動できない。"""

    def __init__(self, *, start: list[int | None], check: list[int | None]) -> None:
        """コマンドごとの終了コードの並びを受け取る（最後の値は繰り返す）。"""
        self.codes = {"start": start, "check": check}
        self.calls: list[tuple[tuple[str, ...], int, str, str]] = []

    def __call__(
        self, command: tuple[str, ...], port: int, name: str, path: str
    ) -> _EndedProcess | None:
        """引数を記録し、次の終了コードで終了済みの子プロセスを返却する。"""
        self.calls.append((command, port, name, path))
        queue = self.codes[command[0]]
        code = queue.pop(0) if len(queue) > 1 else queue[0]
        return None if code is None else _EndedProcess(code)

    def names(self) -> list[str]:
        """呼ばれたコマンドの名前を、呼ばれた順に返却する。"""
        return [call[0][0] for call in self.calls]


def _install(
    monkeypatch: pytest.MonkeyPatch, *, start: list[int | None], check: list[int | None]
) -> _FakeHooks:
    """run_hook を、決めた終了コードを返却する _FakeHooks に差し替えて返却する。"""
    hooks = _FakeHooks(start=start, check=check)
    monkeypatch.setattr(preview_hooks, "run_hook", hooks)
    return hooks


def _hooks(
    start: tuple[str, ...] = ("start",), check: tuple[str, ...] = ("check",)
) -> preview_hooks.PreviewHooks:
    """起動時のフックと確認用のフックを持つ登録の管理を作る。"""
    return preview_hooks.PreviewHooks(port=8784, start_command=start, check_command=check)


def _start_and_wait(hooks: preview_hooks.PreviewHooks) -> None:
    """配り始めたときの起動時のフックを呼び、終わり（か上限）まで待つ。"""
    hooks.acquire(WORKSPACE_A)
    hooks.run_start(WORKSPACE_A, _hook_target()).join(timeout=HTTP_TIMEOUT_SEC)


def _start_nothing(_hooks_without_start: preview_hooks.PreviewHooks) -> None:
    """起動時のフックが無いので、何も呼ばない。"""


def _ensure(hooks: preview_hooks.PreviewHooks) -> str | tuple[int, str, str]:
    """登録を確認し、登録の状態か、送出した ApiError のステータス・段階・理由を返却する。"""
    try:
        return hooks.ensure_registered(WORKSPACE_A, _hook_target)
    except ApiError as error:
        return error.status, error.stage, error.detail


def _event_count(caplog: pytest.LogCaptureFixture, event: str) -> int:
    """イベント名の記録の数を返却する。"""
    return len([r for r in caplog.records if r.getMessage().split(" ")[0] == event])


def _signal_hook(signal: Path) -> tuple[str, ...]:
    """合図のファイルができるまで待って終了コード 0 で終わる Python のコマンド。"""
    return _python_hook(
        "import pathlib, time\n"
        f"while not pathlib.Path({str(signal)!r}).exists(): time.sleep(0.02)"
    )


START_FAILED = (502, "hook", "起動時のフックが失敗しました（終了コード 2）")


@pytest.mark.parametrize(
    ("start", "check", "expected"),
    [
        pytest.param(("start",), ("check",), True, id="both"),
        pytest.param(("start",), (), False, id="start_only"),
        pytest.param((), ("check",), False, id="check_only"),
        pytest.param((), (), False, id="neither"),
    ],
)
def test_can_check(start: tuple[str, ...], check: tuple[str, ...], *, expected: bool) -> None:
    """両方のフックがあるときだけ確認できる（正常系）。"""
    # 実行
    result = _hooks(start, check).can_check
    # 検証
    assert result is expected


def test_acquire() -> None:
    """別のスレッドが放した後に取れる（正常系）。"""
    # 準備
    hooks = _hooks()
    hooks.acquire(WORKSPACE_A)
    releaser = threading.Timer(0.05, hooks.release, args=(WORKSPACE_A,))
    # 実行
    releaser.start()
    hooks.acquire(WORKSPACE_A, wait_sec=HTTP_TIMEOUT_SEC)
    # 検証
    with pytest.raises(ApiError, match="フック"):
        hooks.acquire(WORKSPACE_A, wait_sec=0)


@pytest.mark.parametrize("wait_sec", [pytest.param(0, id="no_wait"), pytest.param(0.1, id="wait")])
def test_acquire_when_busy(wait_sec: float) -> None:
    """待つ上限までに取れなければ 503。別のワークスペースの鍵は取れる（異常系）。"""
    # 準備
    hooks = _hooks()
    hooks.acquire(WORKSPACE_A)
    # 実行・検証
    with pytest.raises(ApiError, match="フック") as raised:
        hooks.acquire(WORKSPACE_A, wait_sec=wait_sec)
    assert (raised.value.status, raised.value.stage) == (503, "registration")
    hooks.acquire(WORKSPACE_B, wait_sec=0)


def test_run_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """フックが終わるまで鍵を持ち、終わったら放す（正常系）。"""
    # 準備
    reports = _record_reports(monkeypatch)
    signal = tmp_path / "signal"
    hooks = _hooks(start=_signal_hook(signal))
    hooks.acquire(WORKSPACE_A)
    # 実行
    thread = hooks.run_start(WORKSPACE_A, _hook_target())
    with pytest.raises(ApiError, match="フック"):
        hooks.acquire(WORKSPACE_A, wait_sec=0)
    signal.touch()
    thread.join(timeout=HTTP_TIMEOUT_SEC)
    hooks.acquire(WORKSPACE_A, wait_sec=0)
    # 検証
    assert thread.daemon is True
    assert reports == []


def test_run_start_when_failed_before(monkeypatch: pytest.MonkeyPatch) -> None:
    """配り始めるたびに失敗を報告する（正常系）。"""
    # 準備
    _install(monkeypatch, start=[2], check=[0])
    reports = _record_reports(monkeypatch)
    hooks = _hooks()
    # 実行
    _start_and_wait(hooks)
    _start_and_wait(hooks)
    # 検証
    assert reports == [("start", "exit_code", "2"), ("start", "exit_code", "2")]


@pytest.mark.parametrize(
    ("start", "begin", "expected", "called"),
    [
        pytest.param(("start",), _start_and_wait, "registered", ["start"], id="succeeded"),
        pytest.param((), _start_nothing, "unchecked", [], id="no_hook"),
    ],
)
def test_wait_start(
    monkeypatch: pytest.MonkeyPatch,
    start: tuple[str, ...],
    begin: Callable[[preview_hooks.PreviewHooks], None],
    expected: str,
    called: list[str],
) -> None:
    """配り始めたときのフックの結果を返却する（正常系）。"""
    # 準備
    fake = _install(monkeypatch, start=[0], check=[0])
    hooks = _hooks(start)
    begin(hooks)
    # 実行
    result = hooks.wait_start(WORKSPACE_A)
    # 検証
    assert result == expected
    assert fake.names() == called


def test_wait_start_when_running(tmp_path: Path) -> None:
    """フックが動いている間は戻らず、終わった後に結果を返却する（正常系）。"""
    # 準備
    signal = tmp_path / "signal"
    hooks = _hooks(start=_signal_hook(signal))
    hooks.acquire(WORKSPACE_A)
    hooks.run_start(WORKSPACE_A, _hook_target())
    results: list[str] = []
    waiting = threading.Thread(target=lambda: results.append(hooks.wait_start(WORKSPACE_A)))
    # 実行
    waiting.start()
    waiting.join(timeout=0.3)
    results_while_running = list(results)
    signal.touch()
    waiting.join(timeout=HTTP_TIMEOUT_SEC)
    # 検証
    assert results_while_running == []
    assert results == ["registered"]


def test_wait_start_when_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    """フックが失敗していれば 502 で、鍵は放す（異常系）。"""
    # 準備
    _install(monkeypatch, start=[2], check=[0])
    _record_reports(monkeypatch)
    hooks = _hooks()
    _start_and_wait(hooks)
    # 実行・検証
    with pytest.raises(ApiError, match="終了コード 2") as raised:
        hooks.wait_start(WORKSPACE_A)
    assert (raised.value.status, raised.value.stage) == (502, "hook")
    hooks.acquire(WORKSPACE_A, wait_sec=0)


@pytest.mark.parametrize(
    ("code", "expected", "called"),
    [
        pytest.param(0, "present", ["check"], id="present"),
        pytest.param(3, "registered", ["check", "start"], id="missing"),
        pytest.param(1, "unchecked", ["check"], id="unknown"),
        pytest.param(None, "unchecked", ["check"], id="not_started"),
    ],
)
def test_ensure_registered(
    monkeypatch: pytest.MonkeyPatch, code: int | None, expected: str, called: list[str]
) -> None:
    """確認の終了コードで呼び直すかを決め、フックへ同じ引数を指定する（正常系）。"""
    # 準備
    fake = _install(monkeypatch, start=[0], check=[code])
    # 実行
    result = _ensure(_hooks())
    # 検証
    assert result == expected
    assert fake.names() == called
    assert {call[1:] for call in fake.calls} == {(8784, "kakeibo", "/w/mindstella-x-1/")}


def test_ensure_registered_when_not_checkable(monkeypatch: pytest.MonkeyPatch) -> None:
    """確認用のフックが無ければ何も呼ばない（正常系）。"""
    # 準備
    fake = _install(monkeypatch, start=[0], check=[0])
    # 実行
    result = _ensure(_hooks(check=()))
    # 検証
    assert result == "unchecked"
    assert fake.calls == []


def test_ensure_registered_when_check_times_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """確認用のフックが上限まで終わらなければ、登録が無いとみなさない（正常系）。"""
    # 準備
    reports = _record_reports(monkeypatch)
    set_waits(monkeypatch, {"preview.hook": 0.2})
    signal, started = tmp_path / "signal", tmp_path / "started"
    hooks = _hooks(
        start=_python_hook(f"import pathlib; pathlib.Path({str(started)!r}).touch()"),
        check=_signal_hook(signal),
    )
    # 実行
    result = _ensure(hooks)
    signal.touch()
    # 検証
    assert result == "unchecked"
    assert started.exists() is False
    assert reports == []


def test_ensure_registered_when_start_fails(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """呼び直しが失敗したら 502 で、報告と記録は続けた失敗の 1 回だけ（異常系）。"""
    # 準備
    _install(monkeypatch, start=[2], check=[3, 3, 3, 0, 3])
    reports = _record_reports(monkeypatch)
    hooks = _hooks()
    caplog.set_level("INFO")
    # 実行
    results = [_ensure(hooks), _ensure(hooks), _ensure(hooks), _ensure(hooks), _ensure(hooks)]
    # 検証
    assert results == [START_FAILED, START_FAILED, START_FAILED, "present", START_FAILED]
    assert reports == [("start", "exit_code", "2"), ("start", "exit_code", "2")]
    assert _event_count(caplog, LOST_EVENT) == 2


def test_ensure_registered_when_start_failed_before(monkeypatch: pytest.MonkeyPatch) -> None:
    """配り始めたときの失敗に続く失敗は報告しない（正常系）。"""
    # 準備
    _install(monkeypatch, start=[2], check=[3])
    reports = _record_reports(monkeypatch)
    hooks = _hooks()
    _start_and_wait(hooks)
    # 実行
    result = _ensure(hooks)
    # 検証
    assert result == START_FAILED
    assert reports == [("start", "exit_code", "2")]


def test_ensure_registered_when_check_recovers(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """確認できない状態の始まりと復旧だけを記録する（正常系）。"""
    # 準備
    _install(monkeypatch, start=[0], check=[1, 1, 0, 3])
    hooks = _hooks()
    caplog.set_level("INFO")
    # 実行
    results = [_ensure(hooks), _ensure(hooks), _ensure(hooks), _ensure(hooks)]
    # 検証
    assert results == ["unchecked", "unchecked", "present", "registered"]
    assert _event_count(caplog, CHECK_FAILED_EVENT) == 1
    assert "exit_code" in next(r.getMessage() for r in caplog.records if CHECK_FAILED_EVENT in r.getMessage())
    assert _event_count(caplog, CHECK_RECOVERED_EVENT) == 1


def _run_start_until_timeout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[preview_hooks.PreviewHooks, Path, Path]:
    """上限まで終わらない起動時のフックを動かしたままにし、登録の管理・合図のファイル・確認用のフックの記録を返却する。"""
    set_waits(monkeypatch, {"preview.hook": 0.2})
    signal, checked = tmp_path / "signal", tmp_path / "checked"
    hooks = _hooks(
        start=_signal_hook(signal),
        check=_python_hook(f"import pathlib; pathlib.Path({str(checked)!r}).touch()"),
    )
    _start_and_wait(hooks)
    # 確認用のフックは、起動時のフックと違って上限までに終わらせる
    set_waits(monkeypatch, {"preview.hook": float(HTTP_TIMEOUT_SEC)})
    return hooks, signal, checked


def _record_processes(monkeypatch: pytest.MonkeyPatch) -> list[subprocess.Popen[bytes]]:
    """run_hook が起動した子プロセスを、起動した順に記録する入れ物を返却する。"""
    processes: list[subprocess.Popen[bytes]] = []
    original = preview_hooks.run_hook

    def _run_hook(
        command: tuple[str, ...], port: int, name: str, path: str
    ) -> subprocess.Popen[bytes] | None:
        """本物のフックを起動し、子プロセスを記録する。"""
        process = original(command, port, name, path)
        assert process is not None
        processes.append(process)
        return process

    monkeypatch.setattr(preview_hooks, "run_hook", _run_hook)
    return processes


def _ensure_until_present(hooks: preview_hooks.PreviewHooks) -> str | tuple[int, str, str]:
    """起動時のフックのプロセスが終わるまで、登録の確認を繰り返す。"""
    deadline = time.monotonic() + HTTP_TIMEOUT_SEC
    result = _ensure(hooks)
    while result != "present" and time.monotonic() < deadline:
        time.sleep(0.02)
        result = _ensure(hooks)
    return result


def test_ensure_registered_when_start_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """上限まで終わらない起動時のフックが動いている間は 503 で、終われば確認する（異常系）。"""
    # 準備
    reports = _record_reports(monkeypatch)
    hooks, signal, checked = _run_start_until_timeout(monkeypatch, tmp_path)
    # 実行
    running = _ensure(hooks)
    checked_while_running = checked.exists()
    signal.touch()
    ended = _ensure_until_present(hooks)
    # 検証
    assert running[:2] == (503, "registration")
    assert checked_while_running is False
    assert ended == "present"
    assert reports == [("start", "timeout", "0")]


def test_ensure_registered_when_hold_expires(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """保持の上限を過ぎたら、フックが動いていても確認を再開する（正常系）。"""
    # 準備
    _record_reports(monkeypatch)
    processes = _record_processes(monkeypatch)
    hooks, signal, checked = _run_start_until_timeout(monkeypatch, tmp_path)
    monkeypatch.setattr(wait_limits, "START_HOOK_HOLD_RATIO", 0)
    # 実行
    result = _ensure(hooks)
    start_code = processes[0].poll()
    signal.touch()
    ended_code = processes[0].wait(timeout=HTTP_TIMEOUT_SEC)
    # 検証（起動時のフックは止められず、合図の後に自分で終わる）
    assert result == "present"
    assert checked.exists() is True
    assert start_code is None
    assert ended_code == 0


@pytest.mark.parametrize(
    ("served", "called"),
    [
        pytest.param([False], [], id="before_check"),
        pytest.param([True, False], ["check"], id="before_start"),
    ],
)
def test_ensure_registered_when_not_served(
    monkeypatch: pytest.MonkeyPatch, served: list[bool], called: list[str]
) -> None:
    """配るのをやめていれば呼び直さない（異常系）。"""
    # 準備
    fake = _install(monkeypatch, start=[0], check=[3])
    answers = iter(served)

    def _target_of() -> preview_hooks.HookTarget | None:
        """順に、配っていれば対象を、配っていなければ None を返却する。"""
        return _hook_target() if next(answers) else None

    # 実行・検証
    with pytest.raises(ApiError, match="ワークスペースを配っていません") as raised:
        _hooks().ensure_registered(WORKSPACE_A, _target_of)
    assert (raised.value.status, raised.value.stage) == (404, "workspace")
    assert fake.names() == called


class _Ensured:
    """見回りが確認したワークスペースの ID を記録し、A で error を送出する。"""

    def __init__(self, error: Exception | None = None) -> None:
        """A で送出する例外を受け取る。"""
        self.error = error
        self.ids: list[str] = []
        self.twice = threading.Event()

    def __call__(self, workspace_id: str) -> None:
        """ID を記録し、B が 2 回確認されたら合図を立てる。"""
        self.ids.append(workspace_id)
        if self.ids.count(WORKSPACE_B) >= 2:
            self.twice.set()
        if workspace_id == WORKSPACE_A and self.error is not None:
            raise self.error


def _watch_until_twice(
    monkeypatch: pytest.MonkeyPatch, ensured: _Ensured, *, value: str = "0.01", default: float = 3600.0
) -> threading.Thread:
    """短い間隔で見回り、B が 2 回確認されたら止めて、終わったスレッドを返却する。"""
    set_defaults(monkeypatch, watch_intervals={"MINDSTELLA_REGISTRATION_WATCH_INTERVAL": default})
    monkeypatch.setenv("MINDSTELLA_REGISTRATION_WATCH_INTERVAL", value)
    stop = threading.Event()
    thread = preview_hooks.start_registration_watch(
        lambda: [WORKSPACE_A, WORKSPACE_B], ensured, stop
    )
    ensured.twice.wait(timeout=HTTP_TIMEOUT_SEC)
    stop.set()
    thread.join(timeout=HTTP_TIMEOUT_SEC)
    return thread


@pytest.mark.parametrize(
    ("value", "default"),
    [pytest.param("0.01", 3600.0, id="environ"), pytest.param("", 0.01, id="default")],
)
def test_start_registration_watch(monkeypatch: pytest.MonkeyPatch, value: str, default: float) -> None:
    """間隔ごとに全てのワークスペースを確認し、stop で終わる（正常系）。"""
    # 準備
    ensured = _Ensured()
    # 実行
    thread = _watch_until_twice(monkeypatch, ensured, value=value, default=default)
    # 検証
    assert thread.daemon is True
    assert thread.is_alive() is False
    assert ensured.ids[:4] == [WORKSPACE_A, WORKSPACE_B, WORKSPACE_A, WORKSPACE_B]


@pytest.mark.parametrize(
    ("error", "logged"),
    [
        pytest.param(ApiError(503, "registration", "動いています"), False, id="api_error"),
        pytest.param(RuntimeError("想定していない失敗"), True, id="unexpected"),
    ],
)
def test_start_registration_watch_when_ensure_fails(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    *,
    logged: bool,
) -> None:
    """1 つのワークスペースの失敗で見回りを止めない（異常系）。"""
    # 準備
    ensured = _Ensured(error)
    # 実行
    _watch_until_twice(monkeypatch, ensured)
    # 検証
    assert ensured.ids.count(WORKSPACE_B) >= 2
    assert (_event_count(caplog, "mindstella.preview.registration_watch_failed") > 0) is logged
