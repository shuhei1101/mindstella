"""locations.py（コメントが指す箇所の構造の確認・今の項目に合うかの確認）の単体テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

import locations
import store
from errors import CommentInvalidError

if TYPE_CHECKING:
    from pathlib import Path

    from fixture_types import MakeItem, MakeWorkspace

    from record_types import LocationRecord

# 選んだ文の上限（非機能要件の「送信の本文の長さ」）
MAX_TEXT_CHARS = 10000


# 箇所の前後の文字の上限（mdmark の `<mdmark-comments>` と同じ）
CONTEXT_CHARS = 32


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(
            {"kind": "body", "quote": " 文 ", "prefix": "前", "suffix": ""},
            {"kind": "body", "quote": "文", "prefix": "前", "suffix": ""},
            id="body",
        ),
        pytest.param(
            {"kind": "value", "key": "options[B].cons", "quote": "文", "prefix": "", "suffix": "後"},
            {"kind": "value", "key": "options[B].cons", "quote": "文", "prefix": "", "suffix": "後"},
            id="value",
        ),
    ],
)
def test_parse_location(value: dict[str, object], expected: LocationRecord) -> None:
    """本文と値の箇所を読み込む（正常系）。"""
    # 実行
    result = locations.parse_location(value)
    # 検証
    assert result == locations.Location(**expected)


@pytest.mark.parametrize(
    "value",
    [
        pytest.param([], id="not_object"),
        pytest.param({"kind": "line", "quote": "文", "prefix": "", "suffix": ""}, id="kind_unknown"),
        pytest.param({"kind": "value", "quote": "文", "prefix": "", "suffix": ""}, id="key_missing"),
        pytest.param(
            {"kind": "value", "key": "title", "quote": "  ", "prefix": "", "suffix": ""},
            id="quote_blank",
        ),
        pytest.param(
            {
                "kind": "value",
                "key": "title",
                "quote": "あ" * (MAX_TEXT_CHARS + 1),
                "prefix": "",
                "suffix": "",
            },
            id="quote_long",
        ),
        pytest.param({"kind": "body", "quote": "文", "suffix": ""}, id="prefix_missing"),
        pytest.param(
            {"kind": "body", "quote": "文", "prefix": "", "suffix": "あ" * (CONTEXT_CHARS + 1)},
            id="suffix_long",
        ),
        pytest.param({"kind": "body", "start": 1, "end": 1, "text": "文"}, id="line_range"),
    ],
)
def test_parse_location_when_invalid(value: object) -> None:
    """崩れた箇所は読み込まない（異常系）。"""
    # 実行・検証
    with pytest.raises(CommentInvalidError) as exc_info:
        locations.parse_location(value)
    assert str(exc_info.value).startswith("loc")


@pytest.mark.parametrize(
    "expected",
    [
        pytest.param(
            {"kind": "value", "key": "title", "quote": "文", "prefix": "", "suffix": ""},
            id="value",
        ),
        pytest.param(
            {"kind": "body", "quote": "文", "prefix": "前", "suffix": "後"},
            id="body",
        ),
    ],
)
def test_location_to_dict(expected: LocationRecord) -> None:
    """無いキーを書き込まない（正常系）。"""
    # 準備
    location = locations.Location(**expected)
    # 実行
    result = locations.location_to_dict(location)
    # 検証
    assert result == expected


# 値の箇所を確認する検討事項の案（B だけが短所を持つ）
OPTIONS = [
    {"key": "A", "content": "案 A"},
    {"key": "B", "content": "案 B", "cons": "数が多いと長い"},
    {"key": "C", "content": "案 C", "cons": "設定は `timeout` の値で決まる。後も値で決まる"},
]


def _body_location(quote: str, prefix: str = "", suffix: str = "") -> LocationRecord:
    """本文の箇所の引数を作る。"""
    return {"kind": "body", "quote": quote, "prefix": prefix, "suffix": suffix}


def _value_location(key: str, quote: str) -> LocationRecord:
    """前後の文字を持たない値の箇所の引数を作る。"""
    return {"kind": "value", "key": key, "quote": quote, "prefix": "", "suffix": ""}


@pytest.mark.parametrize(
    ("item_id", "body", "location"),
    [
        pytest.param(
            "A-1",
            "前の文。\n- **言い換えたい**文\n3 行目\n",
            _body_location("言い換えたい文", prefix="前の文。"),
            id="list_and_bold",
        ),
        pytest.param(
            "A-1",
            "同じ文\n間の文\n同じ文\n",
            _body_location("同じ文", prefix="同じ文間の文"),
            id="same_text_with_prefix",
        ),
        pytest.param(
            "A-1",
            "書き直した前の文。言い換えたい文\n",
            _body_location("言い換えたい文", prefix="元の前の文。", suffix="後ろの文。"),
            id="unique_quote",
        ),
        pytest.param(
            "A-1",
            "1 行目\n前半の文\n後半の文\n",
            _body_location("前半の文\n後半の文"),
            id="soft_break",
        ),
        pytest.param(
            "A-1",
            "| 名前 | 説明 |\n| --- | --- |\n| A | 内容 |\n",
            _body_location("A 内容"),
            id="table_row",
        ),
        pytest.param("A-1", "[資料](https://x)\n", _body_location("資料"), id="link"),
        pytest.param(
            "A-1",
            "詳しくは [規約](https://e.x) を読む。\n",
            _body_location("詳しくは規約を読む"),
            id="link_in_sentence",
        ),
        pytest.param(
            "A-1",
            "図は ![構成](a.png) のとおり。\n",
            _body_location("図は のとおり"),
            id="image_in_sentence",
        ),
        pytest.param("A-1", "A &amp; B\n", _body_location("&"), id="character_reference"),
        pytest.param(
            "D-1", "", _value_location("options[B].cons", "数が多いと長い"), id="option_value"
        ),
        pytest.param("D-1", "", _value_location("title", "D-1の題"), id="title_value"),
        pytest.param(
            "A-1",
            "設定は `timeout` の値で決まる。\n\n```\n値で決まる\n```\n\n後の段落も値で決まる。\n",
            _body_location("値で決まる", prefix="設定は  の"),
            id="code_in_context",
        ),
        pytest.param(
            "D-1",
            "",
            {"kind": "value", "key": "options[C].cons", "quote": "値で決まる", "prefix": "設定は  の", "suffix": ""},
            id="code_in_value",
        ),
    ],
)
def test_check_location(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    item_id: str,
    body: str,
    location: LocationRecord,
) -> None:
    """書式の記号を除外して合う箇所を通す（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", options=OPTIONS), make_item("A-1"), bodies={"A-1.mark.md": body}
    )
    workspace = store.load_workspace(root)
    item = store.find_item(workspace, item_id).item
    # 実行
    result = locations.check_location(workspace, item, locations.Location(**location))
    # 検証
    assert result is None


