"""テストの全件実行の workflow の E2E テスト。検証用のブランチを push し、本物の GitHub Actions で実行して確認する。"""

from __future__ import annotations

import re
import shutil
import uuid
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

    from workflow_run_types import (
        ArtifactLister,
        BranchFactory,
        BranchUpdater,
        CacheKeyReader,
        CacheLister,
        JobResult,
        LogReader,
        PushRunFinder,
        RunCanceller,
        RunRerunner,
        RunWaiter,
        StepLogReader,
        StepWaiter,
        WorkflowDispatcher,
    )

CHECKOUT = "ブランチを取得する"
SETUP_UV = "uv をインストールする"
UV_DIRS = "uv のフォルダを取得する"
SETUP_NODE = "Node をインストールする"
RESTORE = "依存のキャッシュを復元する"
PYTHON_DEPS = "Python の依存をインストールする"
PROJECT_INDEX = "project-index をインストールする"
NODE_DEPS = "Node の依存とブラウザをインストールする"
OS_PACKAGES = "OS のパッケージをインストールする"
STORYBOOK = "Storybook をビルドする"
RUN_TESTS = "テストを実行する"
SAVE_LOG = "ログを成果物に保存する"

# 依存のインストールの前までの step
SETUP_STEPS = {
    CHECKOUT: "success",
    SETUP_UV: "success",
    UV_DIRS: "success",
    SETUP_NODE: "success",
    RESTORE: "success",
}
# キャッシュの復元によらず毎回実行する、依存のインストールまでの step
SYNCED_STEPS = {**SETUP_STEPS, PYTHON_DEPS: "success", PROJECT_INDEX: "success"}
# Python の依存をインストールできなかった step と、その後に実行されない依存のインストールの step
FAILED_DEPS_STEPS = {**SETUP_STEPS, PYTHON_DEPS: "failure", PROJECT_INDEX: "skipped", NODE_DEPS: "skipped"}
# キャッシュを復元し、結合テスト（フロント）以外の層の全件が pass したジョブ test の step
PASSED_STEPS = {
    **SYNCED_STEPS,
    NODE_DEPS: "skipped",
    OS_PACKAGES: "success",
    STORYBOOK: "skipped",
    RUN_TESTS: "success",
    SAVE_LOG: "success",
}

PASSING_TEST = '"""検証用のテスト。"""\n\n\ndef test_pass() -> None:\n    """必ず pass する。"""\n'
FAILING_TEST = (
    '"""検証用のテスト。"""\n\n\ndef test_always_fail() -> None:\n    """必ず fail する。"""\n    assert False\n'
)
# Storybook のビルドの出力が無ければ fail する
BUILD_OUTPUT_TEST = (
    '"""検証用のテスト。"""\n\nfrom pathlib import Path\n\n\ndef test_built() -> None:\n'
    '    """ビルドの出力がある。"""\n    assert Path("storybook-react-static/index.html").is_file()\n'
)
# 出力せずに待つ。マーカーでテスト 1 件の上限を無効にする
SILENT_TEST = (
    '"""検証用のテスト。"""\n\nimport time\n\nimport pytest\n\n\n'
    '@pytest.mark.timeout(0)\ndef test_silent() -> None:\n    """出力せずに待つ。"""\n    time.sleep({seconds})\n'
)
# 無出力の上限（360 秒）より長く、step の上限（60 分）より短い秒数
STALLED_SEC = 600
# 後の実行を起動するまで待ち続け、無出力の上限（360 秒）より短い秒数
CANCELLED_SEC = 300

# 公開されていないバージョンの依存
MISSING_DEPENDENCY = "colorama==0.0.0\n"

# pytest の最終行の集計
SUMMARY = re.compile(r"^=+ .*\d+ (?:passed|failed|deselected).* in [\d.]+s", re.MULTILINE)


def _replace_folder(worktree: Path, folder: str, files: dict[str, str]) -> None:
    """folder の中身を、files（folder からのパスと内容）のみに置き換える。"""
    shutil.rmtree(worktree / folder)
    for name, content in files.items():
        path = worktree / folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def _change_cache_key(worktree: Path) -> None:
    """requirements-dev.txt の末尾に実行ごとに異なるコメントを追加し、キャッシュのキーを変える。"""
    with (worktree / "requirements-dev.txt").open("a", encoding="utf-8") as file:
        file.write(f"# {uuid.uuid4().hex}\n")


