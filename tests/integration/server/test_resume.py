"""再開の状況（POST /_admin/sessions/{session}/resume）の結合テスト。"""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_dicts, as_list, as_str
from record_write_helpers import write_items
from workspace_fixtures import RECORD_DIR, TEST_SESSION_ID

from .history_helpers import read_changes

if TYPE_CHECKING:
    from pathlib import Path

    from session_fixtures import SessionWorld

    from .fixture_types import MakePost, MakeThread, SnapshotTree, WriteThreads

# 状態に無い MindStella のセッションの ID
UNKNOWN_SESSION_ID = "S-ffffffffffff"

# 圧縮の後に参照し直す指示の行（session-start.yaml の部品 compact-reread）
COMPACT_REREAD_LINE = "圧縮でこれまでの指示が要約されています。進め方の文書とエージェントフローを参照し直してから作業を続けてください。"

# 圧縮の後に注入する文書の本文
M1_BODY = "# 進め方の補足\n\nM1 の本文です。\n"
M2_BODY = "# 用語の補足\n\nM2 の本文です。\n"

# 注入文の上限（8,000 文字）を 1 件で超える文書の本文と、収まる文書の本文
LONG_BODY = "ぬ" * 9000
SHORT_BODY = "S の本文" + "ね" * 95

# 読み込めないプロンプトのログのイベント名と、標準エラーの行が届くまで待つ秒数
UNREADABLE_EVENT = "mindstella.prompt_files.unreadable"
LOG_SETTLE_SEC = 1.0

# 前回参照した時点より前に追加する項目（要見直しの D-1・進行中の T-1・未決定の D-2）
ITEMS = [
    ("decisions", {"title": "見直す問い", "status": "要見直し", "options": [{"key": "A", "content": "案 A"}]}),
    ("tasks", {"title": "進めている作業", "task_type": "作業", "status": "進行中"}),
    ("decisions", {"title": "まだ決めない問い", "status": "未決定", "options": [{"key": "A", "content": "案 A"}]}),
]


def _start(world: SessionWorld) -> tuple[Path, Path]:
    """ワークスペースを作り、MindStella のセッションを状態に書き込んで、フォルダと状態のフォルダを返却する。"""
    world.start()
    workspace_id = str(world.create_workspace()["id"])
    world.write_session(workspace_id, session=TEST_SESSION_ID)
    return world.folder(), world.session_file(workspace_id).parent


def _start_with_compact_docs(world: SessionWorld, docs: dict[str, str]) -> tuple[Path, dict[str, bytes]]:
    """圧縮の後に注入する文書の並びを config.yaml に記載し、文書を書き込んで、フォルダと書き込んだ後の中身を返却する。"""
    root, _state = _start(world)
    config_path = root / RECORD_DIR / "config.yaml"
    config = as_dict(cast("object", yaml.safe_load(config_path.read_text(encoding="utf-8"))))
    config["compact_docs"] = list(docs)
    config_path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
    for path, body in docs.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(body, encoding="utf-8")
    contents = {path: (root / path).read_bytes() for path in [*docs, f"{RECORD_DIR}/config.yaml"]}
    return root, contents


def _write_bytes_if_given(path: Path, body: bytes | None) -> None:
    """中身を引き渡したときだけファイルを書き込む。"""
    if body is not None:
        path.write_bytes(body)


def _resume(world: SessionWorld, source: str, session_id: str = TEST_SESSION_ID) -> tuple[int, dict[str, object]]:
    """再開の状況を求める。"""
    return world.api("POST", f"/_admin/sessions/{session_id}/resume", {"source": source})