@pytest.mark.parametrize(
    ("item_id", "bodies", "location", "expected_in_reason"),
    [
        pytest.param(
            "A-1",
            {"A-1.mark.md": "1 行目\n2 行目\n3 行目"},
            _body_location("存在しない文"),
            "本文",
            id="quote_missing",
        ),
        pytest.param(
            "A-1",
            {"A-1.mark.md": "同じ文\n間の文\n同じ文"},
            _body_location("同じ文", prefix="無い文", suffix="無い文"),
            "本文",
            id="quote_ambiguous",
        ),
        pytest.param(
            "D-1",
            None,
            _body_location("文"),
            "本文を持ちません",
            id="no_body",
        ),
        pytest.param(
            "D-1",
            None,
            _value_location("options[Z].cons", "文"),
            "options[Z].cons",
            id="key_missing",
        ),
    ],
)
def test_check_location_when_stale(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    item_id: str,
    bodies: dict[str, str] | None,
    location: LocationRecord,
    expected_in_reason: str,
) -> None:
    """合わない箇所は理由を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item(item_id, options=OPTIONS), bodies=bodies)
    workspace = store.load_workspace(root)
    item = store.find_item(workspace, item_id).item
    # 実行
    result = locations.check_location(workspace, item, locations.Location(**location))
    # 検証
    assert result is not None
    assert expected_in_reason in result


# HTML の本文の箇所を確認する資料の本文（1 行目が style、2 行目がコメント、4 行目が段落）
HTML_BODY = (
    "<style>p { color: red }</style>\n<!-- メモ -->\n\n<p>言い<b>換え</b>たい文</p>\n<p>値は <code>timeout</code> で決まる</p>\n"
)


@pytest.mark.parametrize(
    ("location", "matches", "expected_in_reason"),
    [
        pytest.param(_body_location("言い換えたい文"), True, "", id="rendered_text"),
        pytest.param(_body_location("color"), False, "", id="hidden_style"),
        pytest.param(_body_location("timeout"), False, "本文", id="hidden_code"),
        pytest.param(_body_location("で決まる", prefix="値は  "), True, "", id="code_in_context"),
        pytest.param(_body_location("書き直した文"), False, "本文", id="quote_missing"),
    ],
)
def test_check_location_when_html_body(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    location: LocationRecord,
    *,
    matches: bool,
    expected_in_reason: str,
) -> None:
    """HTML の本文はタグを除外した描いた文と照らす（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", body="../docs/A-1.html"), bodies={"A-1.html": HTML_BODY})
    workspace = store.load_workspace(root)
    item = store.find_item(workspace, "A-1").item
    # 実行
    result = locations.check_location(workspace, item, locations.Location(**location))
    # 検証
    assert (result is None) is matches
    assert expected_in_reason in (result or "")


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        pytest.param("title", "D-1の題", id="title"),
        pytest.param("options[B].cons", "数が多いと長い", id="option_value"),
        pytest.param("options[Z].cons", None, id="option_missing"),
        pytest.param("title.x", None, id="through_string"),
    ],
)
def test_value_at(make_item: MakeItem, key: str, expected: str | None) -> None:
    """入れ子と案の中を引く（正常系）。"""
    # 準備
    item = make_item("D-1", options=OPTIONS)
    # 実行
    result = locations.value_at(store.as_item(item), key)
    # 検証
    assert result == expected