def _add_missing_dependency(worktree: Path) -> None:
    """requirements-dev.txt の末尾に、公開されていないバージョンの依存を追加する。"""
    # 失敗した実行はキャッシュを保存しないため、内容が毎回同じでも復元されない
    with (worktree / "requirements-dev.txt").open("a", encoding="utf-8") as file:
        file.write(MISSING_DEPENDENCY)


def _enable_push(worktree: Path) -> None:
    """on.push.branches に検証用のブランチを追加する。"""
    workflow = worktree / ".github/workflows/test.yml"
    content = workflow.read_text(encoding="utf-8")
    assert content.count("branches: [develop]") == 1
    workflow.write_text(
        content.replace("branches: [develop]", "branches: [develop, 'test-workflow/**']"), encoding="utf-8"
    )


def _enable_push_with_new_key(worktree: Path) -> None:
    """検証用のブランチへの push で起動し、キーに一致するキャッシュが無い状態にする。"""
    _enable_push(worktree)
    _change_cache_key(worktree)


def _assert_steps(job: JobResult, expected: dict[str, str]) -> None:
    """workflow のファイルにある step の結論が、全て期待値と一致することを確認する。"""
    # GitHub が追加する step（Set up job・Post など）は確認しない
    assert {name: job.steps[name].conclusion for name in expected} == expected


def _assert_caches_saved(keys: list[str], deps_key: str) -> None:
    """保存されたキャッシュが、test-deps- と uv のキャッシュの 1 件ずつであることを確認する。"""
    assert len(keys) == 2
    assert deps_key in keys
    # uv のキャッシュのキーは astral-sh/setup-uv が作成するため、始まりのみで確認する
    assert any(key.startswith("setup-uv-") for key in keys)


@pytest.mark.usefixtures("develop_cache")
def test_normal(
    branch_factory: BranchFactory,
    workflow_dispatcher: WorkflowDispatcher,
    run_waiter: RunWaiter,
    log_reader: LogReader,
) -> None:
    """develop のキャッシュを復元し、層の全件が pass して成功で終わる（正常系）。"""
    # 準備
    branch = branch_factory(
        lambda worktree: _replace_folder(worktree, "tests/unit", {"test_probe.py": PASSING_TEST})
    )
    # 実行
    run_id = workflow_dispatcher(branch, {"layer": "unit_back"})
    result = run_waiter(run_id)
    # 検証
    assert result.conclusion == "success"
    _assert_steps(result.jobs["test"], PASSED_STEPS)
    assert result.jobs["cache"].conclusion == "skipped"
    assert re.search(r"^=+ 1 passed in ", log_reader(run_id), re.MULTILINE)


@pytest.mark.usefixtures("develop_cache")
def test_normal_when_paths_given(
    branch_factory: BranchFactory,
    workflow_dispatcher: WorkflowDispatcher,
    run_waiter: RunWaiter,
    log_reader: LogReader,
) -> None:
    """指定した結合テストのみを、指定した並列数で実行して成功で終わる（正常系: 結合テストのパスを指定）。"""
    # 準備
    branch = branch_factory(
        lambda worktree: _replace_folder(
            worktree,
            "tests/integration/plugin",
            {"a/test_probe_a.py": PASSING_TEST, "b/test_probe_b.py": PASSING_TEST},
        )
    )
    # 実行
    run_id = workflow_dispatcher(
        branch, {"layer": "integration_back", "paths": "tests/integration/plugin/a", "workers": "2"}
    )
    result = run_waiter(run_id)
    # 検証
    assert result.conclusion == "success"
    _assert_steps(result.jobs["test"], PASSED_STEPS)
    log = log_reader(run_id)
    assert "PASSED tests/integration/plugin/a/test_probe_a.py::test_pass" in log
    assert "tests/integration/plugin/b/" not in log
    assert "created: 2/2 workers" in log


@pytest.mark.usefixtures("develop_cache")
def test_normal_when_integration_front(
    branch_factory: BranchFactory,
    workflow_dispatcher: WorkflowDispatcher,
    run_waiter: RunWaiter,
    log_reader: LogReader,
) -> None:
    """Storybook をビルドしてから、画面と部品の結合テストを実行して成功で終わる（正常系: 結合テスト（フロント））。"""

    # 準備
    def _mutate(worktree: Path) -> None:
        _replace_folder(worktree, "tests/integration/preview", {"test_probe_preview.py": PASSING_TEST})
        _replace_folder(worktree, "tests/integration/storybook_react", {"test_probe_story.py": BUILD_OUTPUT_TEST})

    branch = branch_factory(_mutate)
    # 実行
    run_id = workflow_dispatcher(branch, {"layer": "integration_front"})
    result = run_waiter(run_id)
    # 検証
    assert result.conclusion == "success"
    _assert_steps(result.jobs["test"], {**PASSED_STEPS, STORYBOOK: "success"})
    log = log_reader(run_id)
    assert re.search(r"^=+ 2 passed in ", log, re.MULTILINE)
    assert re.search(r"^=+ 2 deselected in ", log, re.MULTILINE)