def test_normal(
    session_world: SessionWorld,
    make_thread: MakeThread,
    make_post: MakePost,
    write_threads: WriteThreads,
) -> None:
    """再開のとき、前回参照した後の変更と要見直し・進行中・取り込み待ちを返却し、前回参照した時点は進めない（正常系）。"""
    # 準備
    world = session_world
    root, state = _start(world)
    server = world.servers[0]
    write_items(server.call, str(root), add=ITEMS)
    read_seq = read_changes(root)["last_seq"]
    (state / "read_point.json").write_text(json.dumps({"read_seq": read_seq}), encoding="utf-8")
    write_items(server.call, str(root), update={"D-1": {"title": "書き換えた問い"}})
    write_threads(root, make_thread("TH-1", make_post("TH-1-1")))
    # 実行
    status, body = _resume(world, "resume")
    _again_status, again = _resume(world, "resume")
    # 検証
    assert status == 200
    assert (body["trigger"], body["awaiting_threads"]) == ("resume", 1)
    assert body["changed"] == [{"id": "D-1", "kind": "decisions", "title": "書き換えた問い", "updated_by": "ai"}]
    assert body["needs_review"] == [{"id": "D-1", "title": "書き換えた問い"}]
    assert body["in_progress"] == [{"id": "T-1", "title": "進めている作業"}]
    # 次の候補を返却せず、未決定の D-2 を並べない
    assert "next" not in body
    assert "D-2" not in json.dumps(body, ensure_ascii=False)
    # 前回参照した時点は進めない
    assert body["until_seq"] == read_changes(root)["last_seq"]
    assert cast("object", json.loads((state / "read_point.json").read_text(encoding="utf-8"))) == {"read_seq": read_seq}
    assert again["changed"] == body["changed"]
    # 注入文
    context = as_str(body["context"])
    assert "再開しました。取り込み待ちのコメントのスレッドは 1 件です。" in context
    assert "- D-1 書き換えた問い" in context
    assert "- T-1 進めている作業" in context
    assert "mindstella/startup" in context
    assert "/mindstella:" not in context


def test_normal_when_startup(session_world: SessionWorld) -> None:
    """前回参照した時点が無いときは変更を返却せず、今の通し番号を until_seq で返却する（正常系）。"""
    # 準備
    world = session_world
    root, state = _start(world)
    write_items(world.servers[0].call, str(root), add=ITEMS[:1])
    # 実行
    status, body = _resume(world, "startup")
    # 検証
    assert status == 200
    assert body["trigger"] == "startup"
    assert (body["changed"], body["removed"]) == ([], [])
    assert body["until_seq"] == read_changes(root)["last_seq"]
    assert not (state / "read_point.json").exists()
    assert "起動しました。" in as_str(body["context"])


def test_error_when_unknown_session(session_world: SessionWorld, snapshot_tree: SnapshotTree) -> None:
    """状態に無い session には 404 を返却し、何も書き込まない（異常系）。"""
    # 準備
    world = session_world
    _start(world)
    before = snapshot_tree(world.state_root)
    # 実行
    status, _body = _resume(world, "compact", session_id=UNKNOWN_SESSION_ID)
    # 検証
    assert status == 404
    assert snapshot_tree(world.state_root) == before


def test_normal_when_user_choices(
    session_world: SessionWorld,
    write_threads: WriteThreads,
) -> None:
    """利用者が案を選んだ検討事項の件数を返却し、注入文に件数だけを入れる（正常系）。"""
    # 準備
    world = session_world
    root, _state = _start(world)
    decision = {"status": "未決定", "options": [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]}
    write_items(
        world.servers[0].call,
        str(root),
        add=[("decisions", {"title": f"問い {n}", **decision}) for n in (1, 2, 3)],
    )
    decisions_path = root / RECORD_DIR / "decisions.yaml"
    record = as_dict(cast("object", yaml.safe_load(decisions_path.read_text(encoding="utf-8"))))
    for item, key in zip(as_list(record["items"])[:2], ("A", "B"), strict=True):
        as_dict(item)["user_choice"] = {"key": key, "at": "2026-11-01T00:00:00+00:00"}
    decisions_path.write_text(yaml.safe_dump(record, allow_unicode=True, sort_keys=False), encoding="utf-8")
    write_threads(root)
    before = decisions_path.read_bytes()
    # 実行
    status, body = _resume(world, "compact")
    # 検証
    assert status == 200
    assert (body["awaiting_threads"], body["user_choices"]) == (0, 2)
    context = as_str(body["context"])
    assert "利用者がプレビューで案を選んだ検討事項は 2 件です。" in context
    assert "D-1" not in context
    assert "D-2" not in context
    assert decisions_path.read_bytes() == before


