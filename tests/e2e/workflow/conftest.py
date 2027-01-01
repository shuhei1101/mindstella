"""workflow の E2E テストが共有する fixture。検証用のブランチを push し、gh で workflow の実行を操作して結果を取得する。"""

from __future__ import annotations

import hashlib
import json
import random
import re
import shutil
import subprocess
import time
import uuid
import warnings
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from workflow_run_types import JobResult, RunResult, StepResult

from json_values import as_dict, as_dicts, as_str

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from workflow_run_types import (
        ArtifactLister,
        BranchFactory,
        BranchUpdater,
        CacheKeyReader,
        CacheLister,
        LogReader,
        Mutation,
        PushRunFinder,
        RunCanceller,
        RunRerunner,
        RunWaiter,
        StepLogReader,
        StepWaiter,
        WorkflowDispatcher,
    )

PROJECT_ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = "test.yml"
ARTIFACT = "test-log"
LOG_FILE = "test.log"
BRANCH_PREFIX = "test-workflow/"

# キャッシュのキーのハッシュを求めるファイル（workflow の hashFiles の引数の順）
KEY_FILES = (".github/workflows/test.yml", "requirements-dev.txt", "package-lock.json")
CACHE_KEY_PREFIX = "test-deps-Linux-"
# uv のキャッシュのキーの始まり。全体は astral-sh/setup-uv が作成する
UV_CACHE_KEY_PREFIX = "setup-uv-"

# git・gh の 1 回の操作を待つ上限の秒数。同じ操作を行う rule-inject の workflow のテストでの最長の実測（gh run download の 6.87 秒）の
# 10 倍と、ネットワークの応答を待つ下限値（60 秒）の長い方を、2 分に切り上げた値
COMMAND_TIMEOUT_SEC = 120
# 読み取りの操作を試す回数の上限。全て時間切れになっても約 6 分で終わり、テスト 1 件の上限に収まる
READ_TRIES = 3
# 起動した実行と再実行を参照できるまで試す回数（1 秒間隔）。claude-balancer の workflow のテストでの実測（約 0.7 秒）の 10 倍と、
# 条件の成立を待つ下限値（10 秒）の長い方
VISIBLE_TRIES = 10
# push で起動した実行が一覧に現れるまで試す回数（1 秒間隔）。claude-balancer の workflow のテストでの実測（約 3 秒）の 10 倍
PUSH_RUN_TRIES = 30
# 実行の状態を確認する間隔の秒数。GitHub の API の利用上限を全リポジトリで共有するため、30 秒より短くしない
POLL_SEC = 30

RUN_URL = re.compile(r"https://\S+/actions/runs/(\d+)")


def _describe_failure(result: subprocess.CompletedProcess[str]) -> str:
    """0 以外で終わったコマンドの、終了コードと標準エラーの説明を返却する。"""
    command = " ".join(cast("list[str]", result.args))
    return f"{command} が終了コード {result.returncode} で終わりました: {result.stderr}"


def _check(result: subprocess.CompletedProcess[str]) -> subprocess.CompletedProcess[str]:
    """コマンドが 0 以外で終わった場合に、標準エラーを出してテストを失敗にする。"""
    if result.returncode != 0:
        pytest.fail(_describe_failure(result))
    return result


def _run(
    args: list[str], cwd: Path = PROJECT_ROOT, *, timeout: int | None = COMMAND_TIMEOUT_SEC, check: bool = True
) -> subprocess.CompletedProcess[str]:
    """コマンドを終わるまで待つ。timeout が None なら、テスト 1 件の上限まで待つ。check が真なら、0 以外で終わった場合にテストを失敗にする。"""
    result = subprocess.run(
        args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=timeout, check=False
    )
    return _check(result) if check else result


def _retry(operation: Callable[[], subprocess.CompletedProcess[str]]) -> subprocess.CompletedProcess[str]:
    """読み取りの操作が失敗した場合に、間隔を空けて再試行する。最後の結果を返却し、最後の時間切れは送出する。"""
    for attempt in range(1, READ_TRIES):
        # gh は、接続の時間切れなどの通信の失敗を 0 以外の終了コードで返却する
        try:
            result = operation()
        except subprocess.TimeoutExpired as error:
            failure = str(error)
        else:
            if result.returncode == 0:
                return result
            failure = _describe_failure(result)
        # 再試行で回復した場合も、失敗の原因を pytest の警告の一覧に残す
        warnings.warn(f"{attempt}/{READ_TRIES} 回目が失敗したため再試行します: {failure}", stacklevel=2)
        # 間隔を試すごとに 2 倍にし、同時に実行したテストの再試行が重ならないようにばらつかせる
        jitter = random.uniform(0.5, 1.5)  # noqa: S311 - 間隔のばらつきのみに使用する
        time.sleep((1 << (attempt - 1)) * jitter)
    return operation()


