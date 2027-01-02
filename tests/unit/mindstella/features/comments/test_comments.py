"""comments.py（レビュー中のコメントと下書きの読み書き・まとめて送信する）の単体テスト。"""

from __future__ import annotations

import contextlib
import re
from typing import TYPE_CHECKING, cast

import pytest
import yaml

import payload_helpers
from claude_md_helpers import Finder
from json_values import as_dict, as_dicts, as_list, as_str_or_none
from mindstella.features.change_detection.change_detection import accept_written, record_prior
from mindstella.features.comments import comments, locations
from mindstella.shared import errors, store
from mindstella.shared.errors import (
    CommentConflictError,
    CommentInvalidError,
    CommentNotFoundError,
    ItemNotFoundError,
    MindmapError,
    SchemaMismatchError,
    WriteFailedError,
)
from record_helpers import ai_update
from workspace_fixtures import RECORD_DIR, write_yaml

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fixture_types import (
        FailingReplace,
        MakeComment,
        MakeDraft,
        MakeItem,
        MakePost,
        MakeThread,
        MakeWorkspace,
        StartDetector,
        WriteComments,
        WriteDrafts,
        WriteThreads,
    )
    from mindstella.shared.record_types import Item

# now の代わりに返却する日時
FIXED_NOW = "2026-10-05T03:00:00+00:00"

# 項目・コメントに入れる既定の日時
DEFAULT_TIMESTAMP = "2026-10-01T00:00:00+00:00"

# 本文の上限（非機能要件の「送信の本文の長さ」）
MAX_BODY_CHARS = 10000

# 本文の文を指す箇所（A-1 の本文 `A_BODY` の 2 行目の文）
LINE2_LOC = {"kind": "body", "quote": "言い換えたい文", "prefix": "1 行目", "suffix": "3 行目"}

# 本文に無い文を指す箇所
MISSING_LOC = {"kind": "body", "quote": "本文に無い文", "prefix": "", "suffix": ""}

# 資料 A-1 の本文
A_BODY = "1 行目\n言い換えたい文\n3 行目"


def _fixed_now() -> str:
    """今の日時の代わりに、決めた日時を返却する。"""
    return FIXED_NOW


def _unexpected_now() -> str:
    """今の日時を引かない処理で呼ばれたら失敗させる。"""
    msg = "now は呼ばれないはず"
    raise AssertionError(msg)


def _read_comments(root: Path) -> dict[str, object]:
    """ワークスペースの comments.yaml を読み込んで返却する。"""
    return as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "comments.yaml").read_text(encoding="utf-8"))))


def _read_drafts(root: Path) -> list[dict[str, object]]:
    """ワークスペースの drafts.yaml の下書きの並びを返却する（ファイルが無ければ空）。"""
    path = root / RECORD_DIR / "drafts.yaml"
    if not path.exists():
        return []
    return as_dicts(as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))["items"])


def _read_threads(root: Path) -> list[dict[str, object]]:
    """ワークスペースの threads.yaml のスレッドの並びを返却する。"""
    data = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "threads.yaml").read_text(encoding="utf-8"))))
    return as_dicts(data["items"])


def _reply_comment(comment_id: str, thread: str) -> dict[str, object]:
    """スレッドへの返信のレビュー中のコメント（target・loc を持たない）を作る。"""
    return {
        "id": comment_id,
        "thread": thread,
        "body": f"{comment_id}の本文",
        "created": DEFAULT_TIMESTAMP,
    }


# 案 A・B を持つ検討事項の案
TWO_OPTIONS = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]

# 案の選択の前後で比べる記録のファイル
CHOICE_FILES = ("decisions.yaml", "history.yaml", "changes.yaml", "threads.yaml", "comments.yaml")


def _choice_comment(comment_id: str, target: str, key: str) -> dict[str, object]:
    """案の選択のレビュー中のコメント（loc・thread・body を持たない）を作る。"""
    return {
        "id": comment_id,
        "target": target,
        "choice": {"key": key},
        "created": DEFAULT_TIMESTAMP,
    }


def _read_decision(root: Path, decision_id: str) -> dict[str, object]:
    """decisions.yaml から ID の検討事項を読み込む。"""
    data = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "decisions.yaml").read_text(encoding="utf-8"))))
    return next(item for item in as_dicts(data["items"]) if item["id"] == decision_id)


def _read_changes(root: Path) -> dict[str, object]:
    """ワークスペースの書き換えのまとまり（changes.yaml）を読み込む（無ければ空の辞書）。"""
    path = root / RECORD_DIR / "changes.yaml"
    if not path.is_file():
        return {}
    return as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))


def _file_bytes(root: Path, names: tuple[str, ...]) -> dict[str, bytes | None]:
    """記録のフォルダのファイルの中身を名前ごとに返却する（無いファイルは None）。"""
    return {
        name: (path.read_bytes() if (path := root / RECORD_DIR / name).is_file() else None)
        for name in names
    }


def _reply_draft(thread: str, body: str = "下書き") -> dict[str, object]:
    """スレッドへの返信の下書き（target・loc を持たない）を作る。"""
    return {"thread": thread, "body": body, "updated": DEFAULT_TIMESTAMP}


def test_load_comments(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
) -> None:
    """連番の順に読み込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-3"), make_comment("C-1"), seq=3)
    # 実行
    result = comments.load_comments(root)
    # 検証
    assert result.seq == 3
    assert [comment.id for comment in result.items] == ["C-1", "C-3"]


def test_load_comments_when_missing(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """ファイルが無ければ空（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行
    result = comments.load_comments(root)
    # 検証
    assert result == comments.CommentFile(seq=0, items=[])


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("items: [", id="unreadable"),
        pytest.param(
            "seq: 1\nitems:\n  - id: C-1\n    target: D-1\n    created: 2026-10-01T00:00:00+00:00\n",
            id="body_removed",
        ),
    ],
)
def test_load_comments_when_invalid(
    make_workspace: MakeWorkspace, make_item: MakeItem, text: str
) -> None:
    """読み込めない・合わないファイルは読み込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), raw_files={"comments.yaml": text})
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        comments.load_comments(root)
    assert exc_info.value.lines[0].startswith("comments.yaml: ")


@pytest.mark.parametrize(
    ("drafts", "expected_targets"),
    [
        pytest.param(
            [
                {"target": "D-1", "body": "案 A に", "updated": DEFAULT_TIMESTAMP},
                {"body": "全体に", "updated": DEFAULT_TIMESTAMP},
            ],
            ["D-1", None],
            id="with_and_without_target",
        ),
        pytest.param(None, [], id="missing"),
    ],
)
def test_load_drafts(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    write_drafts: WriteDrafts,
    drafts: list[dict[str, object]] | None,
    expected_targets: list[str | None],
) -> None:
    """下書きを読み込む。無ければ空（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    if drafts is not None:
        write_drafts(root, *drafts)
    # 実行
    result = comments.load_drafts(root)
    # 検証
    assert [draft.target for draft in result] == expected_targets


def test_list_review(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_draft: MakeDraft,
    write_comments: WriteComments,
    write_drafts: WriteDrafts,
) -> None:
    """タイトルを付けて下書きと返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", title="問い"))
    no_target = make_comment("C-3")
    del no_target["target"]
    write_comments(root, make_comment("C-1"), make_comment("C-2", target="D-9"), no_target)
    write_drafts(root, make_draft(target="D-1", body="案 B も見たい"))
    workspace = store.load_workspace(root)
    # 実行
    result = comments.list_review(workspace)
    # 検証
    assert [(item["id"], item["target_title"]) for item in payload_helpers.rows(result["items"])] == [
        ("C-1", "問い"),
        ("C-2", None),
        ("C-3", None),
    ]
    assert result["drafts"] == [
        {"target": "D-1", "loc": None, "thread": None, "body": "案 B も見たい"}
    ]


def test_list_review_when_thread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    write_comments: WriteComments,
    write_drafts: WriteDrafts,
) -> None:
    """返信と返信の下書きは返信先を持つ（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, _reply_comment("C-1", "TH-1"))
    write_drafts(root, _reply_draft("TH-1"))
    workspace = store.load_workspace(root)
    # 実行
    result = comments.list_review(workspace)
    # 検証
    reply = payload_helpers.rows(result["items"])[0]
    assert reply["thread"] == "TH-1"
    assert (reply["target"], reply["target_title"], reply["loc"]) == (None, None, None)
    assert [draft["thread"] for draft in payload_helpers.rows(result["drafts"])] == ["TH-1"]