def test_normal_when_cache_missing(
    branch_factory: BranchFactory,
    workflow_dispatcher: WorkflowDispatcher,
    run_waiter: RunWaiter,
    cache_key_reader: CacheKeyReader,
    cache_lister: CacheLister,
) -> None:
    """依存をインストールしてテストを実行し、キャッシュを保存する（正常系: キャッシュが無い）。"""

    # 準備
    def _mutate(worktree: Path) -> None:
        _replace_folder(worktree, "tests/nfr", {"test_probe.py": PASSING_TEST})
        _change_cache_key(worktree)

    branch = branch_factory(_mutate)
    # 実行
    result = run_waiter(workflow_dispatcher(branch, {"layer": "nfr"}))
    # 検証
    assert result.conclusion == "success"
    _assert_steps(result.jobs["test"], {**PASSED_STEPS, NODE_DEPS: "success"})
    _assert_caches_saved(cache_lister(branch), cache_key_reader(branch))


def test_normal_when_cache_job(
    branch_factory: BranchFactory,
    push_run_finder: PushRunFinder,
    run_waiter: RunWaiter,
    cache_key_reader: CacheKeyReader,
    cache_lister: CacheLister,
) -> None:
    """push で、テストを実行せずに依存のキャッシュを保存する（正常系: キャッシュの作成）。"""
    # 実行
    branch = branch_factory(_enable_push_with_new_key)
    result = run_waiter(push_run_finder(branch))
    # 検証
    assert result.conclusion == "success"
    assert result.jobs["test"].conclusion == "skipped"
    _assert_steps(result.jobs["cache"], {**SYNCED_STEPS, NODE_DEPS: "success"})
    _assert_caches_saved(cache_lister(branch), cache_key_reader(branch))


def test_normal_when_cache_job_restored(
    branch_factory: BranchFactory,
    push_run_finder: PushRunFinder,
    run_waiter: RunWaiter,
    run_rerunner: RunRerunner,
    step_log_reader: StepLogReader,
) -> None:
    """保存した 2 つのキャッシュを復元し、依存を取得せずに終わる（正常系: キャッシュが残っている）。"""
    # 準備
    branch = branch_factory(_enable_push_with_new_key)
    run_id = push_run_finder(branch)
    assert run_waiter(run_id).conclusion == "success"
    # 実行
    run_rerunner(run_id)
    result = run_waiter(run_id)
    # 検証
    assert result.conclusion == "success"
    assert result.jobs["test"].conclusion == "skipped"
    _assert_steps(result.jobs["cache"], {**SYNCED_STEPS, NODE_DEPS: "skipped"})
    # uv は、取得した場合に Downloading（容量の大きいもののみ）と Prepared を出力する
    python_log = step_log_reader(run_id, "cache", PYTHON_DEPS)
    assert "Downloading" not in python_log
    assert "Prepared" not in python_log
    # project-index 自身の build で Prepared を出力するため、Downloading のみを確認する
    assert "Downloading" not in step_log_reader(run_id, "cache", PROJECT_INDEX)


@pytest.mark.usefixtures("develop_cache")
def test_error_when_test_fails(
    branch_factory: BranchFactory,
    workflow_dispatcher: WorkflowDispatcher,
    run_waiter: RunWaiter,
    log_reader: LogReader,
) -> None:
    """テストが fail し、ログを保存して失敗で終わる（異常系: テストの fail）。"""
    # 準備
    branch = branch_factory(
        lambda worktree: _replace_folder(worktree, "tests/unit", {"test_probe.py": FAILING_TEST})
    )
    # 実行
    run_id = workflow_dispatcher(branch, {"layer": "unit_back"})
    result = run_waiter(run_id)
    # 検証
    assert result.conclusion == "failure"
    _assert_steps(result.jobs["test"], {**PASSED_STEPS, RUN_TESTS: "failure"})
    assert re.search(r"^=+ 1 failed in ", log_reader(run_id), re.MULTILINE)