def _read(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    """外部から読み取るのみのコマンドを、失敗した場合に再試行して実行する。繰り返すと結果が変わる操作には使用しない。"""
    result = _retry(lambda: _run(args, check=False))
    return _check(result) if check else result


def _view(run_id: str) -> RunResult:
    """実行の今の状態を取得する。"""
    result = _read(["gh", "run", "view", run_id, "--json", "status,conclusion,jobs"])
    data = as_dict(cast("object", json.loads(result.stdout)))
    jobs = {
        as_str(job["name"]): JobResult(
            conclusion=as_str(job["conclusion"]),
            steps={
                as_str(step["name"]): StepResult(status=as_str(step["status"]), conclusion=as_str(step["conclusion"]))
                for step in as_dicts(job["steps"])
            },
        )
        for job in as_dicts(data["jobs"])
    }
    return RunResult(status=as_str(data["status"]), conclusion=as_str(data["conclusion"]), jobs=jobs)


def _wait_attempt(run_id: str, attempt: int) -> None:
    """実行の attempt 回目を参照できるまで待つ。"""
    path = f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/attempts/{attempt}?exclude_pull_requests=true"
    for _ in range(VISIBLE_TRIES):
        # まだ参照できない場合も 0 以外で終わる。失敗と時間切れの再試行は、このループのみで行う
        try:
            if _run(["gh", "api", path], check=False).returncode == 0:
                return
        except subprocess.TimeoutExpired as error:
            warnings.warn(f"時間切れのため再試行します: {error}", stacklevel=2)
        time.sleep(1)
    pytest.fail(f"実行 {run_id} の {attempt} 回目を {VISIBLE_TRIES} 回試しても参照できません")


def _list_caches(ref: str) -> list[str]:
    """ref のキャッシュのキーの一覧を返却する。"""
    args = ["gh", "cache", "list", "--ref", ref, "--limit", "100", "--json", "key", "--jq", ".[].key"]
    return _read(args).stdout.split()


def _cache_key(ref: str) -> str:
    """ref のファイルから、workflow が使用するキャッシュのキーを求める。"""
    digest = hashlib.sha256()
    for name in KEY_FILES:
        content = _run(["git", "show", f"{ref}:{name}"]).stdout
        digest.update(hashlib.sha256(content.encode()).digest())
    return CACHE_KEY_PREFIX + digest.hexdigest()


def _clean_up(branch: str, worktree: Path) -> list[str]:
    """ブランチで実行中の workflow・保存されたキャッシュ・ブランチ・worktree を削除し、失敗した操作を返却する。"""
    failures: list[str] = []

    def _attempt(args: list[str], *, read_only: bool = False) -> list[str]:
        """コマンドの出力の行を返却する。失敗と時間切れは failures に記録し、次の処理へ進めるように空を返却する。"""
        try:
            # 一覧の取得のみ再試行する。取り消しと削除は 1 回のみ実行する
            result = _read(args, check=False) if read_only else _run(args, check=False)
        except subprocess.TimeoutExpired as error:
            failures.append(str(error))
            return []
        if result.returncode != 0:
            failures.append(_describe_failure(result))
            return []
        return result.stdout.split()

    # 失敗したテストの実行が、ブランチの削除の後にランナーを使用し続けないように取り消す
    running = '.[] | select(.status != "completed") | .databaseId'
    for run_id in _attempt(["gh", "run", "list", "--branch", branch, "--json", "databaseId,status", "--jq", running], read_only=True):
        _attempt(["gh", "run", "cancel", run_id])
    ref = f"refs/heads/{branch}"
    for cache_id in _attempt(["gh", "cache", "list", "--ref", ref, "--json", "id", "--jq", ".[].id"], read_only=True):
        _attempt(["gh", "cache", "delete", cache_id])
    _attempt(["git", "push", "--no-verify", "origin", "--delete", branch])
    _attempt(["git", "worktree", "remove", "--force", str(worktree)])
    return failures


@pytest.fixture
def branch_worktrees() -> Iterator[dict[str, Path]]:
    """push した検証用のブランチの名前と worktree の対応を返却し、テストの後にブランチごとに削除する。"""
    created: dict[str, Path] = {}
    yield created
    # 1 つの削除が失敗しても残りを削除し、最後にまとめて失敗にする
    failures = [failure for branch, worktree in reversed(created.items()) for failure in _clean_up(branch, worktree)]
    assert not failures, "\n".join(failures)


@pytest.fixture
def branch_updater(branch_worktrees: dict[str, Path]) -> BranchUpdater:
    """検証用のブランチの worktree に変更を適用し、コミットして push する関数を返却する。"""

    def _update(branch: str, mutation: Mutation) -> None:
        worktree = branch_worktrees[branch]
        mutation(worktree)
        _run(["git", "add", "--all"], worktree)
        _run(["git", "commit", "--no-verify", "--allow-empty", "--message", "test: 検証用の変更"], worktree)
        _run(["git", "push", "--no-verify", "origin", f"HEAD:refs/heads/{branch}"], worktree)

    return _update


@pytest.fixture
def branch_factory(
    request: pytest.FixtureRequest, tmp_path: Path, branch_worktrees: dict[str, Path], branch_updater: BranchUpdater
) -> BranchFactory:
    """今の HEAD に変更を適用した検証用のブランチを push し、名前を返却する関数を返却する。"""
    # parametrize の ID は、ブランチ名に使用できない文字を含む
    test_name = re.sub(r"[^A-Za-z0-9_]+", "-", cast("str", request.node.name)).strip("-")  # pyright: ignore[reportUnknownMemberType] - FixtureRequest.node は型を持たない

    def _create(mutation: Mutation) -> str:
        # 時刻と乱数を含め、同時に実行したテストと重ならない名前にする
        branch = f"{BRANCH_PREFIX}{test_name}-{time.strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:8]}"
        worktree = tmp_path / f"worktree-{len(branch_worktrees)}"
        _read(["git", "fetch", "origin", "develop"])
        _run(["git", "worktree", "add", "--detach", str(worktree), "HEAD"])
        branch_worktrees[branch] = worktree
        # develop のキャッシュのキーに一致させてから、フローごとの変更を適用する
        _run(["git", "checkout", "origin/develop", "--", *KEY_FILES], worktree)
        branch_updater(branch, mutation)
        return branch

    return _create


@pytest.fixture
def cache_key_reader(branch_worktrees: dict[str, Path]) -> CacheKeyReader:
    """検証用のブランチの今の内容から、workflow が使用するキャッシュのキーを求める関数を返却する。"""

    def _key(branch: str) -> str:
        return _cache_key(_run(["git", "rev-parse", "HEAD"], branch_worktrees[branch]).stdout.strip())

    return _key


@pytest.fixture
def develop_cache() -> None:
    """develop に 2 つの依存のキャッシュがあることを確認する。"""
    _read(["git", "fetch", "origin", "develop"])
    key = _cache_key("origin/develop")
    keys = _list_caches("refs/heads/develop")
    if key not in keys:
        pytest.fail(f"前提の develop のキャッシュがありません: {key}")
    if not any(saved.startswith(UV_CACHE_KEY_PREFIX) for saved in keys):
        pytest.fail(f"前提の develop の uv のキャッシュがありません: {UV_CACHE_KEY_PREFIX}")


@pytest.fixture
def workflow_dispatcher() -> WorkflowDispatcher:
    """ブランチで workflow を workflow_dispatch で起動し、実行の ID を返却する関数を返却する。"""

    def _dispatch(branch: str, inputs: Mapping[str, str]) -> str:
        fields = [arg for name, value in inputs.items() for arg in ("-f", f"{name}={value}")]
        result = _run(["gh", "workflow", "run", WORKFLOW, "--ref", branch, *fields])
        match = RUN_URL.search(result.stdout + result.stderr)
        assert match is not None, f"実行の URL がありません: {result.stdout}{result.stderr}"
        _wait_attempt(match[1], 1)
        return match[1]

    return _dispatch


@pytest.fixture
def push_run_finder(branch_worktrees: dict[str, Path]) -> PushRunFinder:
    """ブランチへの最後の push で起動した実行の ID を返却する関数を返却する。"""

    def _find(branch: str) -> str:
        commit = _run(["git", "rev-parse", "HEAD"], branch_worktrees[branch]).stdout.strip()
        args = ["gh", "run", "list", "--workflow", WORKFLOW, "--branch", branch, "--event", "push", "--commit", commit]
        for _ in range(PUSH_RUN_TRIES):
            run_ids = _read([*args, "--json", "databaseId", "--jq", ".[].databaseId"]).stdout.split()
            if run_ids:
                return run_ids[0]
            time.sleep(1)
        pytest.fail(f"{branch} への push で起動した実行を {PUSH_RUN_TRIES} 回試しても参照できません")

    return _find


@pytest.fixture
def run_rerunner() -> RunRerunner:
    """終わった実行の全てのジョブを再実行し、2 回目を参照できるまで待つ関数を返却する。"""

    def _rerun(run_id: str) -> None:
        _run(["gh", "run", "rerun", run_id])
        _wait_attempt(run_id, 2)

    return _rerun


@pytest.fixture
def run_waiter() -> RunWaiter:
    """実行が終わるまで待ち、結果を返却する関数を返却する。"""

    def _wait(run_id: str) -> RunResult:
        # 異常系は 0 以外で終わるため、終了コードではなく結論で確認する
        _run(["gh", "run", "watch", run_id, "--interval", str(POLL_SEC), "--exit-status"], timeout=None, check=False)
        # gh run watch が実行の終了の前に終わる場合があるため、状態を再確認する
        while (result := _view(run_id)).status != "completed":
            time.sleep(POLL_SEC)
        return result

    return _wait


@pytest.fixture
def step_waiter() -> StepWaiter:
    """ジョブの step が実行中になるまで待つ関数を返却する。"""

    def _wait(run_id: str, job: str, step: str) -> None:
        while True:
            result = _view(run_id)
            # step の開始の前に実行が終わった場合は、待ち続けずに失敗にする
            if result.status == "completed":
                pytest.fail(f"実行 {run_id} が「{step}」の前に {result.conclusion} で終わりました")
            current = result.jobs.get(job)
            running = None if current is None else current.steps.get(step)
            if running is not None and running.status == "in_progress":
                return
            time.sleep(POLL_SEC)

    return _wait


@pytest.fixture
def run_canceller() -> RunCanceller:
    """実行を取り消す関数を返却する。"""

    def _cancel(run_id: str) -> None:
        _run(["gh", "run", "cancel", run_id])

    return _cancel


@pytest.fixture
def log_reader(tmp_path: Path) -> LogReader:
    """実行の成果物から test.log の本文を返却する関数を返却する。"""

    def _read_log(run_id: str) -> str:
        destination = tmp_path / f"artifact-{run_id}"

        def _download() -> subprocess.CompletedProcess[str]:
            """成果物を取得する。"""
            # gh は同じ名前のファイルがあるフォルダに取得できないため、前の試行のファイルを削除する
            shutil.rmtree(destination, ignore_errors=True)
            return _run(["gh", "run", "download", run_id, "-n", ARTIFACT, "-D", str(destination)], check=False)

        _check(_retry(_download))
        return (destination / LOG_FILE).read_text(encoding="utf-8")

    return _read_log


@pytest.fixture
def step_log_reader() -> StepLogReader:
    """実行の最後の回のログから、ジョブの step の行を返却する関数を返却する。"""

    def _read_step(run_id: str, job: str, step: str) -> str:
        # 1 行は「ジョブ\tstep\t本文」で、step の名前はジョブの中で重複しない
        prefix = f"{job}\t{step}\t"
        log = _read(["gh", "run", "view", run_id, "--log"]).stdout
        lines = [line.removeprefix(prefix) for line in log.splitlines() if line.startswith(prefix)]
        # 名前の変更などで該当する行が無い場合に、出力に無いことの確認が誤って成功しないようにする
        assert lines, f"実行 {run_id} のログに、ジョブ {job} の「{step}」の行がありません"
        return "\n".join(lines)

    return _read_step


@pytest.fixture
def artifact_lister() -> ArtifactLister:
    """実行の成果物の名前の一覧を返却する関数を返却する。"""

    def _list(run_id: str) -> list[str]:
        path = f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/artifacts"
        return _read(["gh", "api", path, "--jq", ".artifacts[].name"]).stdout.split()

    return _list


@pytest.fixture
def cache_lister() -> CacheLister:
    """ブランチの ref のキャッシュのキーの一覧を返却する関数を返却する。"""

    def _list(branch: str) -> list[str]:
        return _list_caches(f"refs/heads/{branch}")

    return _list