def test_add_comment(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_draft: MakeDraft,
    write_comments: WriteComments,
    write_drafts: WriteDrafts,
) -> None:
    """連番を振って溜め、下書きを削除する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-2"), seq=2)
    write_drafts(root, make_draft(target="D-1"))
    # 実行
    comment, count = comments.add_comment(
        root, {"target": "D-1", "body": "  案 A にする "}, now=_fixed_now
    )
    # 検証
    assert comment == comments.ReviewComment(
        id="C-3", target="D-1", loc=None, body="案 A にする", created=FIXED_NOW
    )
    assert count == 2
    assert _read_comments(root)["seq"] == 3
    assert _read_drafts(root) == []


@pytest.mark.parametrize(
    ("data", "expected_target", "expected_loc"),
    [
        pytest.param(
            {"target": "A-1", "loc": LINE2_LOC, "body": "ここは言い換える"},
            "A-1",
            LINE2_LOC,
            id="location",
        ),
        pytest.param({"body": "全体に目を通した"}, None, None, id="no_target"),
    ],
)
def test_add_comment_when_location_and_no_target(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    data: dict[str, object],
    expected_target: str | None,
    expected_loc: dict[str, object] | None,
) -> None:
    """箇所を持つコメントと項目を指さないコメントを溜める（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": A_BODY})
    # 実行
    comment, _count = comments.add_comment(root, data, now=_fixed_now)
    # 検証
    assert comment.target == expected_target
    assert (
        None if comment.loc is None else locations.location_to_dict(comment.loc)
    ) == expected_loc
    saved = as_dict(as_list(_read_comments(root)["items"])[-1])
    assert saved.get("target") == expected_target
    assert saved.get("loc") == expected_loc


def test_add_comment_when_restore(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
) -> None:
    """削除したコメントを同じ ID と日時で元の並びに戻す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"), make_comment("C-3"), seq=3)
    restored = {
        "id": "C-2",
        "created": "2026-10-05T01:00:00+00:00",
        "target": "D-1",
        "body": "戻すコメント",
    }
    # 実行
    comments.add_comment(root, restored, now=_unexpected_now)
    # 検証
    saved = _read_comments(root)
    assert saved["seq"] == 3
    assert [(item["id"], item["created"]) for item in as_dicts(saved["items"])] == [
        ("C-1", DEFAULT_TIMESTAMP),
        ("C-2", "2026-10-05T01:00:00+00:00"),
        ("C-3", DEFAULT_TIMESTAMP),
    ]


@pytest.mark.parametrize(
    ("data", "expected_error"),
    [
        pytest.param({"target": "D-99", "body": "本文"}, ItemNotFoundError, id="target_missing"),
        pytest.param(
            {
                "target": "A-1",
                "loc": MISSING_LOC,
                "body": "本文",
            },
            CommentConflictError,
            id="location_stale",
        ),
        pytest.param(
            {"id": "C-1", "created": DEFAULT_TIMESTAMP, "target": "D-1", "body": "本文"},
            CommentConflictError,
            id="restore_existing_id",
        ),
        pytest.param(
            {"id": "C-9", "created": DEFAULT_TIMESTAMP, "target": "D-1", "body": "本文"},
            CommentConflictError,
            id="restore_beyond_seq",
        ),
    ],
)
def test_add_comment_when_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    data: dict[str, object],
    expected_error: type[MindmapError],
) -> None:
    """無い項目・合わない箇所・使用できない ID は溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("A-1"), bodies={"A-1.mark.md": A_BODY})
    write_comments(root, make_comment("C-1"), seq=3)
    before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    # 実行・検証
    with pytest.raises(expected_error):
        comments.add_comment(root, data, now=_fixed_now)
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == before


def test_add_comment_when_write_fails(
    monkeypatch: pytest.MonkeyPatch,
    failing_replace: FailingReplace,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
) -> None:
    """置き換えに失敗したら前のコメントを残す（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"))
    before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    monkeypatch.setattr(comments.os, "replace", failing_replace("comments.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        comments.add_comment(root, {"target": "D-1", "body": "本文"}, now=_fixed_now)
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == before
    assert list(root.rglob("*.tmp")) == []


def test_add_comment_when_reply(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_draft: MakeDraft,
    make_thread: MakeThread,
    write_drafts: WriteDrafts,
    write_threads: WriteThreads,
) -> None:
    """オープンのスレッドへの返信を溜め、そのスレッドの下書きを削除する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    write_drafts(root, _reply_draft("TH-1"), make_draft(target="D-1"))
    threads_before = (root / RECORD_DIR / "threads.yaml").read_bytes()
    # 実行
    comment, _count = comments.add_comment(
        root, {"thread": "TH-1", "body": "了解"}, now=_fixed_now
    )
    # 検証
    assert comment.thread == "TH-1"
    saved = as_dict(as_list(_read_comments(root)["items"])[-1])
    assert ("target" in saved, "loc" in saved) == (False, False)
    assert [draft.get("target") for draft in _read_drafts(root)] == ["D-1"]
    assert (root / RECORD_DIR / "threads.yaml").read_bytes() == threads_before


@pytest.mark.parametrize(
    ("thread_id", "error_name", "message"),
    [
        pytest.param("TH-9", "ThreadNotFoundError", "TH-9", id="not_found"),
        pytest.param("TH-2", "CommentConflictError", "クローズ", id="closed"),
    ],
)
def test_add_comment_when_reply_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    thread_id: str,
    error_name: str,
    message: str,
) -> None:
    """無いスレッド・クローズのスレッドへの返信は溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-2", status="closed"))
    # 実行・検証
    with pytest.raises(cast("type[Exception]", getattr(errors, error_name)), match=message):
        comments.add_comment(root, {"thread": thread_id, "body": "x"}, now=_fixed_now)
    assert not (root / RECORD_DIR / "comments.yaml").exists()


@pytest.mark.parametrize(
    ("comment_id", "data", "expected_items"),
    [
        pytest.param(
            "C-1",
            {"body": " 案 A に決める "},
            [
                {
                    "id": "C-1",
                    "target": "D-1",
                    "body": "案 A に決める",
                    "created": DEFAULT_TIMESTAMP,
                },
                {
                    "id": "C-2",
                    "target": "A-1",
                    "loc": LINE2_LOC,
                    "body": "C-2の本文",
                    "created": DEFAULT_TIMESTAMP,
                },
            ],
            id="body",
        ),
        pytest.param(
            "C-2",
            {"loc": None},
            [
                {
                    "id": "C-1",
                    "target": "D-1",
                    "body": "C-1の本文",
                    "created": DEFAULT_TIMESTAMP,
                },
                {
                    "id": "C-2",
                    "target": "A-1",
                    "body": "C-2の本文",
                    "created": DEFAULT_TIMESTAMP,
                },
            ],
            id="detach_location",
        ),
    ],
)
def test_update_comment(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    comment_id: str,
    data: dict[str, object],
    expected_items: list[dict[str, object]],
) -> None:
    """本文を修正する・箇所を解除（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("A-1"), bodies={"A-1.mark.md": A_BODY})
    write_comments(
        root, make_comment("C-1"), make_comment("C-2", target="A-1", loc=LINE2_LOC), seq=2
    )
    # 実行
    result = comments.update_comment(root, comment_id, data)
    # 検証
    assert result.id == comment_id
    saved = _read_comments(root)
    assert saved["seq"] == 2
    assert saved["items"] == expected_items