@pytest.mark.usefixtures("develop_cache")
def test_error_when_output_stalled(
    branch_factory: BranchFactory,
    workflow_dispatcher: WorkflowDispatcher,
    run_waiter: RunWaiter,
    log_reader: LogReader,
) -> None:
    """出力が止まったテストを停止し、理由をログに出力して失敗で終わる（異常系: 無出力の時間の超過）。"""
    # 準備
    branch = branch_factory(
        lambda worktree: _replace_folder(
            worktree, "tests/unit", {"test_probe.py": SILENT_TEST.format(seconds=STALLED_SEC)}
        )
    )
    # 実行
    run_id = workflow_dispatcher(branch, {"layer": "unit_back"})
    result = run_waiter(run_id)
    # 検証
    assert result.conclusion == "failure"
    _assert_steps(result.jobs["test"], {**PASSED_STEPS, RUN_TESTS: "failure"})
    log = log_reader(run_id)
    assert "出力が 360 秒を超えて変わらないため、テストを停止しました" in log
    assert SUMMARY.search(log) is None


@pytest.mark.usefixtures("develop_cache")
@pytest.mark.parametrize(
    ("inputs", "storybook", "reason"),
    [
        pytest.param(
            {"layer": "unit_back", "paths": "tests/unit"},
            "skipped",
            "paths は layer が integration_back か integration_front の場合のみ指定できます: layer=unit_back paths=tests/unit",
            id="other_layer",
        ),
        pytest.param(
            {"layer": "integration_back", "paths": "tests/integration/preview"},
            "skipped",
            "paths に、integration_back の対象（tests/integration/server tests/integration/plugin）に含まれないパスがあります: paths=tests/integration/preview",
            id="outside_back",
        ),
        pytest.param(
            {"layer": "integration_front", "paths": "tests/integration/server"},
            "success",
            "paths に、integration_front の対象（tests/integration/preview tests/integration/storybook_react）に含まれないパスがあります: paths=tests/integration/server",
            id="outside_front",
        ),
        pytest.param(
            {"layer": "integration_back", "paths": "tests/integration/server/../plugin"},
            "skipped",
            "paths に .. を含むパスがあります: paths=tests/integration/server/../plugin",
            id="parent",
        ),
        pytest.param(
            {"layer": "integration_back", "paths": "tests/integration/server/*"},
            "skipped",
            "paths に使用できない文字があります（使用できるのは英数字・_・.・/・-・空白）: paths=tests/integration/server/*",
            id="character",
        ),
        pytest.param(
            {"layer": "integration_back", "workers": "5"},
            "skipped",
            "workers は 1〜4 の整数で指定してください: workers=5",
            id="workers",
        ),
    ],
)
def test_error_when_input_invalid(
    branch_factory: BranchFactory,
    workflow_dispatcher: WorkflowDispatcher,
    run_waiter: RunWaiter,
    log_reader: LogReader,
    inputs: dict[str, str],
    storybook: str,
    reason: str,
) -> None:
    """制限に合わない入力を受け付けず、テストを実行せずに失敗で終わる（異常系: 入力の検証）。"""
    # 準備
    branch = branch_factory(lambda _: None)
    # 実行
    run_id = workflow_dispatcher(branch, inputs)
    result = run_waiter(run_id)
    # 検証
    assert result.conclusion == "failure"
    _assert_steps(result.jobs["test"], {**PASSED_STEPS, STORYBOOK: storybook, RUN_TESTS: "failure"})
    log = log_reader(run_id)
    assert reason in log
    assert SUMMARY.search(log) is None


def test_error_when_install_fails(
    branch_factory: BranchFactory,
    workflow_dispatcher: WorkflowDispatcher,
    run_waiter: RunWaiter,
    artifact_lister: ArtifactLister,
    cache_lister: CacheLister,
) -> None:
    """依存をインストールできず、テストを実行せずに失敗で終わる（異常系: 依存のインストールの失敗）。"""
    # 準備
    branch = branch_factory(_add_missing_dependency)
    # 実行
    run_id = workflow_dispatcher(branch, {"layer": "unit_back"})
    result = run_waiter(run_id)
    # 検証
    assert result.conclusion == "failure"
    _assert_steps(
        result.jobs["test"],
        {**PASSED_STEPS, **FAILED_DEPS_STEPS, OS_PACKAGES: "skipped", RUN_TESTS: "skipped"},
    )
    assert artifact_lister(run_id) == []
    assert cache_lister(branch) == []


