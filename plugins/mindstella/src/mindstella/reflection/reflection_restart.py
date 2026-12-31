"""マージした変更を常駐サーバーへ有効にする反映作業のスクリプトが使用する、プラグインの更新から切り戻しまでの共通処理。

反映作業のスクリプトは、自分があるリポジトリの `plugins/mindstella/src` を `sys.path` の先頭に追加してから、
`from mindstella.reflection import reflection_restart` で読み込む。

    work = reflection_restart.ReflectionWork(pr_number=1, name="常駐サーバーの再起動", folder=Path(__file__).parent, ...)
    sys.exit(reflection_restart.restart(work, sys.argv[1:]))
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import random
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, TypeGuard, cast

from mindstella.launch import ensure_server
from mindstella.launch.launch import PLUGIN_ID
from mindstella.shared.ports import MINDSTELLA_DEFAULT_PORT

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

# 更新と再起動に使用するプラグインの登録の範囲（ユニットは user の範囲のフォルダを起動する）
PLUGIN_SCOPE = "user"

# 1 回の実行で、全てのコマンドと確認の待ちに使用する合計の秒数（スクリプトを起動する側の上限の 300 秒から、余裕として 200 秒の 50% を引いた値）
# 300 秒は AI Monitor のフェーズが定める値で、このリポジトリでは延長できない
# 実測は、マーケットプレイスの更新 7.2 秒・プラグインの更新 0.56 秒・一覧 0.80 秒・取得 1.94 秒（2026-12-24）、再起動 5.36 秒と起動 3.02 秒の最大で、合計は 200 秒に収まる
# 再起動の途中で打ち切った場合も、停止と起動は systemd が続ける
TOTAL_TIMEOUT_SEC = 200.0

# 応答を待つ間に状態を取得する間隔の秒数
POLL_SEC = 2.0

# 通信するコマンド（マーケットプレイスの更新と `git fetch`）を、再試行を含めて実行する回数
RETRY_ATTEMPTS = 3

# 再試行の間隔の基準の秒数（2 倍ずつ増やし、0〜50% のジッターを加える）
RETRY_BASE_SEC = 2.0

# 再起動の前後で値を比べないユニットの環境変数（起動のたびに値が変わる）
IGNORED_ENV_NAMES = ("MINDSTELLA_LOG_FILE", "PATH")

# 再試行の間隔に加えるジッターの上限の割合
_RETRY_JITTER = 0.5

# 時間切れと、コマンドが無い場合の終了コード（シェルの timeout・コマンドが無い場合と同じ値）
_TIMEOUT_CODE = 124
_NOT_FOUND_CODE = 127

# プラグインを更新するコマンド
_MARKETPLACE_COMMAND = ["claude", "plugin", "marketplace", "update", PLUGIN_ID.partition("@")[2]]
_UPDATE_COMMAND = ["claude", "plugin", "update", PLUGIN_ID, "--scope", PLUGIN_SCOPE, "--yes"]

# 更新が必要な dry-run で、決まっていないフォルダの代わりに出す文字列
_UPDATED_FOLDER = "{更新後のフォルダ}"


class PluginUpdateError(Exception):
    """プラグインを更新できない（コマンドの失敗・時間切れ、更新しても変更を含まない・含むかを判定できない）。"""


class _StepError(Exception):
    """反映作業の手順の失敗。"""

    def __init__(self, step: str, detail: str) -> None:
        super().__init__(detail)
        self.step = step


@dataclass(frozen=True, slots=True, kw_only=True)
class ReflectionWork:
    """反映作業 1 件の識別と、ワークスペースの値を記録する・書き戻す・確認する処理。"""

    # 作業 PR の番号
    pr_number: int
    # 作業名（`index.yaml` のキー）
    name: str
    # 反映作業のスクリプトのフォルダ（変更を含む commit と、判定に使用するリポジトリを、このフォルダから求める）
    folder: Path
    # 再起動の前に記録する値（JSON にできる値）を返却する関数
    snapshot: Callable[[Path], object] | None
    # 記録した値を書き戻し、変えたファイルの名前を返却する関数
    restore: Callable[[Path, object], list[str]] | None
    # 再起動の後のワークスペースを確認し、満たさない理由（満たせば None）を返却する関数
    verify: Callable[[Path], str | None] | None
    # 反映の前でも実行できる読み取りを確認し、読み取れない理由（読み取れれば None）を返却する関数。反映の前後で変わる値は判定しない
    read_check: Callable[[Path], str | None] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class _Record:
    """再起動の前の状態の記録。"""

    plugin_root: Path
    installed: Path
    # 環境変数の名前と、値の SHA-256
    env: Mapping[str, object]
    # ワークスペースのフォルダと、記録した値
    workspaces: Mapping[str, object]


@dataclass(frozen=True, slots=True, kw_only=True)
class _Passed[T]:
    """判定を満たした結果。"""

    # 後の判定が使用する値
    value: T
    # 結果の行の括弧の中に出す、観測した値（無ければ括弧を出さない）
    note: str = ""


class _CheckReport:
    """依存しない判定を続ける手順の、判定ごとの結果の行の出力と、失敗の有無。"""

    def __init__(self) -> None:
        """失敗が無い状態で始める。"""
        self.has_failed: bool = False

    def check[T](self, step: str, judge: Callable[[], _Passed[T]]) -> _Passed[T] | None:
        """判定を実行し、ok か failed の行を直ちに出力する。例外は種類と内容を failed の行に入れ、None を返却する。"""
        try:
            passed = judge()
        except Exception as error:  # noqa: BLE001 - 残りの判定を続けるため、想定外の例外も失敗の結果にする
            self.fail(step, error)
            return None
        _print_result(step, "ok", passed.note)
        return passed

    def fail(self, step: str, error: Exception) -> None:
        """失敗を記録し、理由を持つ failed の行を直ちに出力する。"""
        self.has_failed = True
        _print_result(step, "failed", _describe_error(error))

    def skip(self, step: str, reason: str) -> None:
        """判定の対象が無いことを、skipped の行で直ちに出力する。"""
        _print_result(step, "skipped", reason)

    def miss(self, step: str, reason: str) -> None:
        """依存する判定が失敗したために実行しないことを、missing の行で直ちに出力する。"""
        _print_result(step, "missing", f"未実行: {reason}")


def probe(work: ReflectionWork) -> int:
    """常駐サーバーの状態・プラグイン・更新の要否・ユニットを、読み取るだけで確認する。"""
    return _run_checks(lambda report, deadline: _probe(work, report, deadline))


def restart(work: ReflectionWork, argv: Sequence[str]) -> int:
    """必要ならプラグインを更新し、変更を含むことを確認してから、常駐サーバーを再起動する。"""
    return _run(lambda deadline: _restart(work, argv, deadline))


def confirm(work: ReflectionWork) -> int:
    """変更を含むコードで動き、ユニットと環境変数が維持され、ワークスペースが条件を満たすことを確認する。"""
    return _run_checks(lambda report, deadline: _confirm(work, report, deadline))


def rollback(work: ReflectionWork) -> int:
    """記録した前のプラグインのフォルダで再起動し、記録した値をワークスペースへ書き戻す。"""
    return _run(lambda deadline: _rollback(work, deadline))


def find_installed_root(*, deadline: float) -> Path | None:
    """`claude plugin list --json` から、user の範囲の mindstella のフォルダを返却する。"""
    listed = run_command(["claude", "plugin", "list", "--json"], timeout=_remaining(deadline))
    if listed.returncode != 0:
        return None
    rows = cast("object", json.loads(listed.stdout))
    for row in rows if _is_list(rows) else []:
        # 範囲で選び、一覧の並びには依存しない
        if not _is_dict(row) or row.get("id") != PLUGIN_ID or row.get("scope") != PLUGIN_SCOPE:
            continue
        root = Path(str(row.get("installPath")))
        return root if root.is_dir() else None
    return None


def needs_update(work: ReflectionWork, root: Path, *, fetch: bool = False, deadline: float) -> bool:
    """プラグインのフォルダの commit が、反映作業の `index.yaml` を追加した commit を含まないかを返却する。"""
    index = work.folder.parent / "index.yaml"
    # squash マージの後の develop では、作業 PR のマージの commit になる
    added = ensure_server.run_git(
        ["log", "-1", "--diff-filter=A", "--format=%H", "HEAD", "--", str(index)], work.folder
    ).stdout.strip()
    # commit していない: 含むプラグインは無い
    if not added:
        return True
    try:
        return not ensure_server.is_contained(added, root.name, work.folder)
    except ensure_server.CommitCheckError:
        # フォルダの commit がローカルに無い: 取得しないなら、更新が必要とみなす
        if not fetch:
            return True
    run_command(
        ["git", "-C", str(work.folder), "fetch", "origin", "develop"],
        timeout=_remaining(deadline),
        attempts=RETRY_ATTEMPTS,
    )
    return not ensure_server.is_contained(added, root.name, work.folder)


def update_plugin(work: ReflectionWork, *, deadline: float) -> Path:
    """マーケットプレイスとプラグインを順に更新し、変更を含むことを確認したフォルダを返却する。"""
    _run_update(_MARKETPLACE_COMMAND, timeout=_remaining(deadline), attempts=RETRY_ATTEMPTS)
    _run_update(_UPDATE_COMMAND, timeout=_remaining(deadline))
    root = find_installed_root(deadline=deadline)
    if root is None:
        msg = f"更新した後の {PLUGIN_SCOPE} の範囲に、{PLUGIN_ID} のフォルダがありません"
        raise PluginUpdateError(msg)
    try:
        outdated = needs_update(work, root, fetch=True, deadline=deadline)
    except ensure_server.CommitCheckError as error:
        msg = f"更新した後のプラグイン {root.name} が変更を含むかを判定できません: {error}"
        raise PluginUpdateError(msg) from error
    if outdated:
        msg = f"更新した後のプラグイン {root.name} が変更を含みません"
        raise PluginUpdateError(msg)
    return root


def run_command(
    args: Sequence[str],
    *,
    timeout: float,
    environ: Mapping[str, str] | None = None,
    attempts: int = 1,
) -> subprocess.CompletedProcess[str]:
    """コマンドを実行し、終了コードと出力を返却する。時間切れとコマンドが無い場合は、失敗の結果にする。

    `attempts` が 2 以上なら、0 以外で終わった場合に間隔を空けて再試行する。`timeout` は、間隔を含む合計の上限にする。
    """
    deadline = time.monotonic() + timeout
    wait = RETRY_BASE_SEC
    for remaining in range(attempts - 1, -1, -1):
        try:
            done = subprocess.run(
                list(args),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=False,
                timeout=max(deadline - time.monotonic(), 0),
                env=None if environ is None else dict(environ),
            )
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(args, _TIMEOUT_CODE, "", f"時間切れ: 全体の上限の {TOTAL_TIMEOUT_SEC:g} 秒までに終わりません（残り {timeout:.1f} 秒で実行）")
        except OSError as error:
            return subprocess.CompletedProcess(args, _NOT_FOUND_CODE, "", str(error))
        pause = wait * (1 + random.uniform(0, _RETRY_JITTER))
        # 終わった・回数を使い切った・待つと上限を超える: この結果にする
        if done.returncode == 0 or remaining == 0 or time.monotonic() + pause >= deadline:
            return done
        time.sleep(pause)
        wait *= 2
    msg = f"attempts は 1 以上にしてください: {attempts}"
    raise ValueError(msg)


def _remaining(deadline: float) -> float:
    """待ちを打ち切る時刻までの残りの秒数を返却する。"""
    return max(deadline - time.monotonic(), 0.0)


def _run(step: Callable[[float], None]) -> int:
    """待ちを打ち切る時刻を決めて手順を実行し、失敗したら手順の名前と理由を出力して 1 を返却する。"""
    try:
        step(time.monotonic() + TOTAL_TIMEOUT_SEC)
    except _StepError as error:
        print(f"{error.step}: failed")
        print(error, file=sys.stderr)
        return 1
    return 0


def _run_checks(checks: Callable[[_CheckReport, float], None]) -> int:
    """依存しない判定を続ける手順を最後まで実行し、failed が 1 つでもあれば 1、無ければ 0 を返却する。"""
    report = _CheckReport()
    checks(report, time.monotonic() + TOTAL_TIMEOUT_SEC)
    return 1 if report.has_failed else 0


def _require_port(unit: ensure_server.UnitSettings | None) -> int:
    """ユニットの待ち受けのポートを返却する。整数でなければ、値を含めない理由で失敗にする。"""
    configured = None if unit is None else unit.env.get("MINDSTELLA_PORT")
    try:
        return int(configured or MINDSTELLA_DEFAULT_PORT)
    except ValueError:
        msg = "ユニットの設定"
        # 例外の文は環境変数の値を含むため、出力しない
        raise _StepError(msg, "MINDSTELLA_PORT が整数ではありません") from None


def _check_readable(read_check: Callable[[Path], str | None], workspaces: Sequence[Path]) -> _Passed[None]:
    """反映の前でも実行できる読み取りを、待たずに全てのワークスペースで 1 回確認する。"""
    found = [one for one in workspaces if one.is_dir()]
    if unread := _unmet_workspaces(read_check, found):
        msg = "ワークスペースの読み取り"
        raise _StepError(msg, _join_reasons(unread))
    return _Passed(value=None, note=f"{len(found)} 件")


def _print_result(step: str, result: str, note: str = "") -> None:
    """結果の行を直ちに出力する。2 行目からの理由は字下げし、ほかの判定の行と区別する。"""
    detail = f"（{note}）" if note else ""
    print(f"{step}: {result}{detail}".replace("\n", "\n  "), flush=True)


def _describe_error(error: Exception) -> str:
    """失敗の理由を返却する。手順の失敗でなければ、例外の種類を加える。"""
    return str(error) if isinstance(error, _StepError) else f"{type(error).__name__}: {error}"


def _check_unit(report: _CheckReport, *, quiet: bool = False) -> _Passed[ensure_server.UnitSettings | None] | None:
    """ユニットの設定を読み込む。ファイルが無ければ、失敗を出力して値を None にし、読み込めなければ None を返却する。`quiet` なら ok の行を出力しない。"""
    step = "ユニットの設定"
    try:
        unit = _find_unit()
    except Exception as error:  # noqa: BLE001 - 文字として読み込めない場合を含め、残りの判定を続ける
        report.fail(step, error)
        return None
    if unit is None:
        report.fail(step, _StepError(step, f"{ensure_server.unit_path(os.environ)} がありません"))
    elif not quiet:
        report.check(step, lambda: _Passed(value=unit))
    return _Passed(value=unit)


def _probe(work: ReflectionWork, report: _CheckReport, deadline: float) -> None:
    """疎通確認の手順。"""
    loaded = _check_unit(report)
    step = "常駐サーバーの状態"
    if loaded is None:
        report.miss(step, "ユニットの設定を読み込めないため、ポートが分からない")
    else:
        report.check(step, lambda: _judge_status(loaded.value))
    installed = report.check("インストールしたプラグイン", lambda: _judge_installed(deadline))
    step = "変更を含むプラグイン"
    if installed is None:
        report.miss(step, "インストールしたプラグインが分からないため")
        return
    outdated = report.check(step, lambda: _judge_update(work, installed.value, deadline))
    if outdated is not None and outdated.value:
        _print_update_commands()


def _judge_status(unit: ensure_server.UnitSettings | None) -> _Passed[None]:
    """常駐サーバーの状態を取得できることを確認する。"""
    status = _read_status(unit)
    return _Passed(value=None, note="待ち受けていない" if status is None else "待ち受けている")


def _judge_installed(deadline: float) -> _Passed[Path]:
    """インストールしたプラグインのフォルダを確認する。"""
    installed = _require_installed_root(deadline)
    return _Passed(value=installed, note=installed.name)


def _judge_update(work: ReflectionWork, installed: Path, deadline: float) -> _Passed[bool]:
    """インストールしたプラグインの更新の要否を確認する。"""
    outdated = needs_update(work, installed, deadline=deadline)
    return _Passed(value=outdated, note="更新が必要。実行が次のコマンドで更新する" if outdated else "更新は不要")


def _restart(work: ReflectionWork, argv: Sequence[str], deadline: float) -> None:
    """更新と再起動の手順。"""
    if list(argv) not in ([], ["--dry-run"]):
        msg = "前提確認"
        raise _StepError(msg, f"受け付けない引数です: {' '.join(argv)}")
    dry_run = bool(argv)
    installed = _require_installed_root(deadline)
    unit = _require_unit(_find_unit())
    print(f"前提確認: ok（インストールしたプラグイン {installed.name}）")

    # 更新が必要な dry-run では、更新後のフォルダが決まらない
    updated = _plan_update(work, installed, dry_run=dry_run, deadline=deadline)
    environ = _bind_restart_environ(unit)
    status = _read_status(unit)
    record = _read_record(work)
    previous = _previous_root(status, record)
    listening = status is not None
    if updated is not None and listening and previous == updated:
        # 変更を含むコードで待ち受け、ユニットも同じフォルダを指している: 何もしない
        if unit.server_root == updated:
            print("常駐サーバーの再起動: skipped")
            return
        _require_same_env(unit, record)
    workspaces = {} if status is None else _snapshot(work, _served_workspaces(status))
    command = [f"{_UPDATED_FOLDER if updated is None else updated}/bin/mindstella", "server", "restart"]
    if updated is None or dry_run:
        print(f"実行するコマンド: {' '.join(command)}")
        print("常駐サーバーの再起動: changed")
        return

    # 待ち受けていない・ユニットのみが異なる: 前の実行の記録を維持し、切り戻し先を更新後のフォルダに変えない
    if record is not None and (not listening or previous == updated):
        print(f"前の状態の記録: skipped（{_record_file(work)}）")
    else:
        made = _Record(plugin_root=previous, installed=updated, env=_env_hashes(unit), workspaces=workspaces)
        _write_record(work, made)
        print(f"前の状態の記録: changed（{_record_file(work)}）")
    _run_restart("常駐サーバーの再起動", command, environ, deadline)


def _confirm(work: ReflectionWork, report: _CheckReport, deadline: float) -> None:
    """確認の手順。"""
    loaded = _check_unit(report, quiet=True)
    unit = None if loaded is None else loaded.value
    record = _check_env(work, report, unit)

    step = "待ち受け"
    listening: _Passed[dict[str, object]] | None = None
    if loaded is None:
        report.miss(step, "ユニットの設定を読み込めないため、ポートが分からない")
    else:
        # ユニットが無ければ、常駐サーバーは起動しない: 待たずに 1 回のみ確認する
        limit = deadline if unit is not None else time.monotonic()
        listening = report.check(step, lambda: _Passed(value=_wait_status(unit, limit)))
    status = None if listening is None else listening.value
    running = None if status is None else Path(str(status.get("plugin_root")))

    step = "ユニットが起動するプラグイン"
    if unit is None:
        report.miss(step, "ユニットの設定が無いため")
    elif running is None:
        report.miss(step, "常駐サーバーの状態を取得できないため")
    else:
        report.check(step, lambda: _judge_unit_root(unit, running))

    step = "動いているコード"
    code: _Passed[None] | None = None
    if running is None:
        report.miss(step, "常駐サーバーの状態を取得できないため")
    else:
        code = report.check(step, lambda: _judge_running(work, running, deadline))

    if record is not None:
        workspaces = [Path(name) for name in record.workspaces]
    else:
        workspaces = None if status is None else _served_workspaces(status)
    _check_workspaces(work, report, workspaces, deadline, is_reflected=code is not None)


def _check_env(
    work: ReflectionWork, report: _CheckReport, unit: ensure_server.UnitSettings | None
) -> _Record | None:
    """前の状態の記録を読み込み、ユニットの環境変数と比べて、記録を返却する。無いか、読み込めなければ None。"""
    step = "ユニットの環境変数"
    try:
        record = _read_record(work)
    except Exception as error:  # noqa: BLE001 - 記録が壊れていても、残りの判定を続ける
        report.fail("前の状態の記録", error)
        report.miss(step, "前の状態の記録を読み込めないため")
        return None
    if unit is None:
        report.miss(step, "ユニットの設定が無いため")
    elif record is None:
        report.skip(step, "この作業は再起動していないため、比べる記録が無い")
    else:
        report.check(step, lambda: _judge_env(unit, record))
    return record


def _judge_env(unit: ensure_server.UnitSettings, record: _Record) -> _Passed[None]:
    """ユニットの環境変数が、再起動の前と同じことを確認する。"""
    _require_same_env(unit, record)
    return _Passed(value=None)


def _judge_unit_root(unit: ensure_server.UnitSettings, running: Path) -> _Passed[None]:
    """ユニットが、動いているプラグインを起動することを確認する。"""
    if unit.server_root != running:
        msg = "ユニットが起動するプラグイン"
        raise _StepError(msg, f"ユニットは {unit.server_root}、動いているのは {running}")
    return _Passed(value=None)


def _judge_running(work: ReflectionWork, running: Path, deadline: float) -> _Passed[None]:
    """動いているコードが、変更を含むことを確認する。"""
    msg = "動いているコード"
    try:
        outdated = needs_update(work, running, fetch=True, deadline=deadline)
    except ensure_server.CommitCheckError as error:
        raise _StepError(msg, f"{running.name} が変更を含むかを判定できません: {error}") from error
    if outdated:
        raise _StepError(msg, f"{running} が変更を含みません")
    return _Passed(value=None, note=running.name)


def _check_workspaces(
    work: ReflectionWork,
    report: _CheckReport,
    workspaces: Sequence[Path] | None,
    deadline: float,
    *,
    is_reflected: bool,
) -> None:
    """反映の前でも実行できる読み取りと、反映の後のワークスペースを確認する。対象が分からなければ `workspaces` を None にする。"""
    read_check, verify = work.read_check, work.verify
    unknown = "常駐サーバーの状態と前の状態の記録が無く、対象のワークスペースが分からないため"
    if read_check is not None:
        step = "ワークスペースの読み取り"
        if workspaces is None:
            report.miss(step, unknown)
        else:
            report.check(step, lambda: _check_readable(read_check, workspaces))
    if verify is not None:
        step = "ワークスペースの確認"
        if workspaces is None:
            report.miss(step, unknown)
        elif not is_reflected:
            report.miss(step, "変更を含むコードで動いていないため")
        else:
            report.check(step, lambda: _verify(verify, workspaces, deadline))


def _rollback(work: ReflectionWork, deadline: float) -> None:
    """切り戻しの手順。"""
    record = _read_record(work)
    if record is None:
        msg = "前提確認"
        raise _StepError(msg, f"前の状態の記録 {_record_file(work)} がありません")
    unit = _require_unit(_find_unit())
    print("前提確認: ok")
    status = _read_status(unit)
    if status is not None and status.get("plugin_root") == str(record.plugin_root):
        print("常駐サーバーの切り戻し: skipped")
    else:
        command = [f"{record.installed}/bin/mindstella", "server", "restart", "--plugin-dir", str(record.plugin_root)]
        _run_restart("常駐サーバーの切り戻し", command, _bind_restart_environ(unit), deadline)
        restarted = _wait_status(unit, deadline).get("plugin_root")
        if restarted != str(record.plugin_root):
            msg = "待ち受け"
            raise _StepError(msg, f"{record.plugin_root} でなく {restarted} で待ち受けています")
    if work.restore is not None:
        _restore(work.restore, record.workspaces)


def _plan_update(work: ReflectionWork, installed: Path, *, dry_run: bool, deadline: float) -> Path | None:
    """必要ならプラグインを更新し、使用するフォルダを返却する。更新が必要な dry-run では、更新せずに None を返却する。"""
    if not needs_update(work, installed, deadline=deadline):
        print("プラグインの更新: skipped")
        return installed
    _print_update_commands()
    if dry_run:
        print("プラグインの更新: changed")
        return None
    try:
        updated = update_plugin(work, deadline=deadline)
    except PluginUpdateError as error:
        msg = "プラグインの更新"
        raise _StepError(msg, str(error)) from error
    print(f"プラグインの更新: changed（{installed.name} → {updated.name}）")
    return updated


def _bind_restart_environ(unit: ensure_server.UnitSettings) -> dict[str, str]:
    """`restart_environ` へ指定する引数を束縛できることを確認してから、再起動に使用する環境変数を作る。"""
    try:
        inspect.signature(ensure_server.restart_environ).bind(unit, os.environ)
    except TypeError as error:
        msg = "restart_environ の引数"
        raise _StepError(msg, str(error)) from error
    print("restart_environ の引数: ok")
    return ensure_server.restart_environ(unit, os.environ)


def _previous_root(status: dict[str, object] | None, record: _Record | None) -> Path:
    """切り戻しで起動する、前のプラグインのフォルダを返却する。"""
    # 前のバージョンのフォルダは、`claude plugin update` の後もキャッシュに残るため、切り戻しで起動できる（2026-12-24 に端末のキャッシュで確認）
    if status is not None:
        previous = Path(str(status.get("plugin_root")))
    elif record is not None:
        # 前の実行が、停止した後に失敗した
        previous = record.plugin_root
    else:
        msg = "前のプラグイン"
        raise _StepError(
            msg,
            "常駐サーバーが待ち受けておらず、前の実行の記録もありません。前のプラグインの mindstella server restart で起動してから実行してください",
        )
    if missing := ensure_server.missing_plugin_files(previous):
        msg = "前のプラグイン"
        raise _StepError(msg, f"{previous} に {', '.join(missing)} が無く、切り戻しで起動できません")
    return previous


def _run_update(command: Sequence[str], *, timeout: float, attempts: int = 1) -> None:
    """更新のコマンドを実行し、失敗したら PluginUpdateError を送出する。"""
    done = run_command(command, timeout=timeout, attempts=attempts)
    if done.returncode != 0:
        raise PluginUpdateError(_failure_of(command, done))


def _run_restart(step: str, command: Sequence[str], environ: Mapping[str, str], deadline: float) -> None:
    """再起動のコマンドを、ユニットの環境変数を維持して実行する。"""
    done = run_command(command, timeout=_remaining(deadline), environ=environ)
    print(done.stdout, end="")
    if done.returncode != 0:
        raise _StepError(step, _failure_of(command, done))
    print(f"{step}: changed")


def _failure_of(command: Sequence[str], done: subprocess.CompletedProcess[str]) -> str:
    """失敗したコマンドの説明。"""
    return f"{' '.join(command)}: 終了コード {done.returncode}\n{done.stderr.strip()}"


def _print_update_commands() -> None:
    """プラグインを更新するコマンドを出力する。"""
    for command in (_MARKETPLACE_COMMAND, _UPDATE_COMMAND):
        print(f"  {' '.join(command)}", flush=True)


def _find_unit() -> ensure_server.UnitSettings | None:
    """ユニットの設定を返却する。無ければ None。"""
    try:
        return ensure_server.read_unit(os.environ)
    except ensure_server.ServerFileError as error:
        msg = "ユニットの設定"
        raise _StepError(msg, str(error)) from error


def _require_unit(unit: ensure_server.UnitSettings | None) -> ensure_server.UnitSettings:
    """ユニットの設定が無ければ失敗にする。"""
    if unit is None:
        msg = "ユニットの設定"
        raise _StepError(msg, f"{ensure_server.unit_path(os.environ)} がありません")
    return unit


def _require_installed_root(deadline: float) -> Path:
    """user の範囲のプラグインのフォルダを返却する。無ければ失敗にする。"""
    root = find_installed_root(deadline=deadline)
    if root is None:
        msg = "インストールしたプラグイン"
        raise _StepError(msg, f"{PLUGIN_SCOPE} の範囲に {PLUGIN_ID} のフォルダが見つかりません")
    return root


def _read_status(unit: ensure_server.UnitSettings | None) -> dict[str, object] | None:
    """常駐サーバーの状態を返却する。待ち受けていなければ None。"""
    port = _require_port(unit)
    status = ensure_server.fetch_status(port)
    if isinstance(status, str):
        msg = "常駐サーバーの状態"
        raise _StepError(msg, f"ポート {port} で、mindstella でないプロセスが待ち受けています")
    return status


def _wait_status(unit: ensure_server.UnitSettings | None, deadline: float) -> dict[str, object]:
    """常駐サーバーが応答するまで 全体の期限まで待ち、状態を返却する。"""
    while (status := _read_status(unit)) is None:
        if time.monotonic() >= deadline:
            msg = "待ち受け"
            raise _StepError(msg, f"全体の上限の {TOTAL_TIMEOUT_SEC:g} 秒までに応答しません")
        time.sleep(POLL_SEC)
    return status


def _served_workspaces(status: dict[str, object]) -> list[Path]:
    """常駐サーバーの状態から、配信中のワークスペースのフォルダを返却する。"""
    previews = status.get("previews")
    return [Path(str(one["workspace"])) for one in (previews if _is_list(previews) else []) if _is_dict(one)]


def _snapshot(work: ReflectionWork, workspaces: Sequence[Path]) -> dict[str, object]:
    """ワークスペースごとに記録する値を取得し、件数と所要時間を出力する。"""
    if work.snapshot is None:
        return {str(workspace): None for workspace in workspaces}
    started = time.monotonic()
    kept: dict[str, object] = {}
    for workspace in workspaces:
        try:
            kept[str(workspace)] = work.snapshot(workspace)
        except Exception as error:
            msg = "ワークスペースの値の取得"
            raise _StepError(msg, f"{workspace}: {error}") from error
    print(f"ワークスペースの値の取得: ok（{len(kept)} 件、{time.monotonic() - started:.2f} 秒）")
    return kept


def _verify(
    verify: Callable[[Path], str | None], workspaces: Sequence[Path], deadline: float
) -> _Passed[None]:
    """全てのワークスペースが条件を満たすまで、全体の期限まで確認する。"""
    # 起動時の移し替えは待ち受けの後も続くため、満たすまで確認し直す
    while unmet := _unmet_workspaces(verify, workspaces):
        if time.monotonic() >= deadline:
            msg = "ワークスペースの確認"
            raise _StepError(
                msg, f"全体の上限の {TOTAL_TIMEOUT_SEC:g} 秒までに満たしません\n{_join_reasons(unmet)}"
            )
        time.sleep(POLL_SEC)
    return _Passed(value=None, note=f"{len(workspaces)} 件")


def _unmet_workspaces(
    judge: Callable[[Path], str | None], workspaces: Sequence[Path]
) -> list[tuple[Path, str]]:
    """条件を満たさないワークスペースと、理由を返却する。"""
    return [(one, reason) for one in workspaces if (reason := _unmet_reason(judge, one)) is not None]


def _join_reasons(unmet: Sequence[tuple[Path, str]]) -> str:
    """ワークスペースごとの理由を、1 行ずつ並べる。"""
    return "\n".join(f"{one}: {reason}" for one, reason in unmet)


def _unmet_reason(verify: Callable[[Path], str | None], workspace: Path) -> str | None:
    """ワークスペースが条件を満たさない理由を返却する。無くなったワークスペースは満たすものとして飛ばす。"""
    if not workspace.is_dir():
        return None
    try:
        return verify(workspace)
    except Exception as error:  # noqa: BLE001 - 作業に固有の処理の例外は種類が決まらない
        # 移し替えの途中の読み取りの失敗を含むため、満たさない理由にして確認し直す
        return _describe_error(error)


def _restore(restore: Callable[[Path, object], list[str]], workspaces: Mapping[str, object]) -> None:
    """記録した値をワークスペースへ書き戻す。"""
    for name, kept in workspaces.items():
        workspace = Path(name)
        step = f"ワークスペースの書き戻し（{workspace.name}）"
        # 再起動の後に削除された
        if not workspace.is_dir():
            print(f"{step}: skipped（フォルダがありません）")
            continue
        try:
            changed = restore(workspace, kept)
        except Exception as error:
            raise _StepError(step, f"{workspace}: {error}") from error
        print(f"{step}: {f'changed（{", ".join(changed)}）' if changed else 'skipped'}")


def _env_hashes(unit: ensure_server.UnitSettings) -> dict[str, object]:
    """比べる環境変数の名前と、値の SHA-256 を返却する（値は記録しない）。"""
    return {
        name: hashlib.sha256(value.encode("utf-8")).hexdigest()
        for name, value in sorted(unit.env.items())
        if name not in IGNORED_ENV_NAMES
    }


def _require_same_env(unit: ensure_server.UnitSettings, record: _Record | None) -> None:
    """ユニットの環境変数が、再起動の前の記録と同じことを確認する（異なる名前だけを示す）。"""
    if record is None:
        msg = "ユニットの環境変数"
        raise _StepError(msg, "ユニットが別のプラグインを指しており、書き換えられる前と比べる記録がありません")
    now = _env_hashes(unit)
    if changed := sorted(name for name in {*record.env, *now} if record.env.get(name) != now.get(name)):
        msg = "ユニットの環境変数"
        raise _StepError(msg, f"再起動の前と異なります: {', '.join(changed)}")


def _record_file(work: ReflectionWork) -> Path:
    """前の状態の記録のファイルの場所。"""
    base = os.environ.get("XDG_STATE_HOME") or ""
    root = Path(base) if base else Path.home() / ".local" / "state"
    return root / "mindstella" / "reflection" / f"pr{work.pr_number}-{work.name}.json"


def _read_record(work: ReflectionWork) -> _Record | None:
    """前の状態の記録を返却する。無ければ None。"""
    path = _record_file(work)
    if not path.is_file():
        return None
    data = cast("object", json.loads(path.read_text(encoding="utf-8")))
    env, workspaces = (data.get("env"), data.get("workspaces")) if _is_dict(data) else (None, None)
    if not _is_dict(data) or not _is_dict(env) or not _is_dict(workspaces):
        msg = "前の状態の記録"
        raise _StepError(msg, f"{path} を記録として読み込めません")
    return _Record(
        plugin_root=Path(str(data.get("plugin_root"))),
        installed=Path(str(data.get("installed"))),
        env=env,
        workspaces=workspaces,
    )


def _write_record(work: ReflectionWork, record: _Record) -> None:
    """前の状態の記録を書き込む。"""
    path = _record_file(work)
    data = {
        "plugin_root": str(record.plugin_root),
        "installed": str(record.installed),
        "env": dict(record.env),
        "workspaces": dict(record.workspaces),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _is_dict(value: object) -> TypeGuard[dict[str, object]]:
    """値が辞書か。"""
    return isinstance(value, dict)


def _is_list(value: object) -> TypeGuard[list[object]]:
    """値がリストか。"""
    return isinstance(value, list)
