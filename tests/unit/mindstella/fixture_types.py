"""conftest の fixture が返却する関数の型（テストの引数の注釈に使用する）。共有の型は tests/workspace_fixtures.py から取る。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from mindstella.features.change_detection.change_detection import ChangeDetector
from workspace_fixtures import (
    MakeComment,
    MakeDraft,
    MakeEdit,
    MakeItem,
    MakeLegacyItem,
    MakeLegacyWorkspace,
    MakePost,
    MakeSubmission,
    MakeThread,
    MakeWorkspace,
    SnapshotTree,
    WriteComments,
    WriteDrafts,
    WriteEdits,
    WriteSubmissions,
    WriteThreads,
)

__all__ = [
    "FailingReplace",
    "FailingUnlink",
    "FailingWriteText",
    "MakeComment",
    "MakeDraft",
    "MakeEdit",
    "MakeItem",
    "MakeLegacyItem",
    "MakeLegacyWorkspace",
    "MakePost",
    "MakeSubmission",
    "MakeThread",
    "MakeWorkspace",
    "PatchPluginVersion",
    "SnapshotTree",
    "StartDetector",
    "WriteComments",
    "WriteDrafts",
    "WriteEdits",
    "WriteSubmissions",
    "WriteThreads",
]

type PatchPluginVersion = Callable[[str], None]
type FailingReplace = Callable[[str], Callable[[str | Path, str | Path], None]]
type FailingUnlink = Callable[[str], None]
type FailingWriteText = Callable[[str], None]
type StartDetector = Callable[[Path], ChangeDetector]