def test_normal_when_compacted(session_world: SessionWorld) -> None:
    """圧縮の後は、再開と同じ状況に参照し直す指示と設定の文書の本文を続けた注入文を返却する（正常系）。"""
    # 準備
    world = session_world
    root, before = _start_with_compact_docs(world, {"docs/M1.md": M1_BODY, "docs/M2.md": M2_BODY})
    # 実行
    status, body = _resume(world, "compact")
    # 検証
    assert status == 200
    assert body["trigger"] == "compact"
    context = as_str(body["context"])
    assert "圧縮しました。" in context
    assert COMPACT_REREAD_LINE in context
    assert "mindstella/startup" in context
    # 共通の文の後ろに、M1・M2 の見出しと本文をこの順に持つ
    positions = [
        context.index("mindstella/startup"),
        context.index("## docs/M1.md"),
        context.index(M1_BODY.strip()),
        context.index("## docs/M2.md"),
        context.index(M2_BODY.strip()),
    ]
    assert positions == sorted(positions)
    assert body["compact_docs"] == [
        {"path": "docs/M1.md", "status": "inlined", "reason": None},
        {"path": "docs/M2.md", "status": "inlined", "reason": None},
    ]
    assert len(context) <= 8000
    assert {path: (root / path).read_bytes() for path in before} == before


def test_normal_when_compact_doc_over_limit(session_world: SessionWorld) -> None:
    """上限に収まらない文書はパスと Read で参照する指示にし、収まる文書は本文を入れる（正常系）。"""
    # 準備
    world = session_world
    _start_with_compact_docs(world, {"docs/L.md": LONG_BODY, "docs/S.md": SHORT_BODY})
    # 実行
    status, body = _resume(world, "compact")
    # 検証
    assert status == 200
    assert body["compact_docs"] == [
        {"path": "docs/L.md", "status": "referenced", "reason": None},
        {"path": "docs/S.md", "status": "inlined", "reason": None},
    ]
    context = as_str(body["context"])
    assert "- docs/L.md（長いため本文を入れていません。Read で参照してください）" in context
    assert "ぬぬぬぬぬぬぬぬぬぬ" not in context
    assert SHORT_BODY in context
    assert len(context) <= 8000


def test_normal_when_compact_doc_missing(session_world: SessionWorld) -> None:
    """読み込めない文書はパスと理由の 1 行にして、残りの文書を入れる（正常系）。"""
    # 準備
    world = session_world
    root, _before = _start_with_compact_docs(world, {"docs/M1.md": M1_BODY, "docs/M2.md": M2_BODY})
    (root / "docs" / "M2.md").unlink()
    # 実行
    status, body = _resume(world, "compact")
    # 検証
    assert status == 200
    docs = as_dicts(body["compact_docs"])
    assert docs[0] == {"path": "docs/M1.md", "status": "inlined", "reason": None}
    assert (docs[1]["path"], docs[1]["status"]) == ("docs/M2.md", "unreadable")
    assert as_str(docs[1]["reason"]).startswith("FileNotFoundError")
    context = as_str(body["context"])
    assert M1_BODY.strip() in context
    assert f"- docs/M2.md（読み込めませんでした: {as_str(docs[1]['reason'])}）" in context