@pytest.mark.parametrize(
    ("comment_id", "data", "expected_error"),
    [
        pytest.param("C-1", {}, CommentInvalidError, id="empty"),
        pytest.param("C-1", {"body": "  "}, CommentInvalidError, id="blank_body"),
        pytest.param("C-1", {"loc": {"kind": "body"}}, CommentInvalidError, id="loc_not_null"),
        pytest.param("C-9", {"body": "x"}, CommentNotFoundError, id="not_found"),
    ],
)
def test_update_comment_when_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    comment_id: str,
    data: dict[str, object],
    expected_error: type[MindmapError],
) -> None:
    """構造の誤りと無い ID は修正しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"))
    before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    # 実行・検証
    with pytest.raises(expected_error):
        comments.update_comment(root, comment_id, data)
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == before


def test_delete_comment(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
) -> None:
    """削除して中身と件数を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"), make_comment("C-2"), make_comment("C-3"), seq=3)
    # 実行
    deleted, count = comments.delete_comment(root, "C-2")
    # 検証
    assert deleted.id == "C-2"
    assert count == 2
    saved = _read_comments(root)
    assert saved["seq"] == 3
    assert [item["id"] for item in as_dicts(saved["items"])] == ["C-1", "C-3"]


def test_delete_comment_when_not_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
) -> None:
    """無い ID は削除しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"))
    # 実行・検証
    with pytest.raises(CommentNotFoundError, match="C-9"):
        comments.delete_comment(root, "C-9")


def test_save_draft(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_draft: MakeDraft,
    write_drafts: WriteDrafts,
) -> None:
    """向けた先ごとに上書きする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    located = make_draft(target="D-1", loc=LINE2_LOC, body="箇所の下書き")
    write_drafts(root, make_draft(target="D-1", body="案 A に"), located)
    # 実行
    comments.save_draft(root, {"target": "D-1", "body": "案 B も見たい"}, now=_fixed_now)
    # 検証
    assert _read_drafts(root) == [
        located,
        {"target": "D-1", "body": "案 B も見たい", "updated": FIXED_NOW},
    ]


def test_save_draft_when_empty(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_draft: MakeDraft,
    write_drafts: WriteDrafts,
) -> None:
    """空の本文はその向けた先を削除する。項目が無くても削除できる（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_drafts(root, make_draft(target="D-9"))
    # 実行
    comments.save_draft(root, {"target": "D-9", "body": ""}, now=_fixed_now)
    # 検証
    assert _read_drafts(root) == []


@pytest.mark.parametrize(
    ("data", "expected_error"),
    [
        pytest.param({"target": "D-1"}, CommentInvalidError, id="body_missing"),
        pytest.param(
            {"target": "D-1", "body": "あ" * (MAX_BODY_CHARS + 1)},
            CommentInvalidError,
            id="body_too_long",
        ),
        pytest.param({"loc": LINE2_LOC, "body": "x"}, CommentInvalidError, id="loc_without_target"),
        pytest.param({"target": "D-99", "body": "x"}, ItemNotFoundError, id="target_missing"),
    ],
)
def test_save_draft_when_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    data: dict[str, object],
    expected_error: type[MindmapError],
) -> None:
    """構造の誤りと無い項目への下書きは保たない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行・検証
    with pytest.raises(expected_error):
        comments.save_draft(root, data, now=_fixed_now)
    assert not (root / RECORD_DIR / "drafts.yaml").exists()


def test_save_draft_when_thread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_drafts: WriteDrafts,
    write_threads: WriteThreads,
) -> None:
    """スレッドごとに保ち、クローズのスレッドへも保つ（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"), make_thread("TH-2", status="closed"))
    write_drafts(root, _reply_draft("TH-1", "了解"))
    # 実行
    comments.save_draft(root, {"thread": "TH-1", "body": "了解した"}, now=_fixed_now)
    comments.save_draft(root, {"thread": "TH-2", "body": "追記"}, now=_fixed_now)
    # 検証
    saved = _read_drafts(root)
    assert {draft["thread"]: draft["body"] for draft in saved} == {
        "TH-1": "了解した",
        "TH-2": "追記",
    }
    assert len(saved) == 2
    assert all("target" not in draft and "loc" not in draft for draft in saved)


@pytest.mark.parametrize(
    ("data", "error_name", "message"),
    [
        pytest.param({"thread": "TH-9", "body": "x"}, "ThreadNotFoundError", "TH-9", id="not_found"),
        pytest.param(
            {"thread": "TH-1", "target": "D-1", "body": "x"},
            "CommentInvalidError",
            "thread",
            id="with_target",
        ),
    ],
)
def test_save_draft_when_thread_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    data: dict[str, object],
    error_name: str,
    message: str,
) -> None:
    """無いスレッドと、項目と一緒に引き渡したスレッドは保たない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    # 実行・検証
    with pytest.raises(cast("type[Exception]", getattr(errors, error_name)), match=message):
        comments.save_draft(root, data, now=_fixed_now)
    assert not (root / RECORD_DIR / "drafts.yaml").exists()


