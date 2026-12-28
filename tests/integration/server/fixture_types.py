"""conftest の fixture が返却する関数の型（テストの引数の注釈に使用する）。共有の型は tests/workspace_fixtures.py から取る。"""

from __future__ import annotations

from collections.abc import Callable

from workspace_fixtures import (
    CallTool,
    MakeComment,
    MakeDraft,
    MakeEdit,
    MakeItem,
    MakeLegacyWorkspace,
    MakePost,
    MakeSubmission,
    MakeThread,
    MakeVenv,
    MakeWorkspace,
    McpServer,
    SnapshotTree,
    StartServer,
    ToolResult,
    WriteComments,
    WriteDrafts,
    WriteEdits,
    WriteSubmissions,
    WriteThreads,
)

from .transcriber_helpers import FakeMode, FakeTranscriber

__all__ = [
    "CallTool",
    "FindOldPython",
    "LockDirs",
    "MakeComment",
    "MakeDraft",
    "MakeEdit",
    "MakeItem",
    "MakeLegacyWorkspace",
    "MakePost",
    "MakeSubmission",
    "MakeThread",
    "MakeVenv",
    "MakeWorkspace",
    "McpServer",
    "SnapshotTree",
    "StartFakeTranscriber",
    "StartMdmarkRefServer",
    "StartServer",
    "StartVoiceServer",
    "ToolResult",
    "WriteComments",
    "WriteDrafts",
    "WriteEdits",
    "WriteSubmissions",
    "WriteThreads",
]

type LockDirs = Callable[..., None]
type FindOldPython = Callable[[], str]
# 偽の文字起こしのサービスを振る舞いの種類で起動する
type StartFakeTranscriber = Callable[[FakeMode], FakeTranscriber]
# 文字起こしのサービスの URL（と差し替える定数）を引き渡して常駐サーバーを起動する
type StartVoiceServer = Callable[..., McpServer]
# mdmark の ref の解決が問い合わせる npm registry と jsDelivr の基点の URL と、追加で差し替える定数を引き渡して常駐サーバーを起動する
type StartMdmarkRefServer = Callable[..., McpServer]
