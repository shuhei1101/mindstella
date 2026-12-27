"""レビュー中のコメントの追加（POST /api/comments）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
import yaml

from external_source_fixtures import MakeExternalWorld, external_item
from json_values import as_dict, as_dicts, as_list, as_str
from rule_file_helpers import LOCAL_RULE_FILE, link_original
from workspace_fixtures import RECORD_DIR

from .applied_claude_md_helpers import target_of, write_file
from .http_helpers import http_request, post_json
from .thread_helpers import threads_path

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .applied_claude_md_helpers import HomeServer
    from .fixture_types import (
        LockDirs,
        MakeComment,
        MakeDraft,
        MakeItem,
        MakeThread,
        MakeWorkspace,
        SnapshotTree,
        StartServer,
        WriteComments,
        WriteDrafts,
        WriteThreads,
    )

# コメントの受け付けのパス
COMMENTS_PATH = "/api/comments"

# 許可するホスト名を引き渡す環境変数と、許可するホスト名
ALLOWED_HOSTS_ENV = "MINDSTELLA_ALLOWED_HOSTS"
ALLOWED_HOST = "preview.example.test"

# 資料 A-1 の本文（2 行目は書式の記号を持つ）
A_BODY = "前の文。\n- **言い換えたい**文\n後ろの文。"

# HTML で書き込んだ資料 A-1 の本文（4 行目はタグで文が分かれる）
A_HTML_BODY = (
    "<style>p { color: red; }</style>\n<!-- 下書き -->\n\n<p>言い<b>換え</b>たい文</p>\n"
)


def _read_comments(root: Path) -> dict[str, object]:
    """ワークスペースの comments.yaml を読み込む。"""
    return as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "comments.yaml").read_text(encoding="utf-8"))))


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_draft: MakeDraft,
    write_drafts: WriteDrafts,
    serve_preview: Callable[[Path], str],
) -> None:
    """項目へのコメントを溜め、同じ向けた先の書き込みかけを削除する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_drafts(root, make_draft(target="D-1", body="案 A に"))
    url = serve_preview(root)
    decisions_before = (root / RECORD_DIR / "decisions.yaml").read_bytes()
    # 実行
    result = post_json(url, COMMENTS_PATH, {"target": "D-1", "body": "案 A にする"})
    # 検証
    assert result.status == 201
    payload = result.json()
    assert (payload["id"], payload["count"]) == ("C-1", 1)
    saved = _read_comments(root)
    assert saved["seq"] == 1
    assert [(item["id"], item["target"], item["body"]) for item in as_dicts(saved["items"])] == [
        ("C-1", "D-1", "案 A にする")
    ]
    drafts = as_list(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "drafts.yaml").read_text(encoding="utf-8"))))[
        "items"
    ])
    assert [draft for draft in drafts if as_dict(draft).get("target") == "D-1"] == []
    assert not (root / RECORD_DIR / "submissions.yaml").exists()
    assert (root / RECORD_DIR / "decisions.yaml").read_bytes() == decisions_before


