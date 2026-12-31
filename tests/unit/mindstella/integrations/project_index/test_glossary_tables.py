"""glossary_tables.py（資料の用語集の表の取り出しと用語集との照合）の単体テスト。"""

from __future__ import annotations

import pytest

import payload_helpers
from mindstella.integrations.project_index.glossary_tables import (
    GlossaryRow,
    GlossarySources,
    GlossaryTable,
    TermRecord,
    collect_glossary_tables,
    parse_glossary_tables,
    plan_glossary,
    split_words,
)
from mindstella.shared import store

# 用語集の表のマーカー（名前・意味・別名の列とタグ）
MARKER = '<!-- glossary: {"term": {"column": "スキル"}, "meaning": {"column": "説明"}, "aliases": {"column": "別名"}, "tags": ["スキル"]} -->'

# 用語集の表のマーカー（名前・意味の列だけ）
PLAIN_MARKER = '<!-- glossary: {"term": {"column": "スキル"}, "meaning": {"column": "説明"}} -->'

# 用語集の表の終了のマーカー
CLOSE = "<!-- /glossary -->"


def _table(*rows: str, marker: str = PLAIN_MARKER) -> str:
    """名前と意味の列の表をマーカーで囲んだ本文を返却する。"""
    return "\n".join([marker, "", "| スキル | 説明 |", "| --- | --- |", *rows, "", CLOSE, ""])


def _sources(tables: dict[str, list[GlossaryRow]], blocked: frozenset[str] = frozenset(), tags: tuple[str, ...] = ()) -> GlossarySources:
    """資料ごとの行から、表を 1 つずつ持つ照合する表を作る。"""
    return GlossarySources(
        tables={doc_id: (GlossaryTable(doc_id=doc_id, order=1, rows=tuple(rows), tags=tags),) for doc_id, rows in tables.items()},
        blocked=blocked,
        issues=(),
    )


def _row(name: str, meaning: str) -> GlossaryRow:
    """別名とやめた言い方を持たない行を作る。"""
    return GlossaryRow(name=name, meaning=meaning, aliases=(), avoid=())


def _term(item: dict[str, object], version: str = "v1") -> TermRecord:
    """用語とバージョンを作る。"""
    return TermRecord(item=store.as_item(item, "terms"), version=version)


def _no_ids(count: int) -> list[str]:
    """呼ばれたら失敗する new_ids。"""
    msg = f"new_ids が呼ばれました（{count}）"
    raise AssertionError(msg)


def test_parse_glossary_tables() -> None:
    """マーカーごとに表の行とタグを取り出す（正常系）。"""
    # 準備
    markdown = "\n".join(
        [
            MARKER,
            "",
            "| スキル | 説明 | 別名 |",
            "| --- | --- | --- |",
            "| 眠気 | 眠くする | まどろみ、眠り |",
            "|  | 説明だけ |  |",
            "| 割り込み \\| 割込 | 割り込む |  |",
            "",
            CLOSE,
        ]
    )
    # 実行
    tables, issues = parse_glossary_tables("A-1", "../docs/A-1.mark.md", markdown)
    # 検証
    assert issues == []
    assert tables == [
        GlossaryTable(
            doc_id="A-1",
            order=1,
            rows=(
                GlossaryRow(name="眠気", meaning="眠くする", aliases=("まどろみ", "眠り"), avoid=()),
                GlossaryRow(name="割り込み | 割込", meaning="割り込む", aliases=(), avoid=()),
            ),
            tags=("スキル",),
        )
    ]


def test_parse_glossary_tables_skips() -> None:
    """別名の行を指すマーカーとコードブロックの中のマーカーを数えない（正常系）。"""
    # 準備
    markdown = "\n".join(
        [
            '<!-- glossary: {"alias_row": "x"} -->',
            CLOSE,
            "```markdown",
            _table("| 中 | コードブロックの中 |"),
            "```",
            _table("| 眠気 | 眠くする |"),
        ]
    )
    # 実行
    tables, issues = parse_glossary_tables("A-1", "../docs/A-1.mark.md", markdown)
    # 検証
    assert issues == []
    assert [(table.order, [row.name for row in table.rows]) for table in tables] == [(1, ["眠気"])]