@pytest.mark.usefixtures("develop_cache")
def test_error_when_storybook_build_fails(
    branch_factory: BranchFactory,
    workflow_dispatcher: WorkflowDispatcher,
    run_waiter: RunWaiter,
) -> None:
    """Storybook をビルドできず、テストを実行せずに失敗で終わる（異常系: Storybook のビルドの失敗）。"""

    # 準備
    def _mutate(worktree: Path) -> None:
        (worktree / ".storybook-react/main.ts").write_text("export default {\n", encoding="utf-8")

    branch = branch_factory(_mutate)
    # 実行
    result = run_waiter(workflow_dispatcher(branch, {"layer": "integration_front"}))
    # 検証
    assert result.conclusion == "failure"
    _assert_steps(result.jobs["test"], {**PASSED_STEPS, STORYBOOK: "failure", RUN_TESTS: "skipped"})


def test_error_when_cache_job_fails(
    branch_factory: BranchFactory,
    push_run_finder: PushRunFinder,
    run_waiter: RunWaiter,
    cache_lister: CacheLister,
) -> None:
    """push で依存をインストールできず、キャッシュを保存せずに失敗で終わる（異常系: キャッシュの作成の失敗）。"""

    # 準備
    def _mutate(worktree: Path) -> None:
        _enable_push(worktree)
        _add_missing_dependency(worktree)

    # 実行
    branch = branch_factory(_mutate)
    result = run_waiter(push_run_finder(branch))
    # 検証
    assert result.conclusion == "failure"
    assert result.jobs["test"].conclusion == "skipped"
    _assert_steps(result.jobs["cache"], FAILED_DEPS_STEPS)
    assert cache_lister(branch) == []


@pytest.mark.usefixtures("develop_cache")
def test_error_when_cancelled(
    branch_factory: BranchFactory,
    workflow_dispatcher: WorkflowDispatcher,
    step_waiter: StepWaiter,
    run_waiter: RunWaiter,
    run_canceller: RunCanceller,
    artifact_lister: ArtifactLister,
) -> None:
    """同じブランチ・同じ層の後の実行に取り消され、取り消しまでのログを保存して終わる（異常系: 後の実行による取り消し）。"""
    # 準備
    branch = branch_factory(
        lambda worktree: _replace_folder(
            worktree, "tests/unit", {"test_probe.py": SILENT_TEST.format(seconds=CANCELLED_SEC)}
        )
    )
    first_id = workflow_dispatcher(branch, {"layer": "unit_back"})
    step_waiter(first_id, "test", RUN_TESTS)
    # 実行
    second_id = workflow_dispatcher(branch, {"layer": "unit_back"})
    first = run_waiter(first_id)
    # 検証
    assert first.conclusion == "cancelled"
    _assert_steps(first.jobs["test"], {**PASSED_STEPS, RUN_TESTS: "cancelled"})
    assert artifact_lister(first_id) == ["test-log"]
    # 後の実行は、取り消されずにテストの実行まで進む
    step_waiter(second_id, "test", RUN_TESTS)
    run_canceller(second_id)
    run_waiter(second_id)


def test_error_when_cache_job_cancelled(
    branch_factory: BranchFactory,
    branch_updater: BranchUpdater,
    push_run_finder: PushRunFinder,
    step_waiter: StepWaiter,
    run_waiter: RunWaiter,
    run_canceller: RunCanceller,
    cache_lister: CacheLister,
) -> None:
    """後の push の実行に取り消され、キャッシュを保存せずに終わる（異常系: キャッシュの作成の取り消し）。"""
    # 準備
    branch = branch_factory(_enable_push_with_new_key)
    first_id = push_run_finder(branch)
    step_waiter(first_id, "cache", NODE_DEPS)
    # 実行
    branch_updater(branch, _change_cache_key)
    first = run_waiter(first_id)
    # 検証
    assert first.conclusion == "cancelled"
    assert first.jobs["test"].conclusion == "skipped"
    _assert_steps(first.jobs["cache"], {**SYNCED_STEPS, NODE_DEPS: "cancelled"})
    # 後の実行がキャッシュを保存する前に確認する
    assert cache_lister(branch) == []
    # 後の実行は確認に使用しないため取り消す
    second_id = push_run_finder(branch)
    run_canceller(second_id)
    run_waiter(second_id)