def test_normal_when_html_body_location(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """HTML の本文の文を選んだコメントを、タグを除外した文と照らして溜める（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", body="../docs/A-1.html"), bodies={"A-1.html": A_HTML_BODY})
    url = serve_preview(root)
    loc = {"kind": "body", "quote": "言い換えたい文", "prefix": "", "suffix": ""}
    # 実行
    created = post_json(
        url, COMMENTS_PATH, {"target": "A-1", "loc": loc, "body": "ここは言い換える"}
    )
    in_style = post_json(
        url,
        COMMENTS_PATH,
        {"target": "A-1", "loc": {**loc, "quote": "p { color"}, "body": "色"},
    )
    # 検証
    assert created.status == 201
    assert as_dicts(_read_comments(root)["items"])[0]["loc"] == loc
    # `<style>` の中身は照合しない
    assert in_style.status == 409


def test_normal_when_body_location(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """本文の箇所を持つコメントを溜める（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": A_BODY})
    url = serve_preview(root)
    loc = {"kind": "body", "quote": "言い換えたい文", "prefix": "前の文。", "suffix": "後ろの文。"}
    # 実行
    result = post_json(
        url, COMMENTS_PATH, {"target": "A-1", "loc": loc, "body": "ここは言い換える"}
    )
    # 検証
    assert result.status == 201
    assert as_dicts(_read_comments(root)["items"])[0]["loc"] == loc


def test_normal_when_no_target(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """項目に紐づかないコメントを溜める（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    # 実行
    result = post_json(url, COMMENTS_PATH, {"body": "全体に目を通した"})
    # 検証
    assert result.status == 201
    item = as_dict(as_list(_read_comments(root)["items"])[0])
    assert "target" not in item
    assert "loc" not in item


def test_normal_when_restore(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """削除したコメントを同じ ID と日時で元の並びに戻す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"), make_comment("C-3"), seq=3)
    url = serve_preview(root)
    created = "2026-10-05T01:00:00+00:00"
    # 実行
    result = post_json(
        url,
        COMMENTS_PATH,
        {"id": "C-2", "created": created, "target": "D-1", "body": "戻すコメント"},
    )
    # 検証
    assert result.status == 201
    assert result.json()["id"] == "C-2"
    saved = _read_comments(root)
    assert saved["seq"] == 3
    assert [item["id"] for item in as_dicts(saved["items"])] == ["C-1", "C-2", "C-3"]


def test_error_when_body_empty(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """空白だけの本文は溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    # 実行
    result = post_json(url, COMMENTS_PATH, {"target": "D-1", "body": "  "})
    # 検証
    assert result.status == 400
    assert "body" in as_str(result.json()["detail"])
    assert not (root / RECORD_DIR / "comments.yaml").exists()


def test_error_when_origin_mismatch(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """別のサイトのページからのコメントは溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    # 実行
    result = post_json(
        url,
        COMMENTS_PATH,
        {"target": "D-1", "body": "案 A にする"},
        headers={"Origin": "https://attacker.example"},
    )
    # 検証
    assert result.status == 403
    assert not (root / RECORD_DIR / "comments.yaml").exists()


def test_normal_when_origin_allowed(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """許可したホスト名の Host と Origin の送信元から、コメントを追加できる（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    server = start_server(extra_env={ALLOWED_HOSTS_ENV: ALLOWED_HOST})
    url = as_str(as_dict(server.call("preview_url", workspace=str(root)).data)["url"])
    # 実行
    allowed = post_json(
        url,
        COMMENTS_PATH,
        {"target": "D-1", "body": "案 A にする"},
        headers={"Host": ALLOWED_HOST, "Origin": f"https://{ALLOWED_HOST}"},
    )
    other = post_json(
        url,
        COMMENTS_PATH,
        {"target": "D-1", "body": "別のサイトから"},
        headers={"Host": ALLOWED_HOST, "Origin": "https://other.example.test"},
    )
    # 検証
    assert allowed.status == 201
    assert other.status == 403
    saved = _read_comments(root)
    assert [(item["id"], item["body"]) for item in as_dicts(saved["items"])] == [("C-1", "案 A にする")]


def test_error_when_target_not_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """ワークスペースに無い項目へは溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    # 実行
    result = post_json(url, COMMENTS_PATH, {"target": "D-99", "body": "案 A にする"})
    # 検証
    assert result.status == 404
    assert "D-99" in as_str(result.json()["detail"])
    assert not (root / RECORD_DIR / "comments.yaml").exists()


def test_error_when_location_stale(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """本文に無い文を指す箇所は溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": A_BODY})
    url = serve_preview(root)
    loc = {"kind": "body", "quote": "本文に無い文", "prefix": "", "suffix": ""}
    # 実行
    result = post_json(url, COMMENTS_PATH, {"target": "A-1", "loc": loc, "body": "本文"})
    # 検証
    assert result.status == 409
    assert result.json()["detail"] != ""
    assert not (root / RECORD_DIR / "comments.yaml").exists()


def test_error_when_not_json(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """フォームの形式の本文は溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    # 実行
    result = http_request(
        url,
        COMMENTS_PATH,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body="target=D-1&body=x",
    )
    # 検証
    assert result.status == 415
    assert not (root / RECORD_DIR / "comments.yaml").exists()


def test_error_when_write_fails(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
    snapshot_tree: SnapshotTree,
    lock_dirs: LockDirs,
) -> None:
    """書き込めないワークスペースでは、前のコメントを残してエラーを返却する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"))
    url = serve_preview(root)
    before = snapshot_tree(root)
    lock_dirs(root / RECORD_DIR)
    # 実行
    result = post_json(url, COMMENTS_PATH, {"target": "D-1", "body": "案 A にする"})
    # 検証
    assert result.status == 500
    detail = as_str(result.json()["detail"])
    assert str(root) in detail
    assert "Traceback" not in detail
    assert snapshot_tree(root) == before


def test_normal_when_reply(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    make_draft: MakeDraft,
    write_threads: WriteThreads,
    write_drafts: WriteDrafts,
    serve_preview: Callable[[Path], str],
) -> None:
    """オープンのスレッドへの返信をレビュー中に溜め、そのスレッドの書き込みかけを削除する。スレッドには書き込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    reply_draft = make_draft(thread="TH-1", body="起票")
    del reply_draft["target"]
    write_drafts(root, reply_draft, make_draft(target="D-1", body="案 B も見たい"))
    url = serve_preview(root)
    before = threads_path(root).read_bytes()
    # 実行
    result = post_json(url, COMMENTS_PATH, {"thread": "TH-1", "body": "起票してよい"})
    # 検証
    assert result.status == 201
    saved = _read_comments(root)["items"]
    assert [(item["id"], item["thread"], item["body"]) for item in as_dicts(saved)] == [
        ("C-1", "TH-1", "起票してよい")
    ]
    assert {"target", "loc"}.isdisjoint(as_dict(as_list(saved)[0]))
    drafts = as_dicts(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "drafts.yaml").read_text(encoding="utf-8"))))["items"])
    assert [draft.get("target") for draft in drafts] == ["D-1"]
    assert threads_path(root).read_bytes() == before


def test_error_when_thread_closed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    serve_preview: Callable[[Path], str],
) -> None:
    """クローズのスレッドへの返信は溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", status="closed"))
    url = serve_preview(root)
    # 実行
    result = post_json(url, COMMENTS_PATH, {"thread": "TH-1", "body": "了解"})
    # 検証
    assert result.status == 409
    assert "クローズ" in as_str(result.json()["detail"])
    assert not (root / RECORD_DIR / "comments.yaml").exists()


# 案 A・B を持つ未決定の検討事項の案
CHOICE_OPTIONS = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]


def test_normal_when_choice(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """検討事項の案の選択を溜め、検討事項は書き換えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=CHOICE_OPTIONS))
    url = serve_preview(root)
    decisions_before = (root / RECORD_DIR / "decisions.yaml").read_bytes()
    # 実行
    result = post_json(url, COMMENTS_PATH, {"target": "D-1", "choice": {"key": "B"}})
    # 検証
    assert result.status == 201
    payload = result.json()
    assert (payload["id"], payload["count"]) == ("C-1", 1)
    items = as_dicts(_read_comments(root)["items"])
    assert [(item["id"], item["target"], item["choice"]) for item in items] == [("C-1", "D-1", {"key": "B"})]
    assert "loc" not in items[0]
    assert "thread" not in items[0]
    assert "body" not in items[0]
    assert (root / RECORD_DIR / "decisions.yaml").read_bytes() == decisions_before


