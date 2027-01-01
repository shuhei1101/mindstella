"""resume.py（MindStella のセッションの再開の状況と注入文）の単体テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import jinja2
import pytest
import yaml

import payload_helpers
from mindstella.features.sessions import resume
from mindstella.shared import prompt_files
from mindstella.shared.history import read_point
from mindstella.shared.prompt_files import TextFile

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fixture_types import MakeItem, MakeThread, MakeWorkspace, WriteThreads


def _write_last_seq(root: Path, last_seq: int) -> None:
    """ワークスペースの changes.yaml を、まとまり 0 件・まだまとめていない変更なしの last_seq で書き込む。"""
    path = root / ".mindstella" / "changes.yaml"
    data: dict[str, object] = {"last_seq": last_seq, "sets": [], "pending": {"added": [], "changed": []}}
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def _status(**changes: object) -> dict[str, object]:
    """注入文を描く元の、件数 0 の再開の状況に引き渡したキーを重ねて返却する。"""
    status: dict[str, object] = {
        "trigger": "resume",
        "awaiting_threads": 0,
        "user_choices": 0,
        "changed": [],
        "changed_more": 0,
        "removed": [],
        "removed_more": 0,
        "needs_review": [],
        "needs_review_more": 0,
        "in_progress": [],
        "in_progress_more": 0,
        "flow": None,
        "migration": None,
        "until_seq": 0,
        "session_prompts": [],
        "compact_docs": [],
    }
    status.update(changes)
    return status


def _notes(make_item: MakeItem, count: int) -> list[dict[str, object]]:
    """N-1 から N-{count} までの、どれも時点 1 より後に追加したメモを返却する。"""
    return [make_item(f"N-{number}", seq=number + 1, added_seq=number + 1) for number in range(1, count + 1)]


def test_summarize_resume(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    tmp_path: Path,
) -> None:
    """変更・要見直し・進行中・取り込み待ちをまとめ、何も書き込まない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", status="要見直し", seq=5, added_seq=1),
        make_item("D-2", seq=2, added_seq=2),
        make_item("T-1", status="進行中", seq=4, added_seq=4),
    )
    _write_last_seq(root, 5)
    write_threads(root, make_thread("TH-1"))
    state_root = tmp_path / "state"
    read_point.save_read_seq(root, 3, state_root=state_root)
    # 実行
    result = resume.summarize_resume(root, "resume", state_root=state_root)
    # 検証
    assert result["trigger"] == "resume"
    assert [item["id"] for item in payload_helpers.rows(result["changed"])] == ["T-1", "D-1"]
    assert result["needs_review"] == [{"id": "D-1", "title": "D-1の題"}]
    assert result["in_progress"] == [{"id": "T-1", "title": "T-1の題"}]
    assert result["awaiting_threads"] == 1
    assert result["user_choices"] == 0
    assert result["until_seq"] == 5
    assert result["changed_more"] == 0
    assert result["removed_more"] == 0
    assert result["needs_review_more"] == 0
    assert result["in_progress_more"] == 0
    assert result["compact_docs"] == []
    assert read_point.load_read_seq(root, state_root=state_root) == 3


def test_summarize_resume_when_user_choices(
    make_workspace: MakeWorkspace, make_item: MakeItem, tmp_path: Path
) -> None:
    """利用者が案を選んだ検討事項を数え、注入文に件数を入れる（正常系）。"""
    # 準備
    options = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]
    chosen = {"key": "B", "at": "2026-10-01T00:00:00+00:00"}
    root = make_workspace(
        make_item("D-1", options=options, user_choice=chosen),
        make_item("D-2", options=options, user_choice=chosen),
        make_item("D-3", options=options),
    )
    _write_last_seq(root, 0)
    decisions_before = (root / ".mindstella" / "decisions.yaml").read_bytes()
    # 実行
    result = resume.summarize_resume(root, "resume", state_root=tmp_path / "state")
    # 検証
    assert (result["user_choices"], result["awaiting_threads"]) == (2, 0)
    context = str(result["context"])
    assert "2" in context
    assert "D-1" not in context
    assert "D-2" not in context
    assert (root / ".mindstella" / "decisions.yaml").read_bytes() == decisions_before


