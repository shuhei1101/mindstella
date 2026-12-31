"""checker.py（スキーマ違反・ID の重複・参照切れ・本文のずれの点検）の単体テスト。"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from mindstella.features.checks import checker
from mindstella.shared import kinds, store
from record_helpers import ai_update

if TYPE_CHECKING:
    from fixture_types import (
        MakeComment,
        MakeItem,
        MakePost,
        MakeThread,
        MakeWorkspace,
        WriteComments,
        WriteThreads,
    )


def _keys(
    problems: list[store.Problem],
) -> set[tuple[str, str, str | None, str | None]]:
    """問題から種類・ファイル・ID・キーの組を取り出し、並びを問わない集まりにする。"""
    return {(problem.kind, problem.file, problem.id, problem.key) for problem in problems}


def test_check_workspace(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """整ったワークスペースは問題 0 件（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", body="../docs/D-1.mark.md"),
        make_item("D-2", related=[{"to": "D-1", "type": "depends_on"}]),
        bodies={"D-1.mark.md": "本文\n"},
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker.check_workspace(workspace)
    # 検証
    assert problems == []


def test_check_workspace_when_decision_state(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """案と状態の合わない検討事項を検出し、必須でない状態は検出しない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", options=[]),
        make_item("D-2", status="未整理", options=[]),
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker.check_workspace(workspace)
    # 検証
    assert _keys(problems) == {
        ("decision_state", ".mindstella/decisions.yaml", "D-1", "items[0].options")
    }


def test_check_workspace_when_problems(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """4 種類の問題をまとめて返却する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", related=[{"to": "D-9", "type": "depends_on"}]),
        make_item("D-2", status="完了"),
        make_item("R-1", body="../docs/R-1.mark.md"),
        bodies={"X-1.mark.md": "どこからも指されない本文\n"},
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker.check_workspace(workspace)
    # 検証
    assert _keys(problems) == {
        ("broken_ref", ".mindstella/decisions.yaml", "D-1", "related[0].to"),
        ("schema", ".mindstella/decisions.yaml", "D-2", "items[1].status"),
        ("orphan_body", "docs/X-1.mark.md", None, None),
        ("missing_body", ".mindstella/research.yaml", "R-1", "items[0].body"),
    }
    assert [problem.file for problem in problems] == [
        ".mindstella/decisions.yaml",
        ".mindstella/decisions.yaml",
        ".mindstella/research.yaml",
        "docs/X-1.mark.md",
    ]


def test_check_duplicate_ids(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """2 つ目の項目だけを問題にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("D-1", title="重複"))
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_duplicate_ids(workspace)
    # 検証
    assert _keys(problems) == {("duplicate_id", "decisions.yaml", "D-1", "items[1].id")}


def test_check_refs_when_missing(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """存在しない ID を指す参照を検出する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", related=[{"to": "D-9", "type": "depends_on"}]),
        make_item("T-1", related=[{"to": "D-8", "type": "for"}]),
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_refs(workspace)
    # 検証
    assert len(problems) == 2
    assert {problem.kind for problem in problems} == {"broken_ref"}
    assert {problem.detail for problem in problems} == {
        "存在しない ID: D-9",
        "存在しない ID: D-8",
    }


def test_check_refs_when_wrong_kind(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """決めた種類でない ID を指す参照を検出する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", related=[{"to": "T-1", "type": "parent"}]), make_item("T-1"))
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_refs(workspace)
    # 検証
    assert len(problems) == 1
    assert problems[0].kind == "broken_ref"
    assert problems[0].id == "D-1"
    assert problems[0].key == "related[0].to"
    assert "T-1" in problems[0].detail


def test_check_refs_when_related_any_kind(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """related は種類を問わない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", related=[{"to": "T-1", "type": "see_also"}, {"to": "G-1", "type": "see_also"}]),
        make_item("T-1"),
        make_item("G-1"),
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_refs(workspace)
    # 検証
    assert problems == []


def test_check_bodies(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """本文が無い項目と指されない本文を検出する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("R-1", body="../docs/R-1.mark.md"),
        make_item("D-1", body="../docs/D-1.mark.md"),
        bodies={"D-1.mark.md": "本文\n", "X-1.mark.md": "どこからも指されない本文\n"},
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_bodies(workspace)
    # 検証
    assert _keys(problems) == {
        ("missing_body", "research.yaml", "R-1", "items[0].body"),
        ("orphan_body", "../docs/X-1.mark.md", None, None),
    }


def test_check_bodies_when_html(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """HTML の本文も本文のずれの対象にする（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.html"),
        make_item("A-2", body="../docs/A-2.html"),
        bodies={"A-2.html": "<p>本文</p>\n", "A-9.html": "<p>どこからも指されない本文</p>\n"},
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_bodies(workspace)
    # 検証
    assert _keys(problems) == {
        ("missing_body", "docs.yaml", "A-1", "items[0].body"),
        ("orphan_body", "../docs/A-9.html", None, None),
    }


def test_check_threads(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """無い項目へのスレッドを検出し、項目に紐づかないスレッドは検出しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread("TH-1", target="D-8"),
        make_thread("TH-2", target="D-1"),
        make_thread("TH-3"),
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_threads(workspace)
    # 検証
    assert _keys(problems) == {("broken_ref", "threads.yaml", "TH-1", "target")}
    assert "D-8" in problems[0].detail


def test_check_threads_when_invalid(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """崩れたスレッドのファイルは schema にする（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={
            "threads.yaml": (
                "items:\n  - id: TH-1\n    status: open\n    tags: []\n"
                "    summary: null\n    events: []\n"
            )
        },
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_threads(workspace)
    # 検証
    assert problems != []
    assert all(problem.kind == "schema" and problem.file == "threads.yaml" for problem in problems)


def test_check_threads_when_invalid_and_target_missing(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """スキーマに合わないファイルでも、読み込める範囲のスレッドの無い項目への参照切れを検出する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={
            "threads.yaml": (
                "items:\n  - id: TH-1\n    status: waiting\n    target: D-9\n"
                "    posts:\n      - {author: user, taken: null}\n"
                "  - id: TH-2\n    status: open\n    target: D-1\n    posts: []\n"
            )
        },
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_threads(workspace)
    # 検証
    assert ("broken_ref", "threads.yaml", "TH-1", "target") in _keys(problems)
    assert any(problem.kind == "schema" for problem in problems)
    assert all(problem.id != "TH-2" for problem in problems)


def test_check_threads_when_missing(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """スレッドのファイルが無ければ問題 0 件（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_threads(workspace)
    # 検証
    assert problems == []


@pytest.mark.parametrize(
    ("taken", "status", "expected_keys"),
    [
        pytest.param("2026-10-02T08:00:00+00:00", "open", set[tuple[str, str, str | None, str | None]](), id="taken_only"),
        pytest.param(None, "closed", {("broken_ref", "threads.yaml", "TH-1", "target")}, id="awaiting"),
    ],
)
def test_check_threads_when_target_removed(
    make_workspace: MakeWorkspace,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    taken: str | None,
    status: str,
    expected_keys: set[tuple[str, str, str | None, str | None]],
) -> None:
    """取り込み待ちでないスレッドが削除した項目を指しても検出せず、取り込み待ちは検出する（正常系）。"""
    # 準備
    changes: dict[str, object] = {
        "last_seq": 2,
        "sets": [],
        "pending": {
            "added": [],
            "changed": [],
            "removed": [
                {"id": "N-1", "kind": "notes", "title": "メモ", "seq": 2, "added_seq": 1}
            ],
        },
    }
    root = make_workspace(
        raw_files={"changes.yaml": yaml.safe_dump(changes, allow_unicode=True, sort_keys=False)}
    )
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", taken=taken), target="N-1", status=status),
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_threads(workspace)
    # 検証
    assert _keys(problems) == expected_keys


def test_check_history_when_body_rewritten(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """手で書き換えた本文に該当しない変更履歴を検出する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", body="../docs/D-1.mark.md"), bodies={"D-1.mark.md": "元の 1 行目\n元の 2 行目\n"}
    )
    ai_update(root, "D-1", {"body_markdown": "新しい 1 行目\n新しい 2 行目\n"})
    (root / "docs" / "D-1.mark.md").write_text(
        "手で書いた 1 行目\n手で書いた 2 行目\n", encoding="utf-8"
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_history(workspace)
    # 検証
    assert [(problem.kind, problem.id, problem.key) for problem in problems] == [
        ("stale_history", "D-1", "history[0].body_diff")
    ]


def test_check_history_when_broken_ref(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """まとまりが指す無い ID を検出する（正常系）。"""
    # 準備
    changes: dict[str, object] = {
        "last_seq": 1,
        "sets": [
            {
                "id": "V-1",
                "at": "2026-10-02T08:00:00+00:00",
                "summary": "決める",
                "until_seq": 1,
                "added": [],
                "changed": ["D-9"],
            }
        ],
        "pending": {"added": [], "changed": []},
    }
    root = make_workspace(
        make_item("D-1"),
        raw_files={"changes.yaml": yaml.safe_dump(changes, allow_unicode=True, sort_keys=False)},
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_history(workspace)
    # 検証
    assert [(problem.kind, problem.file, problem.key) for problem in problems] == [
        ("broken_ref", "changes.yaml", "sets[0].changed")
    ]
    assert "D-9" in problems[0].detail


def test_check_history_when_item_removed(make_workspace: MakeWorkspace) -> None:
    """削除した項目の ID を参照切れにしない（正常系）。"""
    # 準備
    removed = {"id": "N-1", "kind": "notes", "title": "メモ", "seq": 3, "added_seq": 1}
    changes: dict[str, object] = {
        "last_seq": 3,
        "sets": [
            {
                "id": "V-2",
                "at": "2026-10-02T08:00:00+00:00",
                "summary": "消す",
                "until_seq": 3,
                "added": [],
                "changed": [],
                "removed": [removed],
            },
            {
                "id": "V-1",
                "at": "2026-10-01T08:00:00+00:00",
                "summary": "足す",
                "until_seq": 1,
                "added": ["N-1"],
                "changed": [],
            },
        ],
        "pending": {"added": [], "changed": []},
    }
    root = make_workspace(
        raw_files={"changes.yaml": yaml.safe_dump(changes, allow_unicode=True, sort_keys=False)}
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_history(workspace)
    # 検証
    assert problems == []


def test_find_referrers(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
) -> None:
    """項目・コメントが指すのを検出する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        make_item("D-2", related=[{"to": "D-1", "type": "depends_on"}]),
        make_item("T-1", related=[{"to": "D-1", "type": "for"}]),
        make_item("A-1"),
    )
    write_comments(root, make_comment("C-1", target="A-1"))
    workspace = store.load_workspace(root)
    # 実行
    decision_lines = checker.find_referrers(workspace, "D-1")
    doc_lines = checker.find_referrers(workspace, "A-1")
    # 検証
    assert decision_lines == ["decisions.yaml: D-2: related.depends_on", "tasks.yaml: T-1: related.for"]
    assert doc_lines == ["comments.yaml: C-1: target"]


def test_find_referrers_with_threads(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """取り込み待ちのスレッドだけを検出する（正常系）。"""
    # 準備
    root = make_workspace(make_item("N-1"))
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", taken="2026-10-02T08:00:00+00:00"), target="N-1"),
        make_thread("TH-2", make_post("TH-2-1"), target="N-1", status="closed"),
        make_thread("TH-3", make_post("TH-3-1", author="ai"), target="N-1"),
    )
    workspace = store.load_workspace(root)
    # 実行
    lines = checker.find_referrers(workspace, "N-1")
    # 検証
    assert lines == ["threads.yaml: TH-2: target"]


@pytest.mark.parametrize(
    ("raw_files", "expected_files"),
    [
        pytest.param(
            {
                "comments.yaml": (
                    "seq: 1\nitems:\n  - id: C-1\n    target: D-1\n"
                    "    created: 2026-10-01T00:00:00+00:00\n"
                )
            },
            {"comments.yaml"},
            id="comments_body_removed",
        ),
        pytest.param({"drafts.yaml": "items: [\n"}, {"drafts.yaml"}, id="drafts_unreadable"),
        pytest.param(
            {
                "comments.yaml": (
                    "seq: 1\nitems:\n  - id: C-1\n    target: D-9\n    body: 本文\n"
                    "    created: '2026-10-01T00:00:00+00:00'\n"
                )
            },
            set[str](),
            id="target_removed",
        ),
        pytest.param(dict[str, str](), set[str](), id="no_files"),
    ],
)
def test_check_comments(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    raw_files: dict[str, str],
    expected_files: set[str],
) -> None:
    """崩れたファイルだけを schema にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), raw_files=raw_files)
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_comments(workspace)
    # 検証
    assert {problem.file for problem in problems} == expected_files
    assert all(problem.kind == "schema" and problem.id is None for problem in problems)


def test_check_embedded_files(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """無いファイルだけを検出する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.mark.md"),
        bodies={
            "A-1.mark.md": (
                "![a](../files/clip.mp4)\n\n"
                "![b](../files/missing.mp4)\n\n"
                "![c](../files/sub/x%20y.png#t=1)\n"
            )
        },
    )
    files = root / "files"
    (files / "sub").mkdir(parents=True)
    (files / "clip.mp4").write_bytes(b"mp4")
    (files / "sub" / "x y.png").write_bytes(b"png")
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_embedded_files(workspace)
    # 検証
    assert problems == [
        store.Problem(
            kind="missing_file",
            file="../docs/A-1.mark.md",
            id="A-1",
            key=None,
            detail="../files/missing.mp4",
        )
    ]


def test_check_embedded_files_when_html_or_missing_body(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """HTML の本文と無い本文は確認しない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.html"),
        make_item("A-2", body="../docs/A-2.mark.md"),
        bodies={"A-1.html": '<img src="../files/missing.png">\n'},
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker._check_embedded_files(workspace)
    # 検証
    assert problems == []


@pytest.mark.parametrize(
    ("markdown", "expected"),
    [
        pytest.param(
            '![a](../files/a.mp4) ![b](<../files/b c.png> "t")',
            ["../files/a.mp4", "../files/b c.png"],
            id="relative",
        ),
        pytest.param("```\n![x](../files/x.png)\n```\n", [], id="fence"),
        pytest.param("`![y](../files/y.png)`", [], id="inline_code"),
        pytest.param("前の段落\n\n    ![z](../files/z.png)\n", [], id="indented_code"),
        pytest.param(
            "![u](https://example.com/u.png) ![d](data:image/png;base64,AA) ![r](/r.png)",
            [],
            id="absolute",
        ),
    ],
)
def test_embedded_paths(markdown: str, expected: list[str]) -> None:
    """コードの外部の相対パスだけを取得する（正常系）。"""
    # 準備
    # 実行
    paths = checker.embedded_paths(markdown)
    # 検証
    assert paths == expected


def test_include_marker_paths() -> None:
    """全体・見出し・行の範囲のマーカーのパスを、`#` 以降を除いて記載した順に重なりを除いて取得する（正常系）。"""
    # 準備
    markdown = (
        '<!-- include: {"path": "../files/prompt.txt"} -->\n\n'
        '<!-- include: {"path": "parts/a.mark.md#決め方"} -->\n\n'
        '<!-- include: {"path": "../files/prompt.txt", "lines": "2-4"} -->\n'
    )
    # 実行
    paths = checker.include_marker_paths(markdown)
    # 検証
    assert paths == ["../files/prompt.txt", "parts/a.mark.md"]


def test_include_marker_paths_when_code() -> None:
    """コードの中のマーカーと JSON として読めないマーカーは検出しない（正常系）。"""
    # 準備
    markdown = (
        '```\n<!-- include: {"path": "../files/fence.txt"} -->\n```\n\n'
        '前の段落\n\n    <!-- include: {"path": "../files/indented.txt"} -->\n\n'
        '`<!-- include: {"path": "../files/inline.txt"} -->`\n\n'
        "<!-- include: {path} -->\n"
    )
    # 実行
    paths = checker.include_marker_paths(markdown)
    # 検証
    assert paths == []


_MARKER = '<!-- include: {"path": "../files/a.txt"} -->'


@pytest.mark.parametrize(
    ("markdown", "expected"),
    [
        pytest.param(_MARKER, [(1, True)], id="only"),
        pytest.param(f"- {_MARKER}", [(1, True)], id="list"),
        pytest.param(f"> {_MARKER}", [(1, True)], id="quote"),
        pytest.param(f"段落\n{_MARKER}", [(2, True)], id="paragraph"),
        pytest.param(f"文 {_MARKER} 文", [(1, False)], id="inline"),
        pytest.param(f"{_MARKER} 文", [(1, False)], id="followed"),
        pytest.param(f"{_MARKER}{_MARKER}", [(1, False), (1, False)], id="two"),
        pytest.param(f"<div>\n{_MARKER}\n</div>", [(2, False)], id="html"),
        pytest.param(f"<div>\n\n{_MARKER}\n\n</div>", [(3, True)], id="html-blank"),
        pytest.param(f"| 列 |\n| --- |\n| {_MARKER} |", [(3, False)], id="table"),
        pytest.param(f"- `prompt` {_MARKER}", [(1, False)], id="after-code"),
    ],
)
def test_include_markers(markdown: str, expected: list[tuple[int, bool]]) -> None:
    """描いた結果に警告が出る位置のマーカーのみを単独とする（正常系）。"""
    # 実行
    markers = checker.include_markers(markdown)
    # 検証
    assert [(marker.line, marker.sole) for marker in markers] == expected
    assert {marker.path for marker in markers} == {"../files/a.txt"}


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        pytest.param("<!-- a -->", True, id="only"),
        pytest.param("> 1. <!-- a -->  ", True, id="quote-list"),
        pytest.param("<!-- a --> b", False, id="followed"),
        pytest.param("<!-- a --><!-- b -->", False, id="two"),
        pytest.param("<!--", False, id="open"),
        pytest.param("", False, id="empty"),
    ],
)
def test_is_sole_marker_line(line: str, *, expected: bool) -> None:
    """コメント 1 つのみの行を見分ける（正常系）。"""
    # 実行
    sole = checker.is_sole_marker_line(line)
    # 検証
    assert sole is expected


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        pytest.param("docs/a.mark.md", True, id="md"),
        pytest.param("docs/a.MD", True, id="upper"),
        pytest.param("files/a.markdown", True, id="markdown"),
        pytest.param("files/md.txt", False, id="text"),
    ],
)
def test_is_markdown_path(path: str, *, expected: bool) -> None:
    """拡張子の大文字と小文字を区別しない（正常系）。"""
    # 実行
    result = checker.is_markdown_path(path)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("marker_path", "path", "kind", "text"),
    [
        pytest.param("../files/a.txt", "files/a.txt", "ok", "文\n", id="files"),
        pytest.param("parts/b.mark.md", "docs/parts/b.mark.md", "ok", "部分\n", id="docs"),
        pytest.param("../evidence/a.md", "evidence/a.md", "missing", "", id="other-folder"),
        pytest.param("../../a.md", "../a.md", "missing", "", id="outside"),
        pytest.param("none.md", "docs/none.md", "missing", "", id="missing"),
        pytest.param("../files/a.png", "files/a.png", "not_text", "", id="image"),
    ],
)
def test_resolve_include(
    make_workspace: MakeWorkspace, make_item: MakeItem, marker_path: str, path: str, kind: str, text: str
) -> None:
    """プレビューと同じ範囲で取り込み先を解決する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    for folder in ("evidence", "files", "docs/parts"):
        (root / folder).mkdir()
    (root / "files/a.txt").write_text("文\n", encoding="utf-8")
    (root / "files/a.png").write_bytes(b"\x89PNG\r\n")
    (root / "docs/parts/b.mark.md").write_text("部分\n", encoding="utf-8")
    (root / "evidence/a.md").write_text("根拠\n", encoding="utf-8")
    (root.parent / "a.md").write_text("外部\n", encoding="utf-8")
    # 実行
    target = checker.resolve_include(root, "docs/A-1.mark.md", marker_path)
    # 検証
    assert (target.path, target.kind, target.text) == (path, kind, text)


def test_check_glossary_tables(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """写さない表・行を問題にする（正常系）。"""
    # 準備
    marker = '<!-- glossary: {"term": {"column": "スキル"}, "meaning": {"column": "説明"}} -->'
    table = "\n\n| スキル | 説明 |\n| --- | --- |\n| 眠気 | 眠くする |\n\n<!-- /glossary -->\n"
    other = "\n\n| スキル | 意味 |\n| --- | --- |\n| 加速 | 速くする |\n\n<!-- /glossary -->\n"
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.mark.md"),
        make_item("A-2", body="../docs/A-2.mark.md"),
        make_item("A-3", body="../docs/A-3.mark.md"),
        bodies={"A-1.mark.md": marker + table, "A-2.mark.md": marker + table, "A-3.mark.md": marker + other},
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = [problem for problem in checker.check_workspace(workspace) if problem.kind == "glossary_table"]
    # 検証
    assert [(problem.id, problem.file, problem.key, problem.detail) for problem in problems] == [
        ("A-2", "docs/A-2.mark.md", "glossary[1]", "眠気 は A-1 の表の行と重なります"),
        ("A-3", "docs/A-3.mark.md", "glossary[1]", "列がありません: 説明"),
    ]


def test_check_workspace_when_claude_md_thread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """取り込み待ちの CLAUDE.md へ向けたスレッドは壊れた参照にしない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", read=False), target="local-rule"),
        make_thread("TH-2", make_post("TH-2-1", read=False), target="workspace-rule"),
        make_thread("TH-3", make_post("TH-3-1", read=False), target="claude-md:/a/CLAUDE.md"),
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = checker.check_workspace(workspace)
    # 検証
    assert problems == []


def _related_type_enum(node: object) -> set[str] | None:
    """`$comment` が `CHECK_RULE_COMMENT` の部分スキーマの中の `type` の `enum` を返却する。無ければ None。"""
    if store.is_dict(node):
        properties = node.get("properties")
        if node.get("$comment") == store.CHECK_RULE_COMMENT and store.is_dict(properties) and "type" in properties:
            return {str(value) for value in store.as_list(store.as_dict(properties["type"])["enum"])}
        for value in node.values():
            found = _related_type_enum(value)
            if found is not None:
                return found
    return None


@pytest.mark.parametrize("kind", [pytest.param(kind, id=kind) for kind in kinds.KINDS])
def test_ref_rules_match_schema_related_types(kind: kinds.Kind) -> None:
    """種類ごとのスキーマの related[].type の並びが REF_RULES と同じ（正常系）。"""
    # 準備
    schema = cast("object", json.loads((store.SCHEMA_DIR / kinds.KINDS[kind].schema).read_text(encoding="utf-8")))
    allowed = {key.removeprefix("related.") for rule_kind, key in checker.REF_RULES if rule_kind == kind and key.startswith("related.")}
    # 実行
    enum = _related_type_enum(schema)
    # 検証
    assert enum == allowed
    assert "see_also" in allowed