def test_error_when_choice_with_body(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """本文を持つ案の選択は溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=CHOICE_OPTIONS))
    url = serve_preview(root)
    # 実行
    result = post_json(
        url, COMMENTS_PATH, {"target": "D-1", "choice": {"key": "B"}, "body": "費用を優先する"}
    )
    # 検証
    assert result.status == 400
    assert "body" in as_str(result.json()["detail"])
    assert not (root / RECORD_DIR / "comments.yaml").exists()


def test_error_when_choice_exists(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """同じ検討事項への案の選択が既にレビュー中にあれば溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=CHOICE_OPTIONS))
    choice = make_comment("C-1", choice={"key": "A"})
    del choice["body"]
    write_comments(root, choice)
    url = serve_preview(root)
    before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    # 実行
    result = post_json(url, COMMENTS_PATH, {"target": "D-1", "choice": {"key": "B"}})
    # 検証
    assert result.status == 409
    detail = as_str(result.json()["detail"])
    assert "D-1" in detail
    assert "C-1" in detail
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == before


def _local_rule(home: Path) -> str:
    """直下の CLAUDE.local.md の向け先。"""
    write_file(home / "ws" / LOCAL_RULE_FILE, "# 決まり\n\n- 資料には出典を書く\n")
    return "local-rule"


