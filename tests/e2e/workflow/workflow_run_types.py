"""workflow の E2E テストの fixture が返却する関数と、実行の結果の型。"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StepResult:
    """step の状態と結論。"""

    status: str
    conclusion: str


@dataclass(frozen=True)
class JobResult:
    """ジョブの結論と、step の名前ごとの結果。"""

    conclusion: str
    steps: dict[str, StepResult]


@dataclass(frozen=True)
class RunResult:
    """workflow の実行の状態・結論と、ジョブの名前ごとの結果。"""

    status: str
    conclusion: str
    jobs: dict[str, JobResult]


# 検証用のブランチを push する前に、worktree へ適用する変更
type Mutation = Callable[[Path], None]
type BranchFactory = Callable[[Mutation], str]
type BranchUpdater = Callable[[str, Mutation], None]
type WorkflowDispatcher = Callable[[str, Mapping[str, str]], str]
type PushRunFinder = Callable[[str], str]
type RunRerunner = Callable[[str], None]
type RunWaiter = Callable[[str], RunResult]
type StepWaiter = Callable[[str, str, str], None]
type RunCanceller = Callable[[str], None]
type LogReader = Callable[[str], str]
type StepLogReader = Callable[[str, str, str], str]
type ArtifactLister = Callable[[str], list[str]]
type CacheKeyReader = Callable[[str], str]
type CacheLister = Callable[[str], list[str]]
