"""migrations/v0.14.0/scripts/loc_to_quote.py（箇所を前後の文字の形式へ書き換える変換）の単体テスト。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_dicts

if TYPE_CHECKING:
    from migration_helpers import MigrationScript

# 変換のスクリプトの、プラグインの `skills/mindmap/` からの場所
SCRIPT_PATH = Path("migrations") / "v0.14.0" / "scripts" / "loc_to_quote.py"

# ワークスペースの直下からの記録のファイル
DECISIONS = Path(".mindstella") / "decisions.yaml"
DOCS = Path(".mindstella") / "docs.yaml"
COMMENTS = Path(".mindstella") / "comments.yaml"
DRAFTS = Path(".mindstella") / "drafts.yaml"
THREADS = Path(".mindstella") / "threads.yaml"

# 項目・コメントに入れる日時
T1 = "2026-11-27T09:00:00+00:00"


@pytest.fixture
def loc_to_quote(scripts_dir: Path) -> MigrationScript:
    """バージョンのフォルダにある変換のスクリプトを、`call` と同じように場所から読み込んで返却する。"""
    path = scripts_dir.parent / SCRIPT_PATH
    spec = importlib.util.spec_from_file_location("migration_v0_14_0_loc_to_quote", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast("MigrationScript", module)


def _write(root: Path, relative: Path, data: dict[str, object]) -> None:
    """記録のファイルに YAML を書き込む。"""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _read(root: Path, relative: Path) -> object:
    """記録のファイルの YAML を読み込む。"""
    return cast("object", yaml.safe_load((root / relative).read_text(encoding="utf-8")))


def _write_body(root: Path, name: str, text: str) -> None:
    """ワークスペースの直下の `docs/` に本文を書き込む。"""
    path = root / "docs" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _doc(doc_id: str, body: str) -> dict[str, object]:
    """本文のパスを持つ資料を作る。"""
    return {"id": doc_id, "title": f"{doc_id} のタイトル", "body": body, "created": T1, "updated": T1}


def _comment(comment_id: str, target: str, loc: dict[str, object]) -> dict[str, object]:
    """箇所を持つレビュー中のコメントを作る。"""
    return {"id": comment_id, "target": target, "loc": loc, "body": "ここを言い換える", "created": T1}


def test_migrate(loc_to_quote: MigrationScript, tmp_path: Path) -> None:
    """本文と値の箇所を書き換える（正常系）。"""
    # 準備
    _write_body(tmp_path, "A-1.mark.md", "前の文。\n- **言い換えたい**文\n後ろの文。\n")
    _write(tmp_path, DOCS, {"items": [_doc("A-1", "../docs/A-1.mark.md")]})
    _write(
        tmp_path,
        DECISIONS,
        {
            "items": [
                {
                    "id": "D-1",
                    "title": "D-1 のタイトル",
                    "status": "未決定",
                    "options": [
                        {"key": "A", "content": "案 A"},
                        {"key": "B", "content": "案 B", "cons": "数が多いと長い"},
                    ],
                    "created": T1,
                    "updated": T1,
                }
            ]
        },
    )
    body_loc: dict[str, object] = {"kind": "body", "start": 2, "end": 2, "text": "言い換えたい文"}
    _write(
        tmp_path,
        COMMENTS,
        {
            "seq": 2,
            "items": [
                _comment("C-1", "A-1", body_loc),
                _comment("C-2", "D-1", {"kind": "value", "key": "options[B].cons", "text": "多いと"}),
            ],
        },
    )
    _write(
        tmp_path,
        DRAFTS,
        {"items": [{"target": "A-1", "loc": body_loc, "body": "下書き", "updated": T1}]},
    )
    _write(
        tmp_path,
        THREADS,
        {
            "items": [
                {
                    "id": "TH-1",
                    "target": "A-1",
                    "loc": {"kind": "body", "start": 9, "end": 9, "text": "消えた文"},
                    "status": "open",
                    "tags": [],
                    "summary": None,
                    "events": [],
                    "posts": [],
                }
            ]
        },
    )
    # 実行
    changed = loc_to_quote.migrate(tmp_path)
    # 検証
    comments = as_dicts(as_dict(_read(tmp_path, COMMENTS))["items"])
    assert comments[0]["loc"] == {
        "kind": "body",
        "quote": "言い換えたい文",
        "prefix": "前の文。",
        "suffix": "後ろの文。",
    }
    assert comments[1]["loc"] == {
        "kind": "value",
        "key": "options[B].cons",
        "quote": "多いと",
        "prefix": "数が",
        "suffix": "長い",
    }
    assert as_dicts(as_dict(_read(tmp_path, DRAFTS))["items"])[0]["loc"] == {
        "kind": "body",
        "quote": "言い換えたい文",
        "prefix": "前の文。",
        "suffix": "後ろの文。",
    }
    assert as_dicts(as_dict(_read(tmp_path, THREADS))["items"])[0]["loc"] == {
        "kind": "body",
        "quote": "消えた文",
        "prefix": "",
        "suffix": "",
    }
    assert changed == [
        ".mindstella/comments.yaml",
        ".mindstella/drafts.yaml",
        ".mindstella/threads.yaml",
    ]


def test_migrate_when_same_text(loc_to_quote: MigrationScript, tmp_path: Path) -> None:
    """同じ文が複数あるときは行の範囲で選ぶ（正常系）。"""
    # 準備
    _write_body(tmp_path, "A-1.mark.md", "同じ文\n間の文\n同じ文\n")
    _write(tmp_path, DOCS, {"items": [_doc("A-1", "../docs/A-1.mark.md")]})
    _write(
        tmp_path,
        COMMENTS,
        {
            "seq": 1,
            "items": [_comment("C-1", "A-1", {"kind": "body", "start": 3, "end": 3, "text": "同じ文"})],
        },
    )
    # 実行
    loc_to_quote.migrate(tmp_path)
    # 検証
    assert as_dicts(as_dict(_read(tmp_path, COMMENTS))["items"])[0]["loc"] == {
        "kind": "body",
        "quote": "同じ文",
        "prefix": "同じ文間の文",
        "suffix": "",
    }


def test_migrate_when_html_body(loc_to_quote: MigrationScript, tmp_path: Path) -> None:
    """HTML の本文はタグを除外した文から取る（正常系）。"""
    # 準備
    _write_body(tmp_path, "A-1.html", "<p>前の文。</p>\n<p>言い<b>換え</b>たい文</p>\n")
    _write(tmp_path, DOCS, {"items": [_doc("A-1", "../docs/A-1.html")]})
    _write(
        tmp_path,
        COMMENTS,
        {
            "seq": 1,
            "items": [
                _comment("C-1", "A-1", {"kind": "body", "start": 2, "end": 2, "text": "言い換えたい文"})
            ],
        },
    )
    # 実行
    loc_to_quote.migrate(tmp_path)
    # 検証
    assert as_dicts(as_dict(_read(tmp_path, COMMENTS))["items"])[0]["loc"] == {
        "kind": "body",
        "quote": "言い換えたい文",
        "prefix": "前の文。",
        "suffix": "",
    }


def test_migrate_when_code(loc_to_quote: MigrationScript, tmp_path: Path) -> None:
    """前後の文字にコードの中の文字を入れない（正常系）。"""
    # 準備
    _write_body(tmp_path, "A-1.mark.md", "設定は `timeout` の値で決まる。\n")
    _write_body(tmp_path, "A-2.html", "<p>値は <code>timeout</code> で決まる</p>\n")
    _write(tmp_path, DOCS, {"items": [_doc("A-1", "../docs/A-1.mark.md"), _doc("A-2", "../docs/A-2.html")]})
    _write(
        tmp_path,
        DECISIONS,
        {
            "items": [
                {
                    "id": "D-1",
                    "title": "D-1 のタイトル",
                    "status": "未決定",
                    "options": [{"key": "A", "content": "案 A", "cons": "`x` が多いと長い"}],
                    "created": T1,
                    "updated": T1,
                }
            ]
        },
    )
    _write(
        tmp_path,
        COMMENTS,
        {
            "seq": 3,
            "items": [
                _comment("C-1", "A-1", {"kind": "body", "start": 1, "end": 1, "text": "値で決まる"}),
                _comment("C-2", "A-2", {"kind": "body", "start": 1, "end": 1, "text": "で決まる"}),
                _comment("C-3", "D-1", {"kind": "value", "key": "options[A].cons", "text": "多いと"}),
            ],
        },
    )
    # 実行
    loc_to_quote.migrate(tmp_path)
    # 検証
    contexts = [(as_dict(c["loc"])["prefix"], as_dict(c["loc"])["suffix"]) for c in as_dicts(as_dict(_read(tmp_path, COMMENTS))["items"])]
    assert contexts == [("設定はの", "。"), ("値は", ""), ("が", "長い")]


def test_migrate_when_converted(loc_to_quote: MigrationScript, tmp_path: Path) -> None:
    """書き換え済みの箇所は書かない（正常系）。"""
    # 準備
    converted: dict[str, object] = {"kind": "body", "quote": "文", "prefix": "前", "suffix": "後"}
    _write(tmp_path, COMMENTS, {"seq": 1, "items": [_comment("C-1", "A-1", converted)]})
    before = (tmp_path / COMMENTS).read_bytes()
    # 実行
    first = loc_to_quote.migrate(tmp_path)
    second = loc_to_quote.migrate(tmp_path)
    # 検証
    assert (first, second) == ([], [])
    assert (tmp_path / COMMENTS).read_bytes() == before


def test_migrate_when_invalid_yaml(loc_to_quote: MigrationScript, tmp_path: Path) -> None:
    """YAML として読めないファイルは書き換えない（異常系）。"""
    # 準備
    (tmp_path / ".mindstella").mkdir()
    (tmp_path / COMMENTS).write_text("items: [\n", encoding="utf-8")
    before = (tmp_path / COMMENTS).read_bytes()
    # 実行・検証
    with pytest.raises(RuntimeError, match=r"comments\.yaml"):
        loc_to_quote.migrate(tmp_path)
    assert (tmp_path / COMMENTS).read_bytes() == before