def _write_common_prompts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: bytes) -> Path:
    """`XDG_CONFIG_HOME` を一時フォルダにし、共通のセッションプロンプトを書き込む。"""
    path = tmp_path / "config" / "mindstella" / "session-prompts.md"
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return path


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("startup", id="startup"),
        pytest.param("resume", id="resume"),
        pytest.param("clear", id="clear"),
        pytest.param("compact", id="compact"),
    ],
)
def test_summarize_resume_when_session_prompts(
    make_workspace: MakeWorkspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    """どの契機でも、共通の後にワークスペースのセッションプロンプトを注入文に入れる（正常系）。"""
    # 準備
    common = _write_common_prompts(tmp_path, monkeypatch, "共通 R1\n".encode())
    root = make_workspace(raw_files={"session-prompts.md": "固有 R2\n"})
    _write_last_seq(root, 0)
    # 実行
    result = resume.summarize_resume(root, source, state_root=tmp_path / "state")
    # 検証
    assert result["session_prompts"] == [
        {"path": str(common), "status": "inlined", "reason": None},
        {"path": str(root / ".mindstella" / "session-prompts.md"), "status": "inlined", "reason": None},
    ]
    context = str(result["context"])
    assert "共通 R1\n\n固有 R2" in context[context.index("セッションプロンプト") :]


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        pytest.param(None, [], id="missing"),
        pytest.param(b"\xff\xfe", [("unreadable", "UnicodeDecodeError")], id="unreadable"),
    ],
)
def test_summarize_resume_when_no_session_prompts(
    make_workspace: MakeWorkspace,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    content: bytes | None,
    expected: list[tuple[str, str]],
) -> None:
    """入れる本文も参照の行も無ければ、セクションを持たない（正常系）。"""
    # 準備
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    if content is not None:
        _write_common_prompts(tmp_path, monkeypatch, content)
    root = make_workspace()
    _write_last_seq(root, 0)
    # 実行
    result = resume.summarize_resume(root, "resume", state_root=tmp_path / "state")
    # 検証
    rows = payload_helpers.rows(result["session_prompts"])
    assert [(row["status"], str(row["reason"]).split(":")[0]) for row in rows] == expected
    assert "セッションプロンプト" not in str(result["context"])