def test_send_comments(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
) -> None:
    """チェックしたものだけを溜めた順に送信し、新規スレッドを作成する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("A-1"), bodies={"A-1.mark.md": A_BODY})
    no_target = make_comment("C-3")
    del no_target["target"]
    write_comments(
        root,
        make_comment("C-1"),
        make_comment("C-2", target="A-1", loc=LINE2_LOC),
        no_target,
    )
    decisions_before = (root / RECORD_DIR / "decisions.yaml").read_bytes()
    docs_before = (root / RECORD_DIR / "docs.yaml").read_bytes()
    # 実行
    sent, sent_comments = comments.send_comments(root, {"ids": ["C-2", "C-1"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    # 検証
    assert sent == FIXED_NOW
    assert [(item.comment, item.thread, item.post) for item in sent_comments] == [
        ("C-1", "TH-1", "TH-1-1"),
        ("C-2", "TH-2", "TH-2-1"),
    ]
    saved = _read_threads(root)
    assert [(thread["id"], thread["status"], thread["target"]) for thread in saved] == [
        ("TH-1", "open", "D-1"),
        ("TH-2", "open", "A-1"),
    ]
    assert saved[1]["loc"] == LINE2_LOC
    assert [as_dicts(thread["posts"])[0]["comment"] for thread in saved] == ["C-1", "C-2"]
    assert [item["id"] for item in as_dicts(_read_comments(root)["items"])] == ["C-3"]
    assert (root / RECORD_DIR / "decisions.yaml").read_bytes() == decisions_before
    assert (root / RECORD_DIR / "docs.yaml").read_bytes() == docs_before


def test_send_comments_when_reply(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_comments: WriteComments,
    write_drafts: WriteDrafts,
    write_threads: WriteThreads,
) -> None:
    """返信をスレッドの末尾に追加し、そのスレッドの下書きを削除する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1"), make_post("TH-1-2")))
    write_comments(root, _reply_comment("C-1", "TH-1"))
    write_drafts(root, _reply_draft("TH-1"))
    # 実行
    _sent, sent_comments = comments.send_comments(root, {"ids": ["C-1"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    # 検証
    assert [(item.comment, item.thread, item.post) for item in sent_comments] == [
        ("C-1", "TH-1", "TH-1-3")
    ]
    reply = as_dict(as_list(_read_threads(root)[0]["posts"])[2])
    assert (reply["author"], reply["read"], reply["taken"]) == ("user", False, None)
    assert _read_drafts(root) == []


@pytest.mark.parametrize(
    ("data", "expected_error", "expected_message"),
    [
        pytest.param({"ids": []}, CommentInvalidError, "ids", id="empty"),
        pytest.param({"ids": ["C-1", "C-1"]}, CommentInvalidError, "ids", id="duplicated"),
        pytest.param({"ids": ["C-1", "C-9"]}, CommentNotFoundError, "C-9", id="not_found"),
    ],
)
def test_send_comments_when_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    data: dict[str, object],
    expected_error: type[MindmapError],
    expected_message: str,
) -> None:
    """構造の誤り・無い ID は何も送信しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"))
    before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    # 実行・検証
    with pytest.raises(expected_error, match=expected_message):
        comments.send_comments(root, data, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    assert not (root / RECORD_DIR / "threads.yaml").exists()
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == before


def test_send_comments_when_stale(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_thread: MakeThread,
    write_comments: WriteComments,
    write_threads: WriteThreads,
) -> None:
    """送信できないコメントを全て返却し、何も送信しない（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"), make_item("A-1"), bodies={"A-1.mark.md": "1 行目\n2 行目\n3 行目"}
    )
    write_threads(root, make_thread("TH-2", status="closed"))
    write_comments(
        root,
        make_comment("C-1"),
        make_comment("C-2", target="A-1", loc=MISSING_LOC),
        make_comment("C-3", target="D-9"),
        _reply_comment("C-4", "TH-2"),
        _reply_comment("C-5", "TH-9"),
    )
    comments_before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    threads_before = (root / RECORD_DIR / "threads.yaml").read_bytes()
    # 実行・検証
    with pytest.raises(CommentConflictError) as exc_info:
        comments.send_comments(root, {"ids": ["C-1", "C-2", "C-3", "C-4", "C-5"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    stale = exc_info.value.stale
    assert [comment_id for comment_id, _reason in stale] == ["C-2", "C-3", "C-4", "C-5"]
    assert all(reason for _comment_id, reason in stale)
    assert "クローズ" in dict(stale)["C-4"]
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == comments_before
    assert (root / RECORD_DIR / "threads.yaml").read_bytes() == threads_before


def test_send_comments_when_already_sent(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_comments: WriteComments,
    write_threads: WriteThreads,
) -> None:
    """既に追加してあるコメントは確認せずにレビュー中から除外する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1", make_post("TH-1-1"), make_post("TH-1-2", comment="C-1"), status="closed"
        ),
    )
    write_comments(root, _reply_comment("C-1", "TH-1"))
    threads_before = (root / RECORD_DIR / "threads.yaml").read_bytes()
    # 実行
    _sent, sent_comments = comments.send_comments(root, {"ids": ["C-1"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    # 検証
    assert [(item.comment, item.thread, item.post) for item in sent_comments] == [
        ("C-1", "TH-1", "TH-1-2")
    ]
    assert (root / RECORD_DIR / "threads.yaml").read_bytes() == threads_before
    assert _read_comments(root)["items"] == []


def test_send_comments_when_comments_write_fails(
    monkeypatch: pytest.MonkeyPatch,
    failing_replace: FailingReplace,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_thread: MakeThread,
    write_comments: WriteComments,
    write_threads: WriteThreads,
) -> None:
    """レビュー中を書き込めなければスレッドを書き戻す（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    write_comments(root, make_comment("C-1"))
    threads_before = (root / RECORD_DIR / "threads.yaml").read_bytes()
    comments_before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    monkeypatch.setattr(comments.os, "replace", failing_replace("comments.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        comments.send_comments(root, {"ids": ["C-1"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    assert (root / RECORD_DIR / "threads.yaml").read_bytes() == threads_before
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == comments_before


@pytest.mark.parametrize(
    ("data", "expected_key"),
    [
        pytest.param({"target": "D-1"}, "body", id="body_missing"),
        pytest.param({"body": "  "}, "body", id="body_blank"),
        pytest.param({"body": "あ" * (MAX_BODY_CHARS + 1)}, "body", id="body_too_long"),
        pytest.param({"body": 1}, "body", id="body_not_string"),
        pytest.param({"target": 1, "body": "x"}, "target", id="target_not_string"),
        pytest.param({"loc": LINE2_LOC, "body": "x"}, "target", id="loc_without_target"),
        pytest.param({"id": "C-2", "body": "x"}, "created", id="id_without_created"),
        pytest.param(
            {"id": "X-1", "created": DEFAULT_TIMESTAMP, "body": "x"}, "id", id="id_wrong_form"
        ),
        pytest.param({"thread": 1, "body": "x"}, "thread", id="thread_not_string"),
        pytest.param(
            {"thread": "TH-1", "target": "D-1", "body": "x"}, "thread", id="thread_with_target"
        ),
        pytest.param(
            {"thread": "TH-1", "target": "D-1", "loc": LINE2_LOC, "body": "x"},
            "thread",
            id="thread_with_target_and_loc",
        ),
        pytest.param({"target": "D-1", "choice": "B"}, "choice", id="choice_not_object"),
        pytest.param({"choice": {"key": "B"}}, "choice", id="choice_without_target"),
        pytest.param(
            {"target": "A-1", "loc": LINE2_LOC, "choice": {"key": "B"}},
            "choice",
            id="choice_with_loc",
        ),
        pytest.param({"thread": "TH-1", "choice": {"key": "B"}}, "choice", id="choice_with_thread"),
        pytest.param(
            {"target": "D-1", "choice": {"key": "B"}, "body": "x"}, "body", id="choice_with_body"
        ),
    ],
)
def test_parse_comment_input_when_invalid(data: dict[str, object], expected_key: str) -> None:
    """構造の誤りを検出する（異常系）。"""
    # 実行・検証
    with pytest.raises(CommentInvalidError) as exc_info:
        comments._parse_comment_input(data)
    assert str(exc_info.value).startswith(expected_key)


def test_parse_comment_input_when_boundary() -> None:
    """ちょうど上限の本文を受ける（正常系）。"""
    # 準備
    body = " " + "あ" * MAX_BODY_CHARS + " "
    # 実行
    result = comments._parse_comment_input({"body": body})
    # 検証
    assert result.body is not None
    assert len(result.body) == MAX_BODY_CHARS


# ===== 送信した項目の確認済み =====


def _history_rows(root: Path) -> dict[str, object]:
    """`history.yaml` の `items` を読み込む（無ければ空の辞書）。"""
    path = root / RECORD_DIR / "history.yaml"
    if not path.is_file():
        return {}
    return as_dict(as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))["items"])


# ===== 案の選択 =====


def test_add_comment_when_choice(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_draft: MakeDraft,
    write_drafts: WriteDrafts,
) -> None:
    """案の選択を溜め、検討事項と下書きは変えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=TWO_OPTIONS))
    write_drafts(root, make_draft(target="D-1"))
    before = _file_bytes(root, ("decisions.yaml", "drafts.yaml"))
    # 実行
    comment, _count = comments.add_comment(
        root, {"target": "D-1", "choice": {"key": "B"}}, now=_fixed_now
    )
    # 検証
    assert (comment.choice, comment.body) == ("B", None)
    saved = as_dict(as_list(_read_comments(root)["items"])[-1])
    assert saved["choice"] == {"key": "B"}
    assert ("loc" in saved, "thread" in saved, "body" in saved) == (False, False, False)
    assert _file_bytes(root, ("decisions.yaml", "drafts.yaml")) == before


def test_add_comment_when_choice_with_body(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """本文を添えた案の選択は溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=TWO_OPTIONS))
    # 実行・検証
    with pytest.raises(CommentInvalidError, match="body"):
        comments.add_comment(
            root, {"target": "D-1", "choice": {"key": "A"}, "body": "費用を優先する"}, now=_fixed_now
        )
    assert not (root / RECORD_DIR / "comments.yaml").exists()


@pytest.mark.parametrize(
    ("data", "messages"),
    [
        pytest.param({"target": "D-2", "choice": {"key": "A"}}, ["D-2"], id="decided"),
        pytest.param({"target": "D-1", "choice": {"key": "Z"}}, ["Z"], id="missing_option"),
        pytest.param(
            {"target": "D-3", "choice": {"key": "B"}}, ["D-3", "C-1"], id="already_chosen"
        ),
        pytest.param({"target": "A-1", "choice": {"key": "A"}}, ["A-1"], id="not_decision"),
    ],
)
def test_add_comment_when_choice_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    write_comments: WriteComments,
    data: dict[str, object],
    messages: list[str],
) -> None:
    """選べない検討事項・案に無い記号・同じ検討事項への 2 件目は溜めない（異常系）。"""
    # 準備（D-3 は D-1 と同じ未決定の検討事項で、案の選択 C-1 を持つ）
    root = make_workspace(
        make_item("D-1", options=TWO_OPTIONS),
        make_item("D-2", status="決定済み", options=[{"key": "A", "content": "案 A", "adopted": True}]),
        make_item("D-3", options=TWO_OPTIONS),
        make_item("A-1"),
        bodies={"A-1.mark.md": A_BODY},
    )
    write_comments(root, _choice_comment("C-1", "D-3", "A"))
    before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    # 実行・検証
    with pytest.raises(CommentConflictError) as exc_info:
        comments.add_comment(root, data, now=_fixed_now)
    assert all(message in str(exc_info.value) for message in messages)
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == before


def test_update_comment_when_choice(
    make_workspace: MakeWorkspace, make_item: MakeItem, write_comments: WriteComments
) -> None:
    """案の選択を選び直す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=TWO_OPTIONS))
    write_comments(root, _choice_comment("C-1", "D-1", "A"))
    decisions_before = (root / RECORD_DIR / "decisions.yaml").read_bytes()
    # 実行
    result = comments.update_comment(root, "C-1", {"choice": {"key": "B"}})
    # 検証
    assert (result.target, result.choice, result.body) == ("D-1", "B", None)
    saved = as_dict(as_list(_read_comments(root)["items"])[0])
    assert saved["choice"] == {"key": "B"}
    assert "body" not in saved
    assert (root / RECORD_DIR / "decisions.yaml").read_bytes() == decisions_before


@pytest.mark.parametrize(
    ("comment_id", "data", "expected_error", "message"),
    [
        pytest.param(
            "C-1", {"choice": {"key": "Z"}}, CommentConflictError, "案 Z", id="missing_option"
        ),
        pytest.param(
            "C-2", {"choice": {"key": "A"}}, CommentInvalidError, "案の選択", id="choice_to_comment"
        ),
        pytest.param("C-1", {"body": "x"}, CommentInvalidError, "body", id="body_to_choice"),
        pytest.param("C-1", {"body": None}, CommentInvalidError, "body", id="null_body_to_choice"),
    ],
)
def test_update_comment_when_choice_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    comment_id: str,
    data: dict[str, object],
    expected_error: type[MindmapError],
    message: str,
) -> None:
    """案に無い記号、案の選択でないコメントへの choice、案の選択への body は書き換えない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=TWO_OPTIONS))
    write_comments(root, _choice_comment("C-1", "D-1", "A"), make_comment("C-2"))
    before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    # 実行・検証
    with pytest.raises(expected_error, match=message):
        comments.update_comment(root, comment_id, data)
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == before