@pytest.mark.parametrize(
    ("markdown", "detail"),
    [
        pytest.param("<!-- glossary: {term: -->\n\n| スキル | 説明 |\n| --- | --- |\n| 眠気 | 眠くする |\n\n" + CLOSE, "JSON を読めません", id="json"),
        pytest.param(
            '<!-- glossary: {"term": {"column": "スキル"}, "meaning": {"column": "説明"}} -->\n\n| スキル | 意味 |\n| --- | --- |\n| 眠気 | 眠くする |\n\n' + CLOSE,
            "列がありません: 説明",
            id="column",
        ),
        pytest.param(PLAIN_MARKER + "\n\n段落だけ\n\n" + CLOSE, "範囲に表がありません", id="no_table"),
    ],
)
def test_parse_glossary_tables_when_unusable(markdown: str, detail: str) -> None:
    """解析できない JSON・無い列・範囲に表が無いマーカーを写さない表にする（異常系）。"""
    # 実行
    tables, issues = parse_glossary_tables("A-1", "../docs/A-1.mark.md", markdown)
    # 検証
    assert tables == []
    assert len(issues) == 1
    assert issues[0].blocking is True
    assert issues[0].detail.startswith(detail)


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        pytest.param("まどろみ、 眠り,眠り", ("まどろみ", "眠り"), id="separators"),
        pytest.param("空", ("空",), id="single"),
        pytest.param("、,", (), id="empty"),
    ],
)
def test_split_words(cell: str, expected: tuple[str, ...]) -> None:
    """読点とコンマで区切る（正常系）。"""
    # 実行・検証
    assert split_words(cell) == expected


def test_collect_glossary_tables() -> None:
    """資料をまたいだ同じ名前の行は先の表だけを残し、使用できない表を持つ資料は照合しない（正常系）。"""
    # 準備
    docs = [
        {"id": "A-2", "body": "../docs/A-2.mark.md"},
        {"id": "A-1", "body": "../docs/A-1.mark.md"},
        {"id": "A-3", "body": "../docs/A-3.mark.md"},
        {"id": "A-4", "body": "../docs/A-4.mark.md", "withdrawn": True},
        {"id": "A-5", "body": "../docs/A-5.html"},
        {"id": "A-6", "body": "../docs/A-6.mark.md"},
    ]
    bodies = {
        "../docs/A-1.mark.md": _table("| 眠気 | 眠くする |", "| 割り込み | 割り込む |"),
        "../docs/A-2.mark.md": _table("| 眠気 | 眠くする |", "| 加速 | 速くする |"),
        "../docs/A-3.mark.md": '<!-- glossary: {"term": {"column": "スキル"}, "meaning": {"column": "説明"}} -->\n\n| スキル | 意味 |\n| --- | --- |\n| 眠気 | 眠くする |\n\n' + CLOSE,
        "../docs/A-4.mark.md": _table("| 取り下げ | 取り下げた資料 |"),
        "../docs/A-5.html": _table("| HTML | HTML の本文 |"),
        "../docs/A-6.mark.md": "マーカーの無い本文\n",
    }
    # 実行
    sources = collect_glossary_tables([store.as_item(doc, "docs") for doc in docs], bodies)
    # 検証
    assert {doc_id: [row.name for table in tables for row in table.rows] for doc_id, tables in sources.tables.items()} == {
        "A-1": ["眠気", "割り込み"],
        "A-2": ["加速"],
    }
    assert sources.blocked == frozenset({"A-3"})
    assert [(issue.doc_id, issue.detail, issue.blocking) for issue in sources.issues] == [
        ("A-2", "眠気 は A-1 の表の行と重なります", False),
        ("A-3", "列がありません: 説明", True),
    ]


def test_plan_glossary_when_added() -> None:
    """紐づく用語の無い行を追加する（正常系）。"""
    # 準備
    sources = _sources({"A-1": [_row("眠気", "眠くする")]}, tags=("スキル",))
    # 実行
    operations = plan_glossary(sources, [], lambda count: ["G-1"])
    # 検証
    assert operations == [
        {
            "op": "create",
            "kind": "terms",
            "id": "G-1",
            "data": {"id": "G-1", "title": "眠気", "meaning": "眠くする", "tags": ["スキル"], "source_doc": "A-1"},
        }
    ]


def test_plan_glossary_when_changed() -> None:
    """表の値に合わせ、用語集の側のタグと関連を残し、取り下げを解く（正常系）。"""
    # 準備
    sources = _sources({"A-1": [_row("眠気", "強く眠くする")]}, tags=("スキル",))
    term = _term(
        {
            "id": "G-1",
            "title": "眠気",
            "meaning": "眠くする",
            "source_doc": "A-1",
            "tags": ["手で付けた"],
            "related": [{"to": "D-1", "type": "see_also"}],
            "withdrawn": True,
            "reason": "元の表から行が削除された",
            "renamed_from": ["まどろみ"],
        }
    )
    # 実行
    operations = plan_glossary(sources, [term], _no_ids)
    # 検証
    assert len(operations) == 1
    assert operations[0]["op"] == "update"
    assert operations[0]["id"] == "G-1"
    assert operations[0]["expected_version"] == "v1"
    assert operations[0]["set"] == {"meaning": "強く眠くする", "avoid": ["まどろみ"], "tags": ["手で付けた", "スキル"]}
    assert sorted(map(str, payload_helpers.entries(operations[0]["unset"]))) == ["reason", "withdrawn"]