def _workspace_rule(_home: Path) -> str:
    """直下の CLAUDE.md が指すワークスペースルールの向け先。"""
    return "workspace-rule"


def _ancestor(home: Path) -> str:
    """上のフォルダの CLAUDE.md の向け先。"""
    return target_of(home / "CLAUDE.md")


@pytest.mark.parametrize(
    ("target_at", "loc", "other_quote"),
    [
        pytest.param(
            _local_rule,
            {"kind": "body", "quote": "出典を書く", "prefix": "資料には", "suffix": ""},
            "左から右へ",
            id="local-rule",
        ),
        pytest.param(
            _workspace_rule,
            {"kind": "body", "quote": "左から右へ", "prefix": "図は", "suffix": "描く"},
            "用語をそろえる",
            id="workspace-rule",
        ),
        pytest.param(
            _ancestor,
            {"kind": "body", "quote": "そろえる", "prefix": "用語を", "suffix": ""},
            "左から右へ",
            id="ancestor",
        ),
    ],
)
def test_normal_when_rule_target(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    home_server: HomeServer,
    target_at: Callable[[Path], str],
    loc: dict[str, object],
    other_quote: str,
) -> None:
    """適用されている CLAUDE.md の選んだ箇所と全体へのコメントを、項目と同じく溜める（正常系）。"""
    # 準備
    root = make_workspace(name="home/ws")
    link_original(root, tmp_path / "repository")
    write_file(home_server.home / "CLAUDE.md", "- 用語をそろえる\n")
    target = target_at(home_server.home)
    outside = write_file(tmp_path / "outside" / "CLAUDE.md", "- 適用されない決まり\n")
    url = home_server.serve(root)
    # 実行
    located = post_json(url, COMMENTS_PATH, {"target": target, "loc": loc, "body": "書き方も決める"})
    whole = post_json(url, COMMENTS_PATH, {"target": target, "body": "全体を短くする"})
    # 検証
    assert (located.status, located.json()["count"]) == (201, 1)
    assert (whole.status, whole.json()["count"]) == (201, 2)
    items = as_dicts(_read_comments(root)["items"])
    assert [(item["target"], item.get("loc")) for item in items] == [(target, loc), (target, None)]
    # 実行（別の CLAUDE.md のみにある文・適用されていないファイル・本文でない箇所）
    stale = post_json(url, COMMENTS_PATH, {"target": target, "loc": {**loc, "quote": other_quote}, "body": "本文"})
    not_listed = post_json(url, COMMENTS_PATH, {"target": target_of(outside), "body": "本文"})
    by_value = post_json(
        url, COMMENTS_PATH, {"target": target, "loc": {"kind": "value", "key": "title", "text": "出典"}, "body": "本文"}
    )
    # 検証
    assert (stale.status, not_listed.status, by_value.status) == (409, 404, 400)
    assert len(as_list(_read_comments(root)["items"])) == 2


def test_normal_when_external_doc(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace) -> None:
    """外部の資料の本文の箇所へのコメントを、配信元から取得した本文で確認して溜める（正常系）。"""
    # 準備
    world = make_external_world()
    root = make_workspace(external_item("A-1"))
    url = world.preview_url(root)
    loc = {"kind": "body", "quote": "最初の台詞", "prefix": "", "suffix": ""}
    # 実行
    first = post_json(url, COMMENTS_PATH, {"target": "A-1", "loc": loc, "body": "言い換える"})
    after_first = (root / RECORD_DIR / "comments.yaml").read_bytes()
    second = post_json(url, COMMENTS_PATH, {"target": "A-1", "loc": {**loc, "quote": "無い台詞"}, "body": "言い換える"})
    # 検証
    assert first.status == 201, first.text
    assert [(item["target"], item["loc"]) for item in as_dicts(_read_comments(root)["items"])] == [("A-1", loc)]
    assert second.status == 409, second.text
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == after_first