def test_summarize_resume_when_no_read_point(
    make_workspace: MakeWorkspace, make_item: MakeItem, tmp_path: Path
) -> None:
    """前回参照した時点が無ければ変更を返却しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", seq=4, added_seq=4))
    _write_last_seq(root, 4)
    # 実行
    result = resume.summarize_resume(root, "startup", state_root=tmp_path / "state")
    # 検証
    assert result["trigger"] == "startup"
    assert result["changed"] == []
    assert result["removed"] == []
    assert result["until_seq"] == 4


def test_summarize_resume_when_over_limit(
    make_workspace: MakeWorkspace, make_item: MakeItem, tmp_path: Path
) -> None:
    """上限を超えた分は件数だけにする（正常系）。"""
    # 準備
    root = make_workspace(*_notes(make_item, 25))
    _write_last_seq(root, 26)
    state_root = tmp_path / "state"
    read_point.save_read_seq(root, 1, state_root=state_root)
    # 実行
    result = resume.summarize_resume(root, "resume", state_root=state_root)
    # 検証
    assert len(payload_helpers.entries(result["changed"])) == 20
    assert result["changed_more"] == 5


def test_summarize_resume_when_migrated(make_workspace: MakeWorkspace, tmp_path: Path) -> None:
    """通知していない移し替えの報告を返却し、削除しない（正常系）。"""
    # 準備
    root = make_workspace()
    _write_last_seq(root, 0)
    state_root = tmp_path / "state"
    read_point.save_migration_report(
        root,
        {"not_carried": [{"item": "D-1", "key": "attrs", "value": "x"}], "provisional": []},
        state_root=state_root,
    )
    # 実行
    first = resume.summarize_resume(root, "resume", state_root=state_root)
    second = resume.summarize_resume(root, "resume", state_root=state_root)
    # 検証
    assert payload_helpers.row(first["migration"])["not_carried"] == [
        {"item": "D-1", "key": "attrs", "value": "x"}
    ]
    assert payload_helpers.row(second["migration"])["not_carried"] == [
        {"item": "D-1", "key": "attrs", "value": "x"}
    ]


def test_render_context() -> None:
    """状況と案内を描く（正常系）。"""
    # 準備
    status = _status(
        trigger="resume",
        awaiting_threads=1,
        changed=[{"id": "D-1", "kind": "decisions", "title": "保存の方式", "updated_by": "user"}],
        needs_review=[{"id": "D-1", "title": "保存の方式"}],
        in_progress=[{"id": "T-1", "title": "画面を作る"}],
        flow={"source": "aituber", "doc": "flow-script"},
    )
    # 実行
    result = prompt_files.render_context(status, prompt_file=resume.PROMPT_FILE)
    # 検証
    assert "再開" in result
    assert "1" in result
    assert "D-1" in result
    assert "T-1" in result
    assert "flow-script" in result
    assert "mindstella/startup" in result
    assert "changes_since_read" not in result
    assert "/mindstella:" not in result


def test_render_context_when_overflow_or_migrated() -> None:
    """超えた分と移し替えの報告を描く（正常系）。"""
    # 準備
    status = _status(
        trigger="startup",
        changed=[{"id": "N-1", "kind": "notes", "title": "メモ", "updated_by": "ai"}],
        changed_more=5,
        migration={"not_carried": [{"item": "D-1", "key": "attrs", "value": "社内"}], "provisional": []},
        flow=None,
    )
    # 実行
    result = prompt_files.render_context(status, prompt_file=resume.PROMPT_FILE)
    # 検証
    assert "起動" in result
    assert "5" in result
    assert "changes_since_read" in result
    assert "社内" in result
    assert "進め方の文書" not in result


@pytest.mark.parametrize(
    ("count", "expected"), [pytest.param(3, True, id="chosen"), pytest.param(0, False, id="none")]
)
def test_render_context_when_user_choices(count: int, *, expected: bool) -> None:
    """利用者が案を選んだ検討事項が 1 件以上のときだけ件数を描く（正常系）。"""
    # 準備
    status = _status(user_choices=count)
    # 実行
    result = prompt_files.render_context(status, prompt_file=resume.PROMPT_FILE)
    # 検証
    assert ("案を選んだ検討事項" in result) == expected
    if expected:
        assert "3" in result
        assert "user_choices" in result


def test_render_context_when_kept_files() -> None:
    """そのまま残したファイルのパスと理由を 1 件ずつ描く（正常系）。"""
    # 準備
    status = _status(
        migration={
            "not_carried": [],
            "provisional": [],
            "kept_files": [
                {"path": "CLAUDE.md", "reason": "リンクのため"},
                {"path": ".mindstella/rules.yaml", "reason": "決まりが残っている"},
            ],
        }
    )
    # 実行
    result = prompt_files.render_context(status, prompt_file=resume.PROMPT_FILE)
    # 検証
    lines = [line for line in result.splitlines() if line.startswith(("- CLAUDE.md: ", "- .mindstella/rules.yaml: "))]
    assert ["リンクのため" in line or "決まりが残っている" in line for line in lines] == [True, True]
    assert "移せなかった値" not in result
    assert "仮の値" not in result


def test_render_context_when_session_prompts() -> None:
    """セッションプロンプトの本文をテンプレートとして解釈しない（正常系）。"""
    # 準備
    prompts = [
        {"path": "/a.md", "status": "inlined", "reason": None, "body": "{{ x }} {% if %}"},
        {"path": "/b.md", "status": "referenced", "reason": None, "body": None},
        {"path": "/c.md", "status": "unreadable", "reason": "理由", "body": None},
    ]
    # 実行
    result = prompt_files.render_context(_status(session_prompts=prompts), prompt_file=resume.PROMPT_FILE)
    # 検証
    section = result[result.index("セッションプロンプト") :]
    assert all(word in section for word in ("{{ x }} {% if %}", "/b.md", "Read"))
    assert "/c.md" not in result


def test_render_context_when_undefined(tmp_path: Path) -> None:
    """変数が足りなければ描かない（異常系）。"""
    # 準備
    prompt_file = tmp_path / "broken.yaml"
    prompt: dict[str, object] = {
        "id": "broken",
        "name": "壊れた注入文",
        "description": "vars に無い変数を使う",
        "kind": "hook",
        "lang": "ja",
        "vars": {},
        "parts": [{"id": "body", "texts": [{"lang": "ja", "text": "{{ missing }}"}]}],
    }
    prompt_file.write_text(yaml.safe_dump(prompt, allow_unicode=True), encoding="utf-8")
    # 実行・検証
    with pytest.raises(jinja2.UndefinedError, match="missing"):
        prompt_files.render_context(_status(), prompt_file=prompt_file)



def test_load_compact_docs(tmp_path: Path) -> None:
    """相対パスをワークスペースの直下から解決して並びの順に読み込む（正常系）。"""
    # 準備
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "M1.md").write_text("M1 の本文", encoding="utf-8")
    (tmp_path / "docs" / "M2.md").write_text("M2 の本文", encoding="utf-8")
    # 実行
    result = resume.load_compact_docs(tmp_path, ["docs/M2.md", "docs/M1.md"])
    # 検証
    assert result == [
        TextFile(path="docs/M2.md", body="M2 の本文", reason=None),
        TextFile(path="docs/M1.md", body="M1 の本文", reason=None),
    ]


def _make_nothing(root: Path) -> None:
    """読み込む文書を作らない。"""


def _make_folder(root: Path) -> None:
    """読み込む文書のパスにフォルダを作る。"""
    (root / "docs" / "broken.md").mkdir()


def _make_not_utf8(root: Path) -> None:
    """読み込む文書を UTF-8 でないバイト列で作る。"""
    (root / "docs" / "broken.md").write_bytes(b"\xff\xfe\xfa")


@pytest.mark.parametrize(
    ("make_target", "reason"),
    [
        pytest.param(_make_nothing, "FileNotFoundError", id="missing"),
        pytest.param(_make_folder, "IsADirectoryError", id="folder"),
        pytest.param(_make_not_utf8, "UnicodeDecodeError", id="not_utf8"),
    ],
)
def test_load_compact_docs_when_unreadable(tmp_path: Path, make_target: Callable[[Path], object], reason: str) -> None:
    """読み込めない文書は理由を持たせて残りを続ける（正常系）。"""
    # 準備
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "M1.md").write_text("M1 の本文", encoding="utf-8")
    make_target(tmp_path)
    # 実行
    result = resume.load_compact_docs(tmp_path, ["docs/broken.md", "docs/M1.md"])
    # 検証
    assert result[0].path == "docs/broken.md"
    assert result[0].body is None
    assert result[0].reason is not None
    assert reason in result[0].reason
    assert result[1] == TextFile(path="docs/M1.md", body="M1 の本文", reason=None)


def _text(path: str, body: str | None, reason: str | None = None) -> TextFile:
    """読み込んだファイル 1 件を作る。"""
    return TextFile(path=path, body=body, reason=reason)


def _statuses(rows: list[dict[str, str | None]]) -> list[str | None]:
    """ファイルごとの扱いの値を返却する。"""
    return [row["status"] for row in rows]


def test_fit_context() -> None:
    """上限に収まるものは全て本文にする（正常系）。"""
    # 準備
    prompt, first, second = "零" * 100, "一" * 100, "二" * 100
    # 実行
    result = resume.fit_context(
        _status(trigger="compact"),
        session_prompts=[_text("/S1.md", prompt)],
        compact_docs=[_text("docs/M1.md", first), _text("docs/M2.md", second)],
    )
    # 検証
    assert result.session_prompts == [{"path": "/S1.md", "status": "inlined", "reason": None}]
    assert result.compact_docs == [
        {"path": "docs/M1.md", "status": "inlined", "reason": None},
        {"path": "docs/M2.md", "status": "inlined", "reason": None},
    ]
    assert result.context.index(prompt) < result.context.index(first) < result.context.index(second)
    assert len(result.context) <= 8000


@pytest.mark.parametrize(
    ("prompts", "docs", "expected", "path"),
    [
        pytest.param(
            [_text("/S1.md", "長" * 9000), _text("/S2.md", "二" * 100)],
            [_text("docs/M1.md", "一" * 100)],
            (["referenced", "inlined"], ["inlined"]),
            "/S1.md",
            id="prompt",
        ),
        pytest.param(
            [_text("/S1.md", "二" * 100)],
            [_text("docs/M1.md", "長" * 9000), _text("docs/M2.md", "一" * 100)],
            (["inlined"], ["referenced", "inlined"]),
            "docs/M1.md",
            id="doc",
        ),
    ],
)
def test_fit_context_when_over_limit(
    prompts: list[TextFile], docs: list[TextFile], expected: tuple[list[str], list[str]], path: str
) -> None:
    """収まらないものは参照の行にし、後ろのものが収まれば本文にする（正常系）。"""
    # 実行
    result = resume.fit_context(_status(trigger="compact"), session_prompts=prompts, compact_docs=docs)
    # 検証
    assert (_statuses(result.session_prompts), _statuses(result.compact_docs)) == expected
    assert all(word in result.context for word in (path, "Read", "一" * 100, "二" * 100))
    assert "長" * 9000 not in result.context
    assert len(result.context) <= 8000


def test_fit_context_when_prompt_first() -> None:
    """両方は収まらない場合、セッションプロンプトを先に本文にする（正常系）。"""
    # 実行
    result = resume.fit_context(
        _status(trigger="compact"),
        session_prompts=[_text("/S1.md", "零" * 4000)],
        compact_docs=[_text("docs/M1.md", "一" * 4000)],
    )
    # 検証
    assert (_statuses(result.session_prompts), _statuses(result.compact_docs)) == (["inlined"], ["referenced"])


def test_fit_context_when_base_over_limit() -> None:
    """共通の文と参照の行だけで上限を超えるときは、全てを参照の行にする（正常系）。"""
    # 準備
    changed = [{"id": "N-1", "kind": "notes", "title": "題" * 8000, "updated_by": "ai"}]
    # 実行
    result = resume.fit_context(
        _status(trigger="compact", changed=changed),
        session_prompts=[_text("/S1.md", "零" * 10)],
        compact_docs=[_text("docs/M1.md", "一" * 10)],
    )
    # 検証
    assert (_statuses(result.session_prompts), _statuses(result.compact_docs)) == (["referenced"], ["referenced"])
    assert ("零" * 10 in result.context, "一" * 10 in result.context) == (False, False)


def test_fit_context_when_unreadable() -> None:
    """読み込めない文書はパスと理由の行にし、読み込めないセッションプロンプトは入れない（正常系）。"""
    # 準備
    reason = "UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff"
    # 実行
    result = resume.fit_context(
        _status(trigger="compact"),
        session_prompts=[_text("/S1.md", None, reason)],
        compact_docs=[_text("docs/M1.md", None, reason), _text("docs/M2.md", "二" * 10)],
    )
    # 検証
    assert result.session_prompts == [{"path": "/S1.md", "status": "unreadable", "reason": reason}]
    assert result.compact_docs == [
        {"path": "docs/M1.md", "status": "unreadable", "reason": reason},
        {"path": "docs/M2.md", "status": "inlined", "reason": None},
    ]
    assert all(word in result.context for word in ("docs/M1.md", reason))
    assert "/S1.md" not in result.context
    assert "セッションプロンプト" not in result.context


@pytest.mark.parametrize(
    ("source", "word", "has_docs"),
    [
        pytest.param("compact", "圧縮しました", True, id="compact"),
        pytest.param("resume", "再開しました", False, id="resume"),
        pytest.param("startup", "起動しました", False, id="startup"),
    ],
)
def test_unavailable_context(source: str, word: str, *, has_docs: bool) -> None:
    """契機ごとに、状況の代わりに取得する案内を持つ注入文を描く（正常系）。"""
    # 準備
    body = "一" * 100
    # 実行
    result = resume.unavailable_context(
        source,
        session_prompts=[_text("/S1.md", "セッションの指示")],
        compact_docs=[TextFile(path="docs/M1.md", body=body, reason=None)],
        flow={"source": "src", "doc": "doc"},
    )
    # 検証
    tools = ("threads", "user_choices", "changes_since_read")
    assert all(part in result for part in (word, "セッションの指示", "配信元 src の doc", "mindstella/startup", *tools))
    assert "件です" not in result
    assert (body in result) is has_docs
    assert ("参照し直してから作業を続けてください" in result) is has_docs


def test_unavailable_context_when_over_limit() -> None:
    """長い文書は参照の行にして上限に収める（正常系）。"""
    # 準備
    docs = [TextFile(path="docs/M1.md", body="一" * 9000, reason=None)]
    # 実行
    result = resume.unavailable_context("compact", session_prompts=[], compact_docs=docs, flow=None)
    # 検証
    assert len(result) <= 8000
    assert "- docs/M1.md" in result
    assert "Read" in result
    assert "セッションプロンプト" not in result
    assert "進め方の文書は、" not in result