def test_delete_comment_when_choice(
    make_workspace: MakeWorkspace, make_item: MakeItem, write_comments: WriteComments
) -> None:
    """案の選択を削除すると、選んだ案の記号つきで返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=TWO_OPTIONS))
    write_comments(root, _choice_comment("C-1", "D-1", "B"))
    # 実行
    deleted, count = comments.delete_comment(root, "C-1")
    # 検証
    assert (deleted.choice, count) == ("B", 0)
    assert _read_comments(root)["items"] == []


def test_send_comments_when_choices(
    make_workspace: MakeWorkspace, make_item: MakeItem, write_comments: WriteComments
) -> None:
    """案の選択を検討事項の利用者の選択へ移し、スレッドは作らない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", options=TWO_OPTIONS), make_item("D-2", options=TWO_OPTIONS)
    )
    write_comments(
        root,
        _choice_comment("C-1", "D-1", "B"),
        _choice_comment("C-2", "D-2", "B"),
    )
    sets_before = len(as_list(_read_changes(root).get("sets", [])))
    # 実行
    _sent, items = comments.send_comments(root, {"ids": ["C-1", "C-2"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    # 検証
    assert [(item.comment, item.decision, item.thread, item.post) for item in items] == [
        ("C-1", "D-1", None, None),
        ("C-2", "D-2", None, None),
    ]
    first, second = _read_decision(root, "D-1"), _read_decision(root, "D-2")
    assert first["user_choice"] == {"key": "B", "at": FIXED_NOW}
    assert second["user_choice"] == {"key": "B", "at": FIXED_NOW}
    assert (first["status"], second["status"]) == ("未決定", "未決定")
    assert not (root / RECORD_DIR / "threads.yaml").exists()
    assert _read_comments(root)["items"] == []
    changes = _read_changes(root)
    assert len(as_list(changes["sets"])) == sets_before + 1
    assert (as_dicts(changes["sets"])[0]["summary"], as_dicts(changes["sets"])[0]["by"]) == ("画面からの案の選択", "user")
    rows = _history_rows(root)
    for decision_id in ("D-1", "D-2"):
        assert as_dict(as_dicts(as_dict(rows[decision_id])["history"])[-1]["before"]).get("user_choice") is None


def test_send_comments_when_choices_and_posts(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
) -> None:
    """案の選択とスレッドへの書き込みを一緒に送信し、まだまとめていない変更は先にまとまりにする（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", options=TWO_OPTIONS), make_item("D-2"), make_item("T-1")
    )
    ai_update(root, "T-1", {"status": "進行中"}, now=_fixed_now)
    write_comments(root, _choice_comment("C-1", "D-1", "B"), make_comment("C-2", target="D-2"))
    sets_before = len(as_list(_read_changes(root).get("sets", [])))
    # 実行
    _sent, items = comments.send_comments(root, {"ids": ["C-1", "C-2"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    # 検証
    assert [(item.comment, item.decision, item.thread, item.post) for item in items] == [
        ("C-1", "D-1", None, None),
        ("C-2", None, "TH-1", "TH-1-1"),
    ]
    sets = _read_changes(root)["sets"]
    assert len(as_list(sets)) == sets_before + 2
    assert as_dicts(sets)[0]["summary"] == "画面からの案の選択"
    assert as_dicts(sets)[1]["changed"] == ["T-1"]


def test_send_comments_when_choice_same(
    make_workspace: MakeWorkspace, make_item: MakeItem, write_comments: WriteComments
) -> None:
    """同じ記号の利用者の選択を持つ検討事項は書き換えない（正常系）。"""
    # 準備
    previous = {"key": "B", "at": DEFAULT_TIMESTAMP}
    root = make_workspace(make_item("D-1", options=TWO_OPTIONS, user_choice=previous))
    write_comments(root, _choice_comment("C-1", "D-1", "B"))
    before = _file_bytes(root, ("changes.yaml", "history.yaml"))
    # 実行
    comments.send_comments(root, {"ids": ["C-1"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    # 検証
    assert _read_decision(root, "D-1")["user_choice"] == previous
    assert _file_bytes(root, ("changes.yaml", "history.yaml")) == before
    assert _read_comments(root)["items"] == []


@pytest.mark.parametrize(
    "decision",
    [
        pytest.param(
            {"status": "決定済み", "options": [{**TWO_OPTIONS[0], "adopted": True}, TWO_OPTIONS[1]]},
            id="decided",
        ),
        pytest.param({"options": [TWO_OPTIONS[0]]}, id="option_removed"),
    ],
)
def test_send_comments_when_choice_stale(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    write_comments: WriteComments,
    decision: dict[str, object],
) -> None:
    """選べなくなった検討事項・無くなった案への案の選択は何も送信しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", **decision))
    write_comments(root, _choice_comment("C-1", "D-1", "B"))
    before = _file_bytes(root, ("decisions.yaml", "comments.yaml"))
    # 実行・検証
    with pytest.raises(CommentConflictError) as exc_info:
        comments.send_comments(root, {"ids": ["C-1"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    assert [comment_id for comment_id, _reason in exc_info.value.stale] == ["C-1"]
    assert _file_bytes(root, ("decisions.yaml", "comments.yaml")) == before


@pytest.mark.parametrize(
    "failing_name",
    [
        pytest.param("threads.yaml", id="threads"),
        pytest.param("comments.yaml", id="comments"),
    ],
)
def test_send_comments_when_write_fails_after_choices(
    monkeypatch: pytest.MonkeyPatch,
    failing_replace: FailingReplace,
    start_detector: StartDetector,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    failing_name: str,
) -> None:
    """スレッドかレビュー中を書き込めなければ利用者の選択とスレッドを書き戻し、変更の検知にも書き戻した中身を伝える（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=TWO_OPTIONS), make_item("D-2"))
    write_comments(root, _choice_comment("C-1", "D-1", "B"), make_comment("C-2", target="D-2"))
    detector = start_detector(root)
    before = _file_bytes(root, CHOICE_FILES)
    history_before = _history_rows(root)
    sets_before = _read_changes(root).get("sets", [])
    monkeypatch.setattr(comments.os, "replace", failing_replace(failing_name))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        comments.send_comments(root, {"ids": ["C-1", "C-2"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    assert _file_bytes(root, CHOICE_FILES) == before
    # 書き戻した中身が前回の中身なら、検知を動かしても外部の変更として記録しない
    monkeypatch.undo()
    detector.poll()
    assert _history_rows(root) == history_before
    assert _read_changes(root).get("sets", []) == sets_before


@pytest.mark.parametrize(
    ("decision_id", "key"),
    [pytest.param("D-1", "B", id="undecided"), pytest.param("D-2", "A", id="needs_review")],
)
def test_check_choice(
    make_workspace: MakeWorkspace, make_item: MakeItem, decision_id: str, key: str
) -> None:
    """当てはまる案の選択は理由を返却しない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", options=TWO_OPTIONS),
        make_item("D-2", status="要見直し", options=[{**TWO_OPTIONS[0], "adopted": True}]),
    )
    # 実行
    result = comments._check_choice(store.load_workspace(root), decision_id, key)
    # 検証
    assert result is None


@pytest.mark.parametrize(
    ("target", "key", "expected"),
    [
        pytest.param("A-1", "A", "検討事項ではありません", id="not_decision"),
        pytest.param("D-3", "A", "決定済み のため案を選べません", id="decided"),
        pytest.param("D-1", "Z", "案 Z がありません", id="missing_option"),
    ],
)
def test_check_choice_when_mismatch(
    make_workspace: MakeWorkspace, make_item: MakeItem, target: str, key: str, expected: str
) -> None:
    """合わない理由を返却する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", options=TWO_OPTIONS),
        make_item("D-3", status="決定済み", options=[{**TWO_OPTIONS[0], "adopted": True}]),
        make_item("A-1"),
        bodies={"A-1.mark.md": A_BODY},
    )
    # 実行
    result = comments._check_choice(store.load_workspace(root), target, key)
    # 検証
    assert result is not None
    assert expected in result


def test_write_user_choices(
    make_workspace: MakeWorkspace, make_item: MakeItem, make_comment: MakeComment
) -> None:
    """選択を書き換え、前の選択を変更履歴に残す（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", options=TWO_OPTIONS, user_choice={"key": "A", "at": DEFAULT_TIMESTAMP})
    )
    choice = comments.ReviewComment(
        id="C-1", target="D-1", loc=None, body=None, created=DEFAULT_TIMESTAMP, choice="B"
    )
    # 実行
    comments._write_user_choices(store.load_workspace(root), [choice], at=FIXED_NOW, on_written=accept_written)
    # 検証
    assert _read_decision(root, "D-1")["user_choice"] == {"key": "B", "at": FIXED_NOW}
    last = as_dict(as_list(as_dict(_history_rows(root)["D-1"])["history"])[-1])
    assert (as_dict(as_dict(last["before"])["user_choice"])["key"], last["by"]) == ("A", "user")


def test_commit_pending_set(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """まだまとめていない変更を 1 つのまとまりにする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    ai_update(root, "D-1", {"title": "書き換えた題"})
    # 実行
    result = comments._commit_pending_set(
        store.load_workspace(root), at=FIXED_NOW, on_written=accept_written
    )
    # 検証
    changes = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "changes.yaml").read_text(encoding="utf-8"))))
    assert result is True
    assert (as_dict(as_list(changes["sets"])[0])["until_seq"], as_dict(as_list(changes["sets"])[0])["summary"]) == (
        changes["last_seq"],
        comments.AI_PENDING_SUMMARY,
    )
    assert (as_dict(changes["pending"])["added"], as_dict(changes["pending"])["changed"]) == ([], [])


def test_commit_pending_set_when_empty(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """まとめる変更が無ければ書き込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    path = root / RECORD_DIR / "changes.yaml"
    before = path.stat().st_mtime_ns if path.exists() else None
    # 実行
    result = comments._commit_pending_set(
        store.load_workspace(root), at=FIXED_NOW, on_written=accept_written
    )
    # 検証
    assert result is False
    assert (path.stat().st_mtime_ns if path.exists() else None) == before


def test_record_turn_point_when_write_fails(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """書き込めなくても送信を取り消さない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))

    def _failing_save(*args: object, **kwargs: object) -> None:
        """書き込みを失敗させる。"""
        msg = "書けない"
        raise WriteFailedError(msg)

    monkeypatch.setattr(comments, "save_turn_point", _failing_save)
    # 実行
    comments._record_turn_point(root, FIXED_NOW)
    # 検証
    assert [(record.name, record.levelname) for record in caplog.records] == [("comments", "WARNING")]
    assert "今回の差分の始まりを記録できません: 書けない" in caplog.text


# 公開していない AI のクローズの記録（threads.yaml の events の 1 件）
UNPUBLISHED_AI_CLOSE = {
    "kind": "closed",
    "author": "ai",
    "reason": None,
    "created": DEFAULT_TIMESTAMP,
    "published": False,
}


def _saved_comment_threads(root: Path) -> list[str | None] | None:
    """comments.yaml の溜めたコメントの返信先の並び。comments.yaml が無ければ None。"""
    path = root / RECORD_DIR / "comments.yaml"
    # comments.yaml が無い場合は溜めたものが無い
    if not path.exists():
        return None
    return [as_str_or_none(item.get("thread")) for item in as_dicts(_read_comments(root)["items"])]


@pytest.mark.parametrize(
    ("thread_id", "expectation", "expected_threads"),
    [
        pytest.param(
            "TH-2", pytest.raises(errors.ThreadNotFoundError, match="TH-2"), None, id="unpublished_thread"
        ),
        pytest.param("TH-1", contextlib.nullcontext(), ["TH-1"], id="unpublished_ai_close"),
    ],
)
def test_add_comment_when_unpublished_thread(
    thread_id: str,
    expectation: contextlib.AbstractContextManager[object],
    expected_threads: list[str] | None,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開していないスレッドは無いものとし、公開していない AI のクローズはオープンとして扱う（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=DEFAULT_TIMESTAMP),
            status="closed",
            events=[UNPUBLISHED_AI_CLOSE],
        ),
        make_thread("TH-2", make_post("TH-2-1", author="ai", seen=False), published=False),
    )
    # 実行・検証
    with expectation:
        comments.add_comment(root, {"thread": thread_id, "body": "x"}, now=_fixed_now)
    assert _saved_comment_threads(root) == expected_threads


def test_send_comments_when_unpublished_ai_close(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_comments: WriteComments,
    write_threads: WriteThreads,
) -> None:
    """公開していない AI のクローズがあるスレッドへの返信を送信できる（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=DEFAULT_TIMESTAMP),
            status="closed",
            events=[UNPUBLISHED_AI_CLOSE],
        ),
    )
    write_comments(root, _reply_comment("C-1", "TH-1"))
    # 実行
    _sent, sent_comments = comments.send_comments(root, {"ids": ["C-1"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    # 検証
    assert [(item.comment, item.thread, item.post) for item in sent_comments] == [
        ("C-1", "TH-1", "TH-1-2")
    ]
    thread = _read_threads(root)[0]
    assert (thread["status"], thread["events"]) == ("open", [])


def test_send_comments_when_unpublished_thread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_comments: WriteComments,
    write_threads: WriteThreads,
) -> None:
    """公開していないスレッドへの返信は古いコメントとして断る（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root, make_thread("TH-2", make_post("TH-2-1", author="ai", seen=False), published=False)
    )
    write_comments(root, _reply_comment("C-1", "TH-2"))
    comments_before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    threads_before = (root / RECORD_DIR / "threads.yaml").read_bytes()
    # 実行・検証
    with pytest.raises(CommentConflictError) as exc_info:
        comments.send_comments(root, {"ids": ["C-1"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    assert exc_info.value.stale == [("C-1", "スレッド TH-2 がありません")]
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == comments_before
    assert (root / RECORD_DIR / "threads.yaml").read_bytes() == threads_before


# CLAUDE.md の向け先と、そのファイル名の組（ANCESTOR は上のフォルダの CLAUDE.md で、向け先はテストごとのパスで決まる）
ANCESTOR = "ancestor"
CLAUDE_MD_PARAMS = [
    pytest.param("local-rule", "CLAUDE.local.md", id="local"),
    pytest.param("workspace-rule", "CLAUDE.md", id="workspace"),
    pytest.param(ANCESTOR, "CLAUDE.md", id="ancestor"),
]

# 向け先の CLAUDE.md のみにある文と、その文を指す箇所
RULE_BODY = "# ルール\n\n| 区分 | ルール |\n| --- | --- |\n| 資料 | 表は 2 列にする |\n"
RULE_LOC = {"kind": "body", "quote": "表は 2 列にする", "prefix": "", "suffix": ""}


def _claude_md_finder(root: Path, name: str) -> tuple[str, Finder]:
    """name の CLAUDE.md のみが RULE_BODY を持つ 3 つのファイルを作り、向け先と検索の代わりを返却する。"""
    ancestor = root.parent / f"{root.name}-up" / "CLAUDE.md"
    ancestor.parent.mkdir()
    paths = {ANCESTOR: ancestor, "workspace-rule": root / "CLAUDE.md", "local-rule": root / "CLAUDE.local.md"}
    for key, path in paths.items():
        path.write_text(RULE_BODY if key == name else "# ほかの決まり\n", encoding="utf-8")
    targets = {key if key != ANCESTOR else f"claude-md:{ancestor}": path for key, path in paths.items()}
    return (f"claude-md:{ancestor}" if name == ANCESTOR else name), Finder(targets)


@pytest.mark.parametrize("loc", [pytest.param(RULE_LOC, id="location"), pytest.param(None, id="whole")])
@pytest.mark.parametrize(("name", "_file"), CLAUDE_MD_PARAMS)
def test_add_comment_when_claude_md(
    make_workspace: MakeWorkspace, name: str, _file: str, loc: dict[str, object] | None
) -> None:
    """項目を検索せずに CLAUDE.md へのコメントを溜める（正常系）。"""
    # 準備
    root = make_workspace()
    target, find = _claude_md_finder(root, name)
    location: dict[str, object] = {} if loc is None else {"loc": loc}
    # 実行
    comments.add_comment(
        root, {"target": target, "body": "3 列にしたい", **location}, now=_fixed_now, find_claude_md=find
    )
    # 検証
    saved = as_dicts(_read_comments(root)["items"])
    assert [(item["target"], item.get("loc")) for item in saved] == [(target, loc)]


@pytest.mark.parametrize(
    ("data", "expected_key"),
    [
        pytest.param(
            {"loc": {"kind": "value", "key": "title", "quote": "表", "prefix": "", "suffix": ""}, "body": "x"},
            "loc",
            id="value_location",
        ),
        pytest.param({"choice": {"key": "B"}}, "choice", id="choice"),
    ],
)
@pytest.mark.parametrize(("name", "_file"), CLAUDE_MD_PARAMS)
def test_add_comment_when_claude_md_invalid(
    make_workspace: MakeWorkspace, name: str, _file: str, data: dict[str, object], expected_key: str
) -> None:
    """CLAUDE.md へは本文の箇所以外と案の選択を溜めない（異常系）。"""
    # 準備
    root = make_workspace()
    target, find = _claude_md_finder(root, name)
    # 実行・検証
    with pytest.raises(CommentInvalidError, match=rf"^{expected_key}: {re.escape(target)} "):
        comments.add_comment(root, {"target": target, **data}, now=_fixed_now, find_claude_md=find)
    assert not (root / RECORD_DIR / "comments.yaml").exists()


@pytest.mark.parametrize(
    ("name", "other"),
    [
        pytest.param("local-rule", "workspace-rule", id="local"),
        pytest.param("workspace-rule", ANCESTOR, id="workspace"),
        pytest.param(ANCESTOR, "local-rule", id="ancestor"),
    ],
)
def test_add_comment_when_claude_md_stale(make_workspace: MakeWorkspace, name: str, other: str) -> None:
    """ほかの CLAUDE.md のみにある文を選んだ箇所は溜めない（異常系）。"""
    # 準備
    root = make_workspace()
    _, find = _claude_md_finder(root, other)
    target = next(target for target in find.targets if target == name or (name == ANCESTOR and ":" in target))
    # 実行・検証
    with pytest.raises(CommentConflictError):
        comments.add_comment(
            root, {"target": target, "loc": RULE_LOC, "body": "x"}, now=_fixed_now, find_claude_md=find
        )
    assert not (root / RECORD_DIR / "comments.yaml").exists()


@pytest.mark.parametrize(
    ("name", "other"),
    [
        pytest.param("local-rule", "workspace-rule", id="local"),
        pytest.param("workspace-rule", "local-rule", id="workspace"),
        pytest.param(ANCESTOR, "workspace-rule", id="ancestor"),
    ],
)
def test_save_draft_when_claude_md(make_workspace: MakeWorkspace, name: str, other: str) -> None:
    """下書きを CLAUDE.md ごとに保つ（正常系）。"""
    # 準備
    root = make_workspace()
    target, find = _claude_md_finder(root, name)
    comments.save_draft(root, {"target": other, "body": "ほかの下書き"}, now=_fixed_now, find_claude_md=find)
    # 実行
    comments.save_draft(root, {"target": target, "body": "表の列を見直す"}, now=_fixed_now, find_claude_md=find)
    # 検証
    assert _read_drafts(root) == [
        {"target": other, "body": "ほかの下書き", "updated": FIXED_NOW},
        {"target": target, "body": "表の列を見直す", "updated": FIXED_NOW},
    ]


@pytest.mark.parametrize(("name", "_file"), CLAUDE_MD_PARAMS)
def test_send_comments_when_claude_md(
    make_workspace: MakeWorkspace, make_comment: MakeComment, write_comments: WriteComments, name: str, _file: str
) -> None:
    """CLAUDE.md へのコメントは、向け先を変えずに新規スレッドにする（正常系）。"""
    # 準備
    root = make_workspace()
    target, find = _claude_md_finder(root, name)
    write_comments(root, make_comment("C-1", target=target, loc=RULE_LOC))
    # 実行
    comments.send_comments(root, {"ids": ["C-1"]}, now=_fixed_now, find_claude_md=find, on_written=accept_written, record_prior=record_prior)
    # 検証
    assert [(thread["target"], thread["loc"]) for thread in _read_threads(root)] == [(target, RULE_LOC)]


@pytest.mark.parametrize(("name", "file"), CLAUDE_MD_PARAMS)
def test_list_review_when_claude_md(
    make_workspace: MakeWorkspace, make_comment: MakeComment, write_comments: WriteComments, name: str, file: str
) -> None:
    """CLAUDE.md へのコメントのタイトルはファイル名にする（正常系）。"""
    # 準備
    root = make_workspace()
    target, _ = _claude_md_finder(root, name)
    write_comments(root, make_comment("C-1", target=target))
    # 実行
    result = comments.list_review(store.load_workspace(root))
    # 検証
    assert [(item["id"], item["target_title"]) for item in payload_helpers.rows(result["items"])] == [("C-1", file)]


# 適用されている一覧に無い CLAUDE.md
NOT_APPLIED = "claude-md:/a/CLAUDE.md"


def _add_not_applied(root: Path) -> None:
    """一覧に無い CLAUDE.md へコメントを溜める。"""
    comments.add_comment(root, {"target": NOT_APPLIED, "body": "x"}, now=_fixed_now, find_claude_md=Finder({}))


def _draft_not_applied(root: Path) -> None:
    """一覧に無い CLAUDE.md へ、空でない下書きを保存する。"""
    comments.save_draft(root, {"target": NOT_APPLIED, "body": "x"}, now=_fixed_now, find_claude_md=Finder({}))


def _clear_not_applied(root: Path) -> None:
    """一覧から無くなった CLAUDE.md の下書きを、空の本文で削除する。"""
    find = Finder({NOT_APPLIED: root.parent / "CLAUDE.md"})
    comments.save_draft(root, {"target": NOT_APPLIED, "body": "下書き"}, now=_fixed_now, find_claude_md=find)
    comments.save_draft(root, {"target": NOT_APPLIED, "body": ""}, now=_fixed_now, find_claude_md=Finder({}))


def _send_not_applied(root: Path) -> None:
    """溜めたコメントを、一覧に無い状態で送信する。"""
    comments.send_comments(root, {"ids": ["C-1"]}, now=_fixed_now, find_claude_md=Finder({}), on_written=accept_written, record_prior=record_prior)


@pytest.mark.parametrize(
    ("call", "overrides", "error", "expected"),
    [
        pytest.param(_add_not_applied, {}, ItemNotFoundError, [], id="add"),
        pytest.param(_draft_not_applied, {}, ItemNotFoundError, [], id="draft"),
        pytest.param(_clear_not_applied, {}, None, [], id="clear_draft"),
        pytest.param(_send_not_applied, {}, None, [NOT_APPLIED], id="send"),
        pytest.param(_send_not_applied, {"loc": RULE_LOC}, CommentConflictError, [], id="send_location"),
    ],
)
def test_claude_md_not_applied(
    make_workspace: MakeWorkspace,
    make_comment: MakeComment,
    write_comments: WriteComments,
    write_threads: WriteThreads,
    write_drafts: WriteDrafts,
    call: Callable[[Path], None],
    overrides: dict[str, object],
    error: type[MindmapError] | None,
    expected: list[str],
) -> None:
    """一覧に無い CLAUDE.md には溜めず、下書きの削除と箇所の無い送信は受け付ける（正常系）。"""
    # 準備
    root = make_workspace()
    write_comments(root, make_comment("C-1", target=NOT_APPLIED, **overrides))
    write_threads(root)
    write_drafts(root)
    expectation = contextlib.nullcontext() if error is None else pytest.raises(error)
    # 実行
    with expectation as raised:
        call(root)
    # 検証
    assert [thread["target"] for thread in _read_threads(root)] == expected
    assert _read_drafts(root) == []
    assert getattr(getattr(raised, "value", None), "stale", None) in (None, [("C-1", "CLAUDE.md がありません")])


@pytest.mark.parametrize(
    ("to_rule", "expected"), [pytest.param(False, 0, id="items"), pytest.param(True, 1, id="claude_md")]
)
def test_find_claude_md_called_once(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    expected: int,
    *,
    to_rule: bool,
) -> None:
    """CLAUDE.md の箇所を確認する場合のみ、1 回検索する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    _, find = _claude_md_finder(root, "local-rule")
    overrides: dict[str, object] = {"target": "local-rule", "loc": RULE_LOC} if to_rule else {"target": "D-1"}
    write_comments(root, make_comment("C-1", **overrides), make_comment("C-2", **overrides))
    # 実行
    comments.send_comments(root, {"ids": ["C-1", "C-2"]}, now=_fixed_now, find_claude_md=find, on_written=accept_written, record_prior=record_prior)
    # 検証
    assert find.calls == expected


def _external_doc(make_item: MakeItem, item_id: str, path: str = "docs/a.md") -> dict[str, object]:
    """`body` を持たず、ext の develop の path を指す外部の資料の行を作る。"""
    item = make_item(item_id, external={"source": "ext", "ref": "develop", "path": path})
    del item["body"]
    return item


def test_add_comment_to_external(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """外部の資料へのコメントを配信元の本文で確認して溜める（正常系）。"""
    # 準備
    root = make_workspace(_external_doc(make_item, "A-1"))
    docs_before = (root / RECORD_DIR / "docs.yaml").read_bytes()
    bodies: list[str] = []

    def _external_body(item: Item) -> str | None:
        """配信元から取得した本文の代わりに、決めた本文を返却する。"""
        bodies.append(item["id"])
        return A_BODY

    # 実行
    comment, count = comments.add_comment(
        root,
        {"target": "A-1", "loc": LINE2_LOC, "body": "ここは言い換える"},
        now=_fixed_now,
        external_body=_external_body,
    )
    # 検証
    assert (comment.id, comment.target, count) == ("C-1", "A-1", 1)
    assert bodies == ["A-1"]
    assert len(as_list(_read_comments(root)["items"])) == 1
    assert (root / RECORD_DIR / "docs.yaml").read_bytes() == docs_before


def _conflicting_batch(times: int) -> Callable[..., dict[str, str | None]]:
    """始めの times 回は競合とし、その後は本物の書き込みを呼ぶ関数を返却する。"""
    real = comments.save_batch
    calls: list[str] = []

    def _save(workspace: store.Workspace, change: store.BatchChange) -> dict[str, str | None]:
        """呼ばれた回数で、競合とするか本物へ引き渡すかを分ける。"""
        calls.append("save")
        # 決めた回数まで: ほかが間に書き込んだとする
        if len(calls) <= times:
            msg = "decisions.yaml"
            raise errors.ConcurrentWriteError(msg)
        return real(workspace, change)

    return _save


def test_send_comments_when_written_before(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    write_comments: WriteComments,
    start_detector: StartDetector,
) -> None:
    """検知の前の書き込みを、案の選択と別の回として先に記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=TWO_OPTIONS, answer="前の答え"))
    write_comments(root, _choice_comment("C-1", "D-1", "B"))
    start_detector(root)
    write_yaml(
        root / RECORD_DIR / "decisions.yaml",
        {"items": [make_item("D-1", options=TWO_OPTIONS, answer="先の答え")]},
    )
    # 実行
    comments.send_comments(root, {"ids": ["C-1"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    # 検証
    newest, oldest = as_dicts(as_dict(_history_rows(root)["D-1"])["history"])
    assert (oldest["by"], oldest["before"]) == ("external", {"answer": "前の答え"})
    assert newest["by"] == "user"
    assert as_dicts(_read_changes(root)["sets"])[0]["summary"] == "画面からの案の選択"


def test_send_comments_when_write_fails_after_written_before(
    monkeypatch: pytest.MonkeyPatch,
    failing_replace: FailingReplace,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    write_comments: WriteComments,
    start_detector: StartDetector,
) -> None:
    """送信に失敗して書き戻しても、先の書き込みの記録は残す（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=TWO_OPTIONS))
    write_comments(root, _choice_comment("C-1", "D-1", "B"))
    start_detector(root)
    write_yaml(
        root / RECORD_DIR / "decisions.yaml",
        {"items": [make_item("D-1", options=TWO_OPTIONS, answer="先の答え")]},
    )
    monkeypatch.setattr(comments.os, "replace", failing_replace("comments.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        comments.send_comments(root, {"ids": ["C-1"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    assert "user_choice" not in _read_decision(root, "D-1")
    assert as_dict(_history_rows(root)["D-1"])["updated_by"] == "external"


def test_send_comments_when_write_fails_without_choices(
    monkeypatch: pytest.MonkeyPatch,
    failing_replace: FailingReplace,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
) -> None:
    """案の選択を書き込んでいなければ、まとまりのみを書き戻す（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    ai_update(root, "D-1", {"title": "書き換えた題"})
    write_comments(root, make_comment("C-1"))
    before = _file_bytes(root, CHOICE_FILES)
    written: list[list[str]] = []
    monkeypatch.setattr(comments.os, "replace", failing_replace("comments.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        comments.send_comments(
            root,
            {"ids": ["C-1"]},
            now=_fixed_now,
            on_written=lambda _root, files: written.append(sorted(files)),
            record_prior=record_prior,
        )
    assert written[-1] == ["changes.yaml"]
    assert _file_bytes(root, CHOICE_FILES) == before


def test_send_comments_when_concurrent_write(
    monkeypatch: pytest.MonkeyPatch,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    write_comments: WriteComments,
) -> None:
    """ほかの書き込みと 1 回重なったら、読み込み直して送信する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=TWO_OPTIONS))
    write_comments(root, _choice_comment("C-1", "D-1", "B"))
    monkeypatch.setattr(comments, "save_batch", _conflicting_batch(1))
    # 実行
    comments.send_comments(root, {"ids": ["C-1"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    # 検証
    assert _read_decision(root, "D-1")["user_choice"] == {"key": "B", "at": FIXED_NOW}
    assert _read_comments(root)["items"] == []


def test_send_comments_when_concurrent_write_twice(
    monkeypatch: pytest.MonkeyPatch,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    write_comments: WriteComments,
) -> None:
    """2 回続けて重なったら、何も送信せずに例外を送出する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=TWO_OPTIONS))
    write_comments(root, _choice_comment("C-1", "D-1", "B"))
    before = _file_bytes(root, ("decisions.yaml", "comments.yaml"))
    monkeypatch.setattr(comments, "save_batch", _conflicting_batch(2))
    # 実行・検証
    with pytest.raises(errors.ConcurrentWriteError, match=r"decisions\.yaml"):
        comments.send_comments(root, {"ids": ["C-1"]}, now=_fixed_now, on_written=accept_written, record_prior=record_prior)
    assert _file_bytes(root, ("decisions.yaml", "comments.yaml")) == before