def test_normalize_selected() -> None:
    """記号と空白を除外する（正常系）。"""
    # 実行
    result = locations.normalize_selected("**太字** | `コード`\n次")
    # 検証
    assert result == "太字コード次"


@pytest.mark.parametrize(
    ("markdown", "expected"),
    [
        pytest.param("1. 項目", "項目", id="list_marker"),
        pytest.param("| --- | --- |", "", id="table_separator"),
        pytest.param("```mermaid", "", id="fence"),
        pytest.param("![図](a.png)", "", id="image"),
        pytest.param("[資料](https://x)", "資料", id="link"),
        pytest.param("A &amp; B", "A&B", id="character_reference"),
        pytest.param("前\n```\nコード\n```\n後", "前後", id="code_block"),
        pytest.param("設定は `timeout` の値", "設定はの値", id="inline_code"),
    ],
)
def test_normalize_source(markdown: str, expected: str) -> None:
    """行頭の記号・区切りの行・コード・画像・リンクの括弧と URL・文字参照を除外する（正常系）。"""
    # 実行
    result = locations.normalize_source(markdown)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("target", "quote", "expected"),
    [
        pytest.param("local-rule", "表は 2 列にする", None, id="local"),
        pytest.param("workspace-rule", "案は 3 つまで", None, id="workspace"),
        pytest.param("local-rule", "案は 3 つまで", "選んだ文が CLAUDE.local.md の本文にありません", id="other_file"),
    ],
)
def test_check_rule_location(tmp_path: Path, target: str, quote: str, expected: str | None) -> None:
    """今のそのルールのファイルに合うかを確認する（正常系）。"""
    # 準備
    original = tmp_path / "workspace-rules.md"
    original.write_text("| 区分 | ルール |\n| --- | --- |\n| 検討事項 | 案は 3 つまで |\n", encoding="utf-8")
    root = tmp_path / "ws"
    root.mkdir()
    (root / "CLAUDE.md").symlink_to(original)
    (root / "CLAUDE.local.md").write_text(
        "| 区分 | ルール |\n| --- | --- |\n| 資料 | 表は 2 列にする |\n", encoding="utf-8"
    )
    location = locations.Location(kind="body", key=None, quote=quote, prefix="", suffix="")
    # 実行
    result = locations.check_rule_location(root, target, location)
    # 検証
    assert result == expected


def test_check_rule_location_when_missing(tmp_path: Path) -> None:
    """ルールのファイルが無ければ理由を返却する（正常系）。"""
    # 準備
    location = locations.Location(kind="body", key=None, quote="案は 3 つまで", prefix="", suffix="")
    # 実行
    result = locations.check_rule_location(tmp_path, "workspace-rule", location)
    # 検証
    assert result == "CLAUDE.md がありません"


def _external_doc(make_item: MakeItem, item_id: str, path: str = "docs/a.md") -> dict[str, object]:
    """`body` を持たず、ext の develop の path を指す外部の資料の行を作る。"""
    item = make_item(item_id, external={"source": "ext", "ref": "develop", "path": path})
    del item["body"]
    return item


# 外部の資料の配信元から取得した本文
EXTERNAL_BODY = "1 行目\n言い換えたい文\n3 行目\n"


def _external_body(item: object) -> str | None:
    """配信元の本文を返却する。"""
    return EXTERNAL_BODY


def _no_external_body(item: object) -> str | None:
    """配信元から取得できない。"""
    return None


@pytest.mark.parametrize(
    ("external_body", "quote", "expected_in_reason"),
    [
        pytest.param(_external_body, "言い換えたい文", None, id="matches"),
        pytest.param(_external_body, "書き直した文", "本文", id="stale"),
        pytest.param(_no_external_body, "言い換えたい文", "配信元から取得できません", id="unavailable"),
        pytest.param(None, "言い換えたい文", "配信元から取得できません", id="no_external_body"),
    ],
)
def test_check_location_when_external(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    external_body: locations.ExternalBodyFn | None,
    quote: str,
    expected_in_reason: str | None,
) -> None:
    """外部の資料は配信元の本文と照らす（正常系）。"""
    # 準備
    root = make_workspace(_external_doc(make_item, "A-1"))
    workspace = store.load_workspace(root)
    item = store.find_item(workspace, "A-1").item
    # 実行
    result = locations.check_location(
        workspace, item, locations.Location(**_body_location(quote)), external_body=external_body
    )
    # 検証
    assert (result is None) == (expected_in_reason is None)
    assert expected_in_reason is None or expected_in_reason in (result or "")