def test_plan_glossary_when_same() -> None:
    """表と同じ用語は書き込まない（正常系）。"""
    # 準備
    sources = _sources({"A-1": [_row("眠気", "眠くする")]})
    term = _term({"id": "G-1", "title": "眠気", "meaning": "眠くする", "source_doc": "A-1"})
    # 実行
    operations = plan_glossary(sources, [term], _no_ids)
    # 検証
    assert operations == []


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        pytest.param([{"name": "スキル"}], [], id="same"),
        pytest.param([{"name": "手で付けた", "main": True}], [{"tags": ["手で付けた", "スキル"]}], id="added"),
    ],
)
def test_plan_glossary_when_tag_objects(tags: list[dict[str, object]], expected: list[dict[str, object]]) -> None:
    """project-index が名前のオブジェクトで返却したタグを名前の並びで比べ、書き込むタグは名前の文字列にする（正常系）。"""
    # 準備
    sources = _sources({"A-1": [_row("眠気", "眠くする")]}, tags=("スキル",))
    term = _term({"id": "G-1", "title": "眠気", "meaning": "眠くする", "source_doc": "A-1", "tags": tags})
    # 実行
    operations = plan_glossary(sources, [term], _no_ids)
    # 検証
    assert [operation["set"] for operation in operations] == expected


def test_plan_glossary_when_renamed() -> None:
    """意味が同じ行が 1 つだけ別の名前で現れたら名前の変更にする（正常系）。"""
    # 準備
    sources = _sources({"A-1": [_row("まどろみ", "眠くする")]})
    term = _term({"id": "G-1", "title": "眠気", "meaning": "眠くする", "source_doc": "A-1"})
    # 実行
    operations = plan_glossary(sources, [term], _no_ids)
    # 検証
    assert len(operations) == 1
    assert operations[0]["op"] == "update"
    assert operations[0]["set"] == {"title": "まどろみ", "avoid": ["眠気"], "renamed_from": ["眠気"]}


@pytest.mark.parametrize(
    ("rows", "created"),
    [
        pytest.param([], [], id="removed"),
        pytest.param([_row("まどろみ", "眠くする"), _row("うたた寝", "眠くする")], ["G-2", "G-3"], id="ambiguous"),
    ],
)
def test_plan_glossary_when_row_removed(rows: list[GlossaryRow], created: list[str]) -> None:
    """行が無くなり名前の変更でもない用語を取り下げにする（正常系）。"""
    # 準備
    sources = _sources({"A-1": rows})
    term = _term({"id": "G-1", "title": "眠気", "meaning": "眠くする", "source_doc": "A-1"})
    # 実行
    operations = plan_glossary(sources, [term], lambda count: ["G-2", "G-3"][:count])
    # 検証
    assert {"op": "update", "id": "G-1", "expected_version": "v1", "set": {"withdrawn": True, "reason": "元の表から行が削除された"}, "unset": []} in operations
    assert [operation["id"] for operation in operations if operation["op"] == "create"] == created


def test_plan_glossary_when_source_removed() -> None:
    """元の資料が無くなった用語を取り下げにし、使用できない表を持つ資料の用語は変えない（正常系）。"""
    # 準備
    sources = _sources({}, blocked=frozenset({"A-2"}))
    terms = [
        _term({"id": "G-1", "title": "眠気", "meaning": "眠くする", "source_doc": "A-1"}),
        _term({"id": "G-2", "title": "加速", "meaning": "速くする", "source_doc": "A-2"}),
        _term({"id": "G-3", "title": "手で追加", "meaning": "手で追加した用語"}),
    ]
    # 実行
    operations = plan_glossary(sources, terms, _no_ids)
    # 検証
    assert operations == [
        {
            "op": "update",
            "id": "G-1",
            "expected_version": "v1",
            "set": {"withdrawn": True, "reason": "元の資料が取り下げ・削除されたか、用語集の表が無くなった"},
            "unset": [],
        }
    ]


def test_plan_glossary_when_manual_term() -> None:
    """手で追加した同じ名前の用語に紐づける（正常系）。"""
    # 準備
    sources = _sources({"A-1": [_row("眠気", "眠くする")]})
    term = _term({"id": "G-1", "title": "眠気", "meaning": "手で付けた意味"})
    # 実行
    operations = plan_glossary(sources, [term], _no_ids)
    # 検証
    assert operations == [
        {"op": "update", "id": "G-1", "expected_version": "v1", "set": {"meaning": "眠くする", "source_doc": "A-1"}, "unset": []}
    ]