def test_normal_when_resume_without_compact_docs(session_world: SessionWorld) -> None:
    """圧縮でない再開では、設定の文書を読み込まず、参照し直す指示も入れない（正常系）。"""
    # 準備
    world = session_world
    _start_with_compact_docs(world, {"docs/M1.md": M1_BODY, "docs/M2.md": M2_BODY})
    # 実行
    status, body = _resume(world, "resume")
    # 検証
    assert status == 200
    assert (body["trigger"], body["compact_docs"]) == ("resume", [])
    context = as_str(body["context"])
    assert M1_BODY.strip() not in context
    assert M2_BODY.strip() not in context
    assert COMPACT_REREAD_LINE not in context


# 共通とワークスペースのセッションプロンプト・共通のターンプロンプトの本文
S1_BODY = "## 起動の後\n\n- `{{ x }}` をそのまま表示する\n- 共通の S1\n"
S2_BODY = "- ワークスペースの S2\n"
T1_BODY = "- 共通の T1\n"

# 注入文のセッションプロンプトのセクションの見出し
SESSION_PROMPTS_HEADING = "セッションプロンプト"


def _common_file(world: SessionWorld, name: str) -> Path:
    """常駐サーバーに引き渡す `XDG_CONFIG_HOME` の下の、共通のプロンプトのファイル。フォルダが無ければ作る。"""
    path = world.root / "config" / "mindstella" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@pytest.mark.parametrize("source", ["startup", "resume", "compact"])
def test_normal_when_session_prompts(session_world: SessionWorld, snapshot_tree: SnapshotTree, source: str) -> None:
    """共通とワークスペースのセッションプロンプトを、この順に、記載したまま注入文に入れる（正常系）。"""
    # 準備
    world = session_world
    common = _common_file(world, "session-prompts.md")
    common.write_text(S1_BODY, encoding="utf-8")
    _common_file(world, "turn-prompts.md").write_text(T1_BODY, encoding="utf-8")
    root, _state = _start(world)
    own = root / RECORD_DIR / "session-prompts.md"
    own.write_text(S2_BODY, encoding="utf-8")
    before = (snapshot_tree(common.parent), snapshot_tree(root))
    # 実行
    status, body = _resume(world, source)
    after = (snapshot_tree(common.parent), snapshot_tree(root))
    common.write_text("- 書き換えた S1\n", encoding="utf-8")
    _again_status, again = _resume(world, source)
    # 検証
    assert status == 200
    context = as_str(body["context"])
    positions = [context.index(text) for text in (SESSION_PROMPTS_HEADING, S1_BODY.strip(), S2_BODY.strip())]
    assert positions == sorted(positions)
    assert T1_BODY.strip() not in context
    assert body["session_prompts"] == [
        {"path": str(common), "status": "inlined", "reason": None},
        {"path": str(own), "status": "inlined", "reason": None},
    ]
    assert after == before
    assert "- 書き換えた S1" in as_str(again["context"])


@pytest.mark.parametrize(
    ("common_body", "unreadable_count"),
    [
        pytest.param(None, 0, id="missing"),
        pytest.param(b" \n\n", 0, id="blank"),
        pytest.param(b"\xff\xfe\x00broken", 1, id="not-utf8"),
    ],
)
def test_normal_when_session_prompts_missing_or_unreadable(
    session_world: SessionWorld, common_body: bytes | None, unreadable_count: int
) -> None:
    """無いか空白のみのファイルは無いものとして扱い、読み込めないファイルはログに残して、残りを入れる（正常系）。"""
    # 準備
    world = session_world
    common = _common_file(world, "session-prompts.md")
    _write_bytes_if_given(common, common_body)
    root, _state = _start(world)
    (root / RECORD_DIR / "session-prompts.md").write_text(S2_BODY, encoding="utf-8")
    without_id = str(world.create_workspace("旅行")["id"])
    world.write_session(without_id, session="S-111111111111")
    # 実行
    status, body = _resume(world, "resume")
    without_status, without = _resume(world, "resume", session_id="S-111111111111")
    # 検証
    assert (status, without_status) == (200, 200)
    assert S2_BODY.strip() in as_str(body["context"])
    assert SESSION_PROMPTS_HEADING not in as_str(without["context"])
    entries = [entry for entry in as_dicts(body["session_prompts"]) if entry["status"] == "unreadable"]
    assert len(entries) == unreadable_count
    assert all(entry["path"] == str(common) and entry["reason"] for entry in entries)
    # 標準エラーの読み取りは別のスレッドなので、応答の後に出る起動の行と合わせて少し待つ
    time.sleep(LOG_SETTLE_SEC)
    logged = [line for line in world.servers[0].stderr_text().splitlines() if UNREADABLE_EVENT in line]
    # 2 つのワークスペースの再開の状況が、共通のファイルを 1 回ずつ読み込む
    assert len([line for line in logged if f"path={common} reason=UnicodeDecodeError" in line]) == len(logged)
    assert len(logged) == unreadable_count * 2
    assert common.exists() is (common_body is not None)


def test_normal_when_session_prompts_over_limit(session_world: SessionWorld) -> None:
    """上限に収まらないファイルはパスと Read で参照する指示にし、収まるものは本文を入れる（正常系）。"""
    # 準備
    world = session_world
    common = _common_file(world, "session-prompts.md")
    common.write_text(LONG_BODY, encoding="utf-8")
    root, _before = _start_with_compact_docs(world, {"docs/M1.md": SHORT_BODY})
    own_body = "S2 の本文" + "の" * 94
    (root / RECORD_DIR / "session-prompts.md").write_text(own_body, encoding="utf-8")
    # 実行
    status, body = _resume(world, "compact")
    # 検証
    assert status == 200
    assert [entry["status"] for entry in as_dicts(body["session_prompts"])] == ["referenced", "inlined"]
    assert body["compact_docs"] == [{"path": "docs/M1.md", "status": "inlined", "reason": None}]
    context = as_str(body["context"])
    [reference] = [line for line in context.splitlines() if str(common) in line]
    assert "Read で参照" in reference
    assert "ぬぬぬぬぬぬぬぬぬぬ" not in context
    assert own_body in context
    assert SHORT_BODY in context
    assert len(context) <= 8000


# 移し替えの報告に残った、変更しなかった 2 つのファイル
KEPT_FILES = [
    {"path": "CLAUDE.md", "reason": "決まりのファイルでないため残しました"},
    {"path": ".mindstella/rules.yaml", "reason": "前のバージョンの決まりが残っています"},
]


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        pytest.param({"kept_files": KEPT_FILES}, KEPT_FILES, id="kept"),
        pytest.param({}, [], id="old-report"),
    ],
)
def test_normal_when_migration_kept_files(
    session_world: SessionWorld, extra: dict[str, object], expected: list[dict[str, str]]
) -> None:
    """状態のフォルダに残った移し替えの報告を返却し、注入文にファイルごとのパスと理由を入れる（正常系）。"""
    # 準備
    world = session_world
    _root, state = _start(world)
    report = state / "migration.json"
    not_carried = [{"item": "D-1", "key": "attrs", "value": "社内"}]
    report.write_text(
        json.dumps({"not_carried": not_carried, "provisional": [], **extra}, ensure_ascii=False), encoding="utf-8"
    )
    before = report.read_bytes()
    # 実行
    status, body = _resume(world, "startup")
    _again_status, again = _resume(world, "startup")
    # 検証
    assert status == 200
    migration = as_dict(body["migration"])
    assert (migration["kept_files"], migration["not_carried"]) == (expected, not_carried)
    lines = as_str(body["context"]).splitlines()
    assert any("社内" in line for line in lines)
    assert [
        len([line for line in lines if entry["path"] in line and entry["reason"] in line]) for entry in KEPT_FILES
    ] == [len(expected) // 2] * 2
    assert report.read_bytes() == before
    assert again["migration"] == body["migration"]
