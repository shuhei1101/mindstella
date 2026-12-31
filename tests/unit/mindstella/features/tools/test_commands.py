"""commands.py（ツールごとの処理）の単体テスト。"""

from __future__ import annotations

import json
import logging
import os
from contextlib import AbstractContextManager, contextmanager, nullcontext
from typing import TYPE_CHECKING, cast

import pytest
import yaml
from mindstella.features.checks import body_check
from mindstella.features.history import read_point
from mindstella.features.migration import migrator
from mindstella.features.preview import builder
from mindstella.features.tools import commands
from mindstella.features.tools.tool_inputs import (
    AdoptItem,
    FeedbackItem,
    ReplyItem,
    StatusItem,
    UpdateItem,
)
from mindstella.shared.errors import (
    ArgumentError,
    SchemaMismatchError,
    WorkspaceNotFoundError,
)
from mindstella.shared.versions import parse_release_version
from mindstella.shared.workspace_id import workspace_id_of

import payload_helpers
from claude_md_helpers import Finder
from export_helpers import (
    make_fetch,
    make_responses,
    mdmark_url,
    write_export_preview_dir,
)
from fakes import ignoring_args
from json_values import as_dict, as_dicts, as_list
from mindstella.shared import errors, readme, state, store
from workspace_fixtures import RECORD_DIR, write_yaml

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence
    from pathlib import Path

    from mindstella.features.claude_md.claude_md import ClaudeMdFile
    from mindstella.features.external_docs import ExternalRef
    from mindstella.features.history.history import BodyWarning

    from fixture_types import (
        FailingReplace,
        MakeItem,
        MakeLegacyWorkspace,
        MakePost,
        MakeThread,
        MakeWorkspace,
        SnapshotTree,
        WriteThreads,
    )

# now の代わりに返却する日時
FIXED_NOW = "2026-10-02T08:00:00+00:00"

# スレッドの書き換えで now の代わりに返却する日時
THREAD_NOW = "2026-10-13T03:00:00+00:00"

# 旧更新日時（書き換えたかを更新日時で確認するため、先にファイルをこの時刻へ戻す）
OLD_MTIME_SEC = 1_000_000_000

# make_item が項目に入れる既定の日時
DEFAULT_TIMESTAMP = "2026-10-01T00:00:00+00:00"

# 案の書き換えの単体テストで使用する案
OPTION_A = {"key": "A", "content": "案 A", "pros": "p", "cons": "c"}
OPTION_B = {"key": "B", "content": "案 B"}


def _fixed_now() -> str:
    """今の日時の代わりに、決めた日時を返却する。"""
    return FIXED_NOW


def _thread_now() -> str:
    """スレッドの書き換えで、今の日時の代わりに決めた日時を返却する。"""
    return THREAD_NOW


def _counting_lock(calls: list[int]) -> Callable[[], AbstractContextManager[None]]:
    """取られた回数を calls に記録する、何もしない鍵の文脈を返却する関数を作る。"""

    @contextmanager
    def _lock() -> Generator[None]:
        """鍵を取った回数を 1 つ記録して、そのまま通す。"""
        calls.append(1)
        yield

    return _lock


def _read_threads(root: Path) -> list[dict[str, object]]:
    """ワークスペースの threads.yaml のスレッドの並びを返却する。"""
    data = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "threads.yaml").read_text(encoding="utf-8"))))
    return as_dicts(data["items"])


def _read_items(root: Path, file_name: str) -> list[dict[str, object]]:
    """ワークスペースの YAML を読み込んで、項目の並びを返却する。"""
    data = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / file_name).read_text(encoding="utf-8"))))
    return as_dicts(data["items"])


def _read_history(root: Path) -> dict[str, object]:
    """ワークスペースの項目の履歴（history.yaml）の行を読み込む。"""
    data = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "history.yaml").read_text(encoding="utf-8"))))
    return as_dict(data["items"])


def _read_changes(root: Path) -> dict[str, object]:
    """ワークスペースの書き換えのまとまり（changes.yaml）を読み込む。"""
    return as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "changes.yaml").read_text(encoding="utf-8"))))


class _FakeRegistry:
    """start の呼び出しを記録し、決めた URL を返却する偽の配信の台帳。"""

    def __init__(self) -> None:
        """start に引き渡されたワークスペースを記録する入れ物を作る。"""
        self.started: list[Path] = []

    def start(self, root: Path) -> tuple[str, bool]:
        """引き渡されたワークスペースを記録して、決めた URL と今立てたことを返却する。"""
        self.started.append(root)
        return "http://127.0.0.1:1/w/mindstella-x-1/", True


class _SequenceRegistry:
    """start が、決めた結果を呼ばれた順に 1 つずつ返却する偽の配信の台帳。"""

    def __init__(self, *results: tuple[str, bool]) -> None:
        """start が返却する結果を、返却する順に受け取る。"""
        self._results = iter(results)

    def start(self, root: Path) -> tuple[str, bool]:
        """次の結果を返却する。"""
        return next(self._results)


class _UrlRegistry:
    """url_of が、決めた URL（配っていなければ None）を返却する偽の配信の台帳。"""

    def __init__(self, url: str | None) -> None:
        """url_of が返却する URL を受け取る。"""
        self.url = url

    def url_of(self, root: Path) -> str | None:
        """決めた URL を返却する。"""
        return self.url


def test_run_init(tmp_path: Path, valid_settings: dict[str, object], plugin_dir: Path) -> None:
    """作ったワークスペースとファイルを返却する（正常系）。"""
    # 準備
    root = tmp_path / "ws"
    plugin_version = (plugin_dir / "version.ini").read_text(encoding="utf-8")
    # 実行
    payload = commands.run_init(root, valid_settings)
    # 検証
    assert payload["workspace"] == str(root)
    files = payload_helpers.entries(payload["files"])
    assert len(files) == 13
    assert "README.md" in files
    version = plugin_version.splitlines()[0]
    steps = len(list((plugin_dir / "migrations" / version).glob("steps.yaml")))
    applied = len(migrator.load_steps(parse_release_version(version))) if steps else 0
    assert (root / RECORD_DIR / "mindstella-version.ini").read_text(
        encoding="utf-8"
    ) == f"{version}\n{applied}\n"


def test_run_edit_option(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """案を追加して変更履歴と通し番号を付ける（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=[{"key": "A", "content": "案 A"}]))
    # 実行
    payload = commands.run_edit_option(root, "D-1", "add", "B", {"content": "案 B"}, now=_fixed_now)
    # 検証
    assert payload == {
        "id": "D-1",
        "file": ".mindstella/decisions.yaml",
        "options": [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}],
        "changed": True,
    }
    row = as_dict(_read_history(root)["D-1"])
    changes = _read_changes(root)
    assert as_dicts(row["history"])[0]["before"] == {"options": [{"key": "A", "content": "案 A"}]}
    assert row["seq"] == changes["last_seq"]
    assert as_dicts(row["history"])[0]["seq"] == changes["last_seq"]


def test_run_changes_since_read(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """変更を返却して読み込んだ時点を進める（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("T-1", added_seq=3, seq=3),
        raw_files={"changes.yaml": "last_seq: 4\nsets: []\npending:\n  added: []\n  changed: []\n"},
    )
    read_point.save_read_seq(root, 2)
    changes_before = _read_changes(root)
    # 実行
    payload = commands.run_changes_since_read(root)
    # 検証
    assert payload["added"] == [
        {"id": "T-1", "kind": "tasks", "title": "T-1の題", "updated_by": None}
    ]
    assert payload["until_seq"] == 4
    assert read_point.load_read_seq(root) == 4
    assert _read_changes(root) == changes_before


def test_run_changes_since_read_when_schema_mismatch(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """ワークスペースにスキーマ違反があっても読み込んだ時点を進める（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", status="完了"),
        raw_files={"changes.yaml": "last_seq: 3\nsets: []\npending:\n  added: []\n  changed: []\n"},
    )
    read_point.save_read_seq(root, 2)
    before = snapshot_tree(root)
    # 実行
    commands.run_changes_since_read(root)
    # 検証
    assert read_point.load_read_seq(root) == 3
    after = snapshot_tree(root)
    assert after[".mindstella/decisions.yaml"] == before[".mindstella/decisions.yaml"]


def test_run_adopt(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """切り替えて書き込む（正常系）。"""
    # 準備
    root = make_workspace(
        make_item(
            "D-1",
            status="決定済み",
            options=[
                {"key": "A", "content": "案 A", "adopted": True},
                {"key": "B", "content": "案 B", "adopted": False},
            ],
        )
    )
    # 実行
    payload = commands.run_adopt(root, [AdoptItem(id="D-1", key="B")], now=_fixed_now)
    # 検証
    assert payload_helpers.rows(payload["items"])[0] == {
        "id": "D-1",
        "error": None,
        "adopted": "B",
        "previous": "A",
        "status": "決定済み",
        "previous_status": "決定済み",
        "user_choice": None,
    }
    options = as_dicts(_read_items(root, "decisions.yaml")[0]["options"])
    assert options[0]["adopted"] is False
    assert options[1]["adopted"] is True
    assert as_dict(_read_history(root)["D-1"])["updated_by"] == "ai"


def test_run_adopt_when_not_decision(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """検討事項でない ID の件はエラーにする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("T-1"))
    path = root / RECORD_DIR / "decisions.yaml"
    os.utime(path, (OLD_MTIME_SEC, OLD_MTIME_SEC))
    mtime_before = path.stat().st_mtime_ns
    # 実行
    payload = commands.run_adopt(root, [AdoptItem(id="T-1", key="A")], now=_fixed_now)
    # 検証
    row = payload_helpers.rows(payload["items"])[0]
    assert (sorted(row), row["id"]) == (["error", "id"], "T-1")
    assert "T-1" in str(row["error"])
    assert path.stat().st_mtime_ns == mtime_before


def test_run_adopt_when_undecided(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """未決定の検討事項を採用で決定済みにし、前の状態を変更履歴に追加する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item(
            "D-1",
            options=[{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}],
        )
    )
    # 実行
    payload = commands.run_adopt(root, [AdoptItem(id="D-1", key="B")], now=_fixed_now)
    # 検証
    assert payload_helpers.rows(payload["items"])[0] == {
        "id": "D-1",
        "error": None,
        "adopted": "B",
        "previous": None,
        "status": "決定済み",
        "previous_status": "未決定",
        "user_choice": None,
    }
    saved = _read_items(root, "decisions.yaml")[0]
    assert saved["status"] == "決定済み"
    before = as_dict(as_dicts(as_dict(_read_history(root)["D-1"])["history"])[0]["before"])
    assert before["status"] == "未決定"
    assert before["options"] == [
        {"key": "A", "content": "案 A"},
        {"key": "B", "content": "案 B"},
    ]


def test_run_commit(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """まだまとめていない変更をまとめる（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={"changes.yaml": "last_seq: 1\nsets: []\npending: {added: [D-1], changed: []}\n"},
    )
    # 実行
    payload = commands.run_commit(root, "  足す ", now=_fixed_now)
    # 検証
    assert payload == {
        "id": "V-1",
        "at": FIXED_NOW,
        "summary": "足す",
        "added": ["D-1"],
        "changed": [],
        "removed": [],
        "published": [],
        "completed_docs": [],
    }
    assert _read_changes(root)["pending"] == {"added": [], "changed": []}


def test_run_commit_when_summary_blank(make_workspace: MakeWorkspace) -> None:
    """空白だけの説明は引数の誤り（異常系）。"""
    # 準備
    root = make_workspace()
    # 実行・検証
    with pytest.raises(ArgumentError, match="summary") as exc_info:
        commands.run_commit(root, "   ", now=_fixed_now)
    assert exc_info.value.argument == "summary"


def test_run_pending_when_empty(make_workspace: MakeWorkspace) -> None:
    """まとまりのファイルが無ければ空を返却する（正常系）。"""
    # 準備
    root = make_workspace()
    # 実行
    payload = commands.run_pending(root)
    # 検証
    assert payload == {"added": [], "changed": [], "removed": []}
    assert not (root / RECORD_DIR / "changes.yaml").exists()


def test_run_check(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """問題が無ければ ok（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行
    payload = commands.run_check(root)
    # 検証
    assert payload == {"ok": True, "problems": [], "warnings": []}


def test_run_check_when_problems(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """問題があれば ok が偽（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", related=[{"to": "D-9", "type": "depends_on"}]))
    # 実行
    payload = commands.run_check(root)
    # 検証
    assert payload["ok"] is False
    assert len(payload_helpers.entries(payload["problems"])) == 1


def test_run_check_when_legacy_format(make_legacy_workspace: MakeLegacyWorkspace) -> None:
    """前のバージョンの形式の問題に開き直しを案内する（正常系）。"""
    # 準備
    root = make_legacy_workspace(legacy_docs={"A-1": True})
    # 実行
    payload = commands.run_check(root)
    # 検証
    assert payload["ok"] is False
    details = [
        str(problem["detail"])
        for problem in payload_helpers.rows(payload["problems"])
        if problem["id"] == "A-1"
    ]
    assert details != []
    assert all(
        detail.endswith("（起動スクリプトでワークスペースを開き直すと今の形式に移せます）") for detail in details
    )


def test_run_check_when_decision_state(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """案と状態の合わない検討事項に開き直しを案内する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=[]))
    # 実行
    payload = commands.run_check(root)
    # 検証
    assert payload["ok"] is False
    problem = next(
        row for row in payload_helpers.rows(payload["problems"]) if row["kind"] == "decision_state"
    )
    assert problem["file"] == ".mindstella/decisions.yaml"
    assert problem["key"] == "items[0].options"
    assert "開き直す" in str(problem["detail"])


def _patch_export_offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """配る書き出しを、通信せず小さな書き出し用のビルドと取る中身を差し込んだものに差し替える。"""
    # 差し替える前の本物を記録する
    real_export = builder.export_preview
    scripts = [("marked", b"/* marked */")]
    preview_dir = tmp_path / "preview"
    # mdmark のライセンスはプレビューのフォルダのファイルから読み込み、同梱した依存のライセンスは取る
    write_export_preview_dir(preview_dir, scripts)
    responses = make_responses(scripts, mdmark=(b"/* mdmark */", b".mdmark{}"))
    responses[mdmark_url("THIRD_PARTY_LICENSES.txt")] = "束ねた本文".encode()
    fetch, _calls = make_fetch(responses)

    def _export_offline(
        workspace: store.Workspace,
        *,
        out: Path,
        built_at: str,
        resolve: Callable[[str | None], str] = builder.resolve_ref,
        **_replaced: object,
    ) -> Path:
        """プレビューのフォルダと取る関数だけを差し替えて、本物の書き出しを呼ぶ。"""
        return real_export(
            workspace, out=out, built_at=built_at, resolve=resolve, preview_dir=preview_dir, fetch=fetch
        )

    # 書き出しのモジュールの関数と、ツールの処理が名前で取り込んだ関数の両方を差し替える
    monkeypatch.setattr(builder, "export_preview", _export_offline)
    monkeypatch.setattr(commands, "export_preview", _export_offline, raising=False)


def test_run_export(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """配る書き出しを書き込んでそのパスを返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    out = tmp_path / "配る.html"
    _patch_export_offline(monkeypatch, tmp_path)
    # 実行
    payload = commands.run_export(root, out, now=_fixed_now)
    # 検証
    assert payload == {"path": str(out)}
    assert out.exists()


def test_run_export_when_out_invalid(tmp_path: Path) -> None:
    """.html で終わらない out はワークスペースを読み込む前に弾く（異常系）。"""
    # 準備
    root = tmp_path / "空のフォルダ"
    root.mkdir()
    # 実行・検証
    with pytest.raises(ArgumentError, match="out"):
        commands.run_export(root, root / "配る.txt", now=_fixed_now)


def test_run_preview_url(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """台帳の結果を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    previews = _FakeRegistry()
    # 実行
    payload = commands.run_preview_url(root, previews=previews)
    # 検証
    assert payload == {
        "url": "http://127.0.0.1:1/w/mindstella-x-1/",
        "workspace": str(root),
        "started": True,
    }
    assert previews.started == [root]


@pytest.mark.parametrize(
    ("files", "expects_hint"),
    [
        pytest.param({}, False, id="empty_folder"),
        pytest.param({"mindmap.yaml": "field: システム開発\n"}, True, id="legacy_settings_only"),
    ],
)
def test_run_preview_url_when_not_workspace(
    tmp_path: Path, files: dict[str, str], *, expects_hint: bool
) -> None:
    """ワークスペースでなければ配信を起動しない（異常系）。"""
    # 準備
    for file_name, text in files.items():
        (tmp_path / file_name).write_text(text, encoding="utf-8")
    previews = _FakeRegistry()
    # 実行・検証
    with pytest.raises(WorkspaceNotFoundError) as exc_info:
        commands.run_preview_url(tmp_path, previews=previews)
    assert (store.UPGRADE_HINT.replace("{root}", str(tmp_path)) in exc_info.value.lines) is expects_hint
    assert previews.started == []


def test_run_preview_url_when_started(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """起動したときだけ README に URL を書き込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = "http://127.0.0.1:1/w/mindstella-x-1/"
    previews = _SequenceRegistry((url, True), (url, False))
    # 実行（1 回目は起動する。README を削除してから、立っている配信を引くだけの 2 回目を呼ぶ）
    commands.run_preview_url(root, previews=previews)
    written_after_first = (root / "README.md").read_text(encoding="utf-8")
    (root / "README.md").unlink()
    commands.run_preview_url(root, previews=previews)
    # 検証
    assert url in written_after_first
    assert not (root / "README.md").exists()


def test_run_preview_url_when_readme_write_fails(
    make_workspace: MakeWorkspace, make_item: MakeItem, caplog: pytest.LogCaptureFixture
) -> None:
    """README を書き込めなくても URL を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    (root / "README.md").mkdir()
    previews = _SequenceRegistry(("http://127.0.0.1:1/w/mindstella-x-1/", True))
    # 実行
    with caplog.at_level(logging.WARNING):
        payload = commands.run_preview_url(root, previews=previews)
    # 検証
    assert payload["started"] is True
    assert [record.levelno for record in caplog.records] == [logging.WARNING]


def _make_workspace_with_set(make_workspace: MakeWorkspace, make_item: MakeItem) -> Path:
    """検討事項 D-1 を追加して commit し、まとまり V-1 を持つワークスペースを作る。"""
    root = make_workspace(
        make_item("D-1"),
        raw_files={"changes.yaml": "last_seq: 1\nsets: []\npending: {added: [D-1], changed: []}\n"},
    )
    commands.run_commit(root, "足す", now=_fixed_now)
    return root


def test_run_preview_url_when_diff_given(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """まとまりを指す URL を返却し、README には search を書き込まない（正常系）。"""
    # 準備
    root = _make_workspace_with_set(make_workspace, make_item)
    url = "http://127.0.0.1:1/w/mindstella-x-1/"
    previews = _SequenceRegistry((url, True), (url, False))
    # 実行（1 回目は起動して README を書き込む。2 回目は立っている配信を引く）
    first = commands.run_preview_url(root, previews=previews, diff="V-1")
    written_after_first = (root / "README.md").read_text(encoding="utf-8")
    second = commands.run_preview_url(root, previews=previews, diff="V-1")
    # 検証
    assert first["url"] == f"{url}?diff=V-1"
    assert second["url"] == f"{url}?diff=V-1"
    assert url in written_after_first
    assert "?diff=" not in written_after_first


def test_run_preview_url_when_diff_not_found(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """記録に無いまとまりでは配信を起動しない（異常系）。"""
    # 準備
    root = _make_workspace_with_set(make_workspace, make_item)
    previews = _FakeRegistry()
    # 実行・検証
    with pytest.raises(ArgumentError, match=r"^引数の誤り: diff: .*V-99") as exc_info:
        commands.run_preview_url(root, previews=previews, diff="V-99")
    assert exc_info.value.argument == "diff"
    assert previews.started == []


def test_run_preview_url_when_changes_invalid(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """changes.yaml が読み込めなければ配信を起動しない（異常系）。"""
    # 準備
    root = _make_workspace_with_set(make_workspace, make_item)
    (root / RECORD_DIR / "changes.yaml").write_text("sets: [\n", encoding="utf-8")
    previews = _FakeRegistry()
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        commands.run_preview_url(root, previews=previews, diff="V-1")
    assert exc_info.value.lines[0].startswith("changes.yaml: ")
    assert previews.started == []


def test_run_readme(make_workspace: MakeWorkspace) -> None:
    """配っていなければ URL なしで書き込む（正常系）。"""
    # 準備
    root = make_workspace()
    previews = _UrlRegistry(None)
    # 実行
    payload = commands.run_readme(root, previews=previews)
    # 検証
    assert payload == {"path": str(root / "README.md"), "written": True, "preview_url": None}
    text = (root / "README.md").read_text(encoding="utf-8")
    assert readme.PREVIEW_HINT in text


def test_run_readme_when_serving(make_workspace: MakeWorkspace) -> None:
    """配っていればその URL を書き込む（正常系）。"""
    # 準備
    root = make_workspace()
    url = "http://127.0.0.1:1/w/mindstella-x-1/"
    previews = _UrlRegistry(url)
    # 実行
    payload = commands.run_readme(root, previews=previews)
    # 検証
    assert payload["preview_url"] == url
    assert url in (root / "README.md").read_text(encoding="utf-8")


def test_run_readme_when_user_file(make_workspace: MakeWorkspace) -> None:
    """利用者の README は書き込まず written を偽にする（正常系）。"""
    # 準備
    root = make_workspace()
    (root / "README.md").write_text("# 家計簿アプリの話し合い\n", encoding="utf-8")
    before = (root / "README.md").read_bytes()
    previews = _UrlRegistry(None)
    # 実行
    payload = commands.run_readme(root, previews=previews)
    # 検証
    assert payload["written"] is False
    assert (root / "README.md").read_bytes() == before


def test_run_readme_when_not_workspace(tmp_path: Path) -> None:
    """ワークスペースでなければ書き込まない（異常系）。"""
    # 準備
    previews = _UrlRegistry(None)
    # 実行・検証
    with pytest.raises(WorkspaceNotFoundError):
        commands.run_readme(tmp_path, previews=previews)
    assert not (tmp_path / "README.md").exists()


def test_run_threads(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """取り込み待ちのスレッドをキーだけで返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", title="最初の問い"))
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1"), target="D-1"),
        make_thread("TH-2", make_post("TH-2-1", taken="2026-10-12T00:00:00+00:00")),
    )
    # 実行
    payload = commands.run_threads(root, None, None, ai_unread=False, awaiting=True)
    # 検証
    rows = payload_helpers.rows(payload["items"])
    assert [(row["id"], row["target"], row["target_title"], row["awaiting"]) for row in rows] == [
        ("TH-1", "D-1", "最初の問い", 1)
    ]
    assert "body" not in rows[0]


def test_run_threads_when_invalid_status(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """決定した値でない status は引数の誤り（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行・検証
    with pytest.raises(ArgumentError) as exc_info:
        commands.run_threads(root, "done", None, ai_unread=False, awaiting=False)
    assert exc_info.value.argument == "status"


def test_run_thread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """未読を返却して既読にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", read=True), make_post("TH-1-2", read=False)),
    )
    calls: list[int] = []
    # 実行
    payload = commands.run_thread(root, ["TH-1"], unread_only=True, lock=_counting_lock(calls))
    # 検証
    assert [(post["id"], post["read"]) for post in payload_helpers.rows(payload_helpers.rows(payload["items"])[0]["posts"])] == [
        ("TH-1-2", False)
    ]
    assert len(calls) == 1
    second = as_dict(as_list(_read_threads(root)[0]["posts"])[1])
    assert (second["read"], second["taken"]) == (True, None)


@pytest.mark.parametrize(
    ("unread_only", "expected_post_ids"),
    [
        pytest.param(True, [], id="unread_only"),
        pytest.param(False, ["TH-1-1"], id="all"),
    ],
)
def test_run_thread_when_nothing_unread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    *,
    unread_only: bool,
    expected_post_ids: list[str],
) -> None:
    """未読が無ければ鍵を取らず書き込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", read=True)))
    path = root / RECORD_DIR / "threads.yaml"
    os.utime(path, (OLD_MTIME_SEC, OLD_MTIME_SEC))
    mtime_before = path.stat().st_mtime_ns
    calls: list[int] = []
    # 実行
    payload = commands.run_thread(root, ["TH-1"], unread_only=unread_only, lock=_counting_lock(calls))
    # 検証
    assert [post["id"] for post in payload_helpers.rows(payload_helpers.rows(payload["items"])[0]["posts"])] == expected_post_ids
    assert calls == []
    assert path.stat().st_mtime_ns == mtime_before


def test_run_set_thread_status(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """書き手を AI にして記録し、件ごとの結果を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    taken = "2026-10-12T01:00:00+00:00"
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=taken),
            make_post("TH-1-2", author="ai", seen=True),
        ),
        make_thread(
            "TH-2",
            make_post("TH-2-1", read=True, taken=taken),
            make_post("TH-2-2", author="ai", seen=True),
        ),
        make_thread("TH-3", make_post("TH-3-1", author="ai", seen=False)),
    )
    # 実行
    payload = commands.run_set_thread_status(
        root,
        [
            StatusItem(id="TH-1", status="closed", reason="了解を受けた"),
            StatusItem(id="TH-2", status="keep", reason="一覧"),
            StatusItem(id="TH-3", status="closed"),
        ],
        now=_thread_now,
    )
    # 検証
    closed, kept, rejected = payload_helpers.rows(payload["items"])
    common: dict[str, object] = {
        "error": None,
        "changed": True,
        "taken": [],
        "feedback_pending": False,
        "published": False,
    }
    assert closed == {"id": "TH-1", "status": "closed", "kept": False, **common}
    assert kept == {"id": "TH-2", "status": "open", "kept": True, **common}
    assert (sorted(rejected), rejected["id"]) == (["error", "id"], "TH-3")
    assert "TH-3-1" in str(rejected["error"]).splitlines()[1]
    assert as_dicts(_read_threads(root)[0]["events"])[-1]["author"] == "ai"


def _concurrent_once(
    real: Callable[..., object], root: Path, item: dict[str, object]
) -> Callable[..., object]:
    """1 回目だけ decisions.yaml を item で書き換えて ConcurrentWriteError を送出し、2 回目からは本物を呼ぶ関数を返却する。"""
    calls: list[int] = []

    def _save(*args: object, **kwargs: object) -> object:
        """呼ばれた回数で、書き換えて例外を送出するか本物へ引き渡すかを分ける。"""
        calls.append(1)
        # 1 回目: project-index が間に書き込んだ状態にする
        if len(calls) == 1:
            write_yaml(root / RECORD_DIR / "decisions.yaml", {"items": [item]})
            msg = "decisions.yaml"
            raise errors.ConcurrentWriteError(msg)
        return real(*args, **kwargs)

    return _save


def _always_concurrent(*args: object, **kwargs: object) -> None:
    """いつも ConcurrentWriteError を送出する。"""
    msg = "decisions.yaml"
    raise errors.ConcurrentWriteError(msg)


def test_run_adopt_when_concurrent_write(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """再読み込みして当て直す（正常系）。"""
    # 準備
    options = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]
    root = make_workspace(make_item("D-1", options=options))
    monkeypatch.setattr(
        commands,
        "save_change",
        _concurrent_once(
            commands.save_change, root, make_item("D-1", options=options, answer="ほかで書いた答え")
        ),
    )
    # 実行
    commands.run_adopt(root, [AdoptItem(id="D-1", key="B")], now=_fixed_now)
    # 検証
    saved = _read_items(root, "decisions.yaml")[0]
    assert saved["answer"] == "ほかで書いた答え"
    assert as_dicts(saved["options"])[1]["adopted"] is True


def test_run_adopt_when_concurrent_write_twice(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2 回目も書き換えられていれば例外を送出する（異常系）。"""
    # 準備
    options = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]
    root = make_workspace(make_item("D-1", options=options))
    monkeypatch.setattr(commands, "save_change", _always_concurrent)
    # 実行・検証
    with pytest.raises(errors.ConcurrentWriteError, match=r"decisions\.yaml"):
        commands.run_adopt(root, [AdoptItem(id="D-1", key="B")], now=_fixed_now)


def test_run_edit_option_when_concurrent_write(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """再読み込みして当て直す（正常系）。"""
    # 準備
    options = [{"key": "A", "content": "案 A"}]
    root = make_workspace(make_item("D-1", options=options))
    monkeypatch.setattr(
        commands,
        "save_batch",
        _concurrent_once(
            commands.save_batch, root, make_item("D-1", options=options, answer="ほかで書いた答え")
        ),
    )
    # 実行
    commands.run_edit_option(root, "D-1", "add", "B", {"content": "案 B"}, now=_fixed_now)
    # 検証
    saved = _read_items(root, "decisions.yaml")[0]
    assert saved["answer"] == "ほかで書いた答え"
    assert saved["options"] == [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]


def test_run_edit_option_when_concurrent_write_twice(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2 回目も書き換えられていれば例外を送出する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=[{"key": "A", "content": "案 A"}]))
    monkeypatch.setattr(commands, "save_batch", _always_concurrent)
    # 実行・検証
    with pytest.raises(errors.ConcurrentWriteError, match=r"decisions\.yaml"):
        commands.run_edit_option(root, "D-1", "add", "B", {"content": "案 B"}, now=_fixed_now)


def test_run_commit_when_external_pending(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """外部の変更を先にまとめ、自分のまとまりは作らない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={
            "changes.yaml": "last_seq: 2\nsets: []\npending: {added: [], changed: [D-1], by: external}\n"
        },
    )
    # 実行
    payload = commands.run_commit(root, "a", now=_fixed_now)
    # 検証
    assert payload["id"] is None
    changes = _read_changes(root)
    assert as_dicts(changes["sets"])[0]["by"] == "external"
    assert as_dicts(changes["sets"])[0]["summary"] == "ほかのセッションの書き込み"
    assert as_dicts(changes["sets"])[0]["changed"] == ["D-1"]
    assert changes["pending"] == {"added": [], "changed": []}


def test_run_next_id(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """種類の連番の最大の次から振る（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("D-2"))
    # 実行
    payload = commands.run_next_id(root, "decisions", count=2)
    # 検証
    assert payload == {"ids": ["D-3", "D-4"]}


def test_run_next_id_when_kind_unknown(make_workspace: MakeWorkspace) -> None:
    """決めた種類でなければ振らない（異常系）。"""
    # 準備
    root = make_workspace()
    # 実行・検証
    with pytest.raises(ArgumentError, match="kind") as exc_info:
        commands.run_next_id(root, "thread")
    assert exc_info.value.argument == "kind"


@pytest.mark.parametrize(
    "with_records", [pytest.param(True, id="settled"), pytest.param(False, id="no_files")]
)
def test_check_hand_back(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    *,
    with_records: bool,
) -> None:
    """タスクもスレッドも残っていなければ送出しない（正常系）。"""
    # 準備
    items = [
        make_item("T-1", status="保留", reason="利用者が素材を置いたら"),
        make_item("T-2", status="完了"),
        make_item("T-3", status="中止", reason="やめた"),
    ]
    root = make_workspace(*(items if with_records else []))
    if with_records:
        write_threads(root, make_thread("TH-1", make_post("TH-1-1", author="ai", seen=False)))
    # 実行・検証（例外を送出しない）
    commands.check_hand_back(root)


TASK_HEADING = "未着手・進行中のタスクが残っています（保留・完了・中止にしてから呼び直してください）"
THREAD_HEADING = (
    "利用者が既読で返信のないスレッドが残っています"
    "（set_thread_status でクローズにするか、keep と理由で残してから呼び直してください）"
)
TASK_LINES = ["T-2: 未着手: T-2の題", "T-10: 進行中: T-10の題"]
THREAD_LINES = ["TH-1: 案の相談", "TH-2: 1 行目 2 行目"]


@pytest.mark.parametrize(
    ("task_ids", "thread_ids", "expected_message", "expected_lines"),
    [
        pytest.param(["T-10", "T-2"], [], TASK_HEADING, TASK_LINES, id="tasks"),
        pytest.param([], ["TH-1", "TH-2"], THREAD_HEADING, THREAD_LINES, id="threads"),
        pytest.param(
            ["T-10", "T-2"],
            ["TH-1", "TH-2"],
            TASK_HEADING,
            [*TASK_LINES, f"エラー: {THREAD_HEADING}", *THREAD_LINES],
            id="both",
        ),
    ],
)
def test_check_hand_back_when_remaining(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    task_ids: list[str],
    thread_ids: list[str],
    expected_message: str,
    expected_lines: list[str],
) -> None:
    """残っているタスクとスレッドを並べて拒む（異常系）。"""
    # 準備
    tasks = {"T-10": make_item("T-10", status="進行中"), "T-2": make_item("T-2")}
    seen_threads = {
        "TH-1": make_thread("TH-1", make_post("TH-1-1", author="ai", seen=True), summary="案の相談"),
        "TH-2": make_thread("TH-2", make_post("TH-2-1", author="ai", seen=True, body="1 行目\n2 行目")),
    }
    root = make_workspace(*(tasks[task_id] for task_id in task_ids))
    write_threads(root, *(seen_threads[thread_id] for thread_id in thread_ids))
    # 実行・検証
    with pytest.raises(errors.HandBackRejectedError) as exc_info:
        commands.check_hand_back(root)
    assert exc_info.value.args[0] == expected_message
    assert exc_info.value.lines == expected_lines


@pytest.mark.parametrize(
    ("file_name", "text"),
    [
        pytest.param("tasks.yaml", "items: [\n", id="tasks_not_yaml"),
        pytest.param(
            "tasks.yaml",
            "items:\n  - id: T-1\n    title: T-1の題\n    kind: 作業\n    status: 済み\n",
            id="tasks_schema_mismatch",
        ),
        pytest.param("threads.yaml", "items: [\n", id="threads_not_yaml"),
    ],
)
def test_check_hand_back_when_invalid(make_workspace: MakeWorkspace, file_name: str, text: str) -> None:
    """読み込めない・スキーマに合わないファイルはスキーマの誤り（異常系）。"""
    # 準備
    root = make_workspace(raw_files={file_name: text})
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        commands.check_hand_back(root)
    assert exc_info.value.lines
    assert exc_info.value.lines[0].startswith(f"{file_name}: ")


@pytest.mark.parametrize(
    ("task_status", "reason", "seen"),
    [
        pytest.param("未着手", None, False, id="open_task"),
        pytest.param("保留", "利用者が素材を置いたら", True, id="undecided_thread"),
    ],
)
def test_run_commit_when_hand_back_open_tasks(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    task_status: str,
    reason: str | None,
    *,
    seen: bool,
) -> None:
    """手番を返却する commit は、タスクかスレッドが残っていれば外部の変更もまとめずに拒む（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("T-1", status=task_status, **({} if reason is None else {"reason": reason})),
        raw_files={
            "changes.yaml": "last_seq: 2\nsets: []\npending: {added: [], changed: [T-1], by: external}\n"
        },
    )
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", author="ai", seen=seen)))
    names = ("changes.yaml", "threads.yaml")
    before = [(root / RECORD_DIR / name).read_bytes() for name in names]
    # 実行・検証
    with pytest.raises(errors.HandBackRejectedError):
        commands.run_commit(root, "a", now=_fixed_now, hand_back=True)
    assert [(root / RECORD_DIR / name).read_bytes() for name in names] == before


def _body_warning(item_id: str) -> BodyWarning:
    """項目の本文の 1 行目の警告を作る。"""
    return {"id": item_id, "file": f"docs/{item_id}.mark.md", "line": 1, "message": "誤り"}


def _inspected(item_id: str, *, warned: bool = False, finished: bool = True) -> body_check.InspectedBody:
    """中身が「本文」の、点検した本文を作る。"""
    path = f"docs/{item_id}.mark.md"
    return body_check.InspectedBody(
        id=item_id,
        path=path,
        files={path: "本文\n"},
        markers=frozenset(),
        warnings=(_body_warning(item_id),) if warned else (),
        finished=finished,
    )


def _inspection(*bodies: body_check.InspectedBody) -> body_check.BodyInspection:
    """点検した本文から、鍵を取る前の点検の結果を作る（終えられなかった本文があれば理由を入れる）。"""
    return body_check.BodyInspection(
        waiting=tuple(body.id for body in bodies),
        bodies=bodies,
        unavailable=None,
        failed=None if all(body.finished for body in bodies) else "時間切れ",
        version="0.17.2",
    )


def _changes_yaml(changed: str, waiting: str, *, by: str = "ai") -> str:
    """まだまとめていない変更と点検待ちを持つ changes.yaml の中身を作る（changed は ID の並び、waiting は要素の並び）。"""
    return (
        f"last_seq: 2\nsets: []\npending: {{added: [], changed: [{changed}], by: {by}}}\n"
        f"body_check: {{waiting: [{waiting}]}}\n"
    )


@pytest.mark.parametrize("hand_back", [pytest.param(False, id="commit"), pytest.param(True, id="hand-back")])
def test_run_commit_when_body_warnings(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    *,
    hand_back: bool,
) -> None:
    """記載の警告があれば、外部の変更もまとめずに拒む（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"),
        bodies={"A-1.mark.md": "本文\n"},
        raw_files={"changes.yaml": _changes_yaml("A-1", "{id: A-1}", by="external")},
    )
    write_threads(root, make_thread("TH-1", make_post("TH-1-1"), make_post("TH-1-2", author="ai", seen=False, published=False)))
    names = ("changes.yaml", "threads.yaml")
    before = [(root / RECORD_DIR / name).read_bytes() for name in names]
    # 実行・検証
    with pytest.raises(errors.BodyWarningsError) as exc_info:
        commands.run_commit(
            root, "a", now=_fixed_now, hand_back=hand_back, inspection=_inspection(_inspected("A-1", warned=True))
        )
    assert exc_info.value.lines == ["A-1: docs/A-1.mark.md:1: 誤り"]
    assert [(root / RECORD_DIR / name).read_bytes() for name in names] == before


@pytest.mark.parametrize(
    ("force", "expected"),
    [
        pytest.param(
            False,
            ["T-1: 未着手: T-1の題", f"エラー: {errors.BODY_WARNINGS_MESSAGE}", "A-1: docs/A-1.mark.md:1: 誤り"],
            id="both",
        ),
        pytest.param(True, ["T-1: 未着手: T-1の題"], id="forced"),
    ],
)
def test_run_commit_when_hand_back_and_body_warnings(
    make_workspace: MakeWorkspace, make_item: MakeItem, expected: list[str], *, force: bool
) -> None:
    """タスクと警告を 1 回で並べ、強制ではタスクのみで拒む（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("T-1"),
        make_item("A-1"),
        bodies={"A-1.mark.md": "本文\n"},
        raw_files={"changes.yaml": _changes_yaml("A-1", "{id: A-1}")},
    )
    # 実行・検証
    with pytest.raises(errors.HandBackRejectedError) as exc_info:
        commands.run_commit(
            root,
            "a",
            now=_fixed_now,
            hand_back=True,
            inspection=_inspection(_inspected("A-1", warned=True)),
            force=force,
        )
    assert exc_info.value.lines == expected


@pytest.mark.parametrize("changed", [pytest.param("A-1", id="pending"), pytest.param("", id="empty")])
def test_run_commit_when_forced(make_workspace: MakeWorkspace, make_item: MakeItem, changed: str) -> None:
    """強制でまとめ、残した警告を記録する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"),
        bodies={"A-1.mark.md": "本文\n"},
        raw_files={"changes.yaml": _changes_yaml(changed, "{id: A-1}")},
    )
    # 実行
    result = commands.run_commit(
        root, "a", now=_fixed_now, inspection=_inspection(_inspected("A-1", warned=True)), force=True
    )
    # 検証
    warnings = [{"id": "A-1", "file": "docs/A-1.mark.md", "line": 1, "message": "誤り"}]
    changes = _read_changes(root)
    assert as_dicts(changes["sets"])[0]["body_check"] == {"forced": True, "warnings": warnings}
    assert result["id"] == "V-1"
    assert result["body_check"] == {"status": "checked", "reason": None, "warnings": warnings}
    assert "body_check" not in changes


@pytest.mark.parametrize(
    ("changed", "set_count"), [pytest.param("A-1", 1, id="pending"), pytest.param("", 0, id="empty")]
)
def test_run_commit_when_inspected(
    make_workspace: MakeWorkspace, make_item: MakeItem, changed: str, set_count: int
) -> None:
    """点検を終えた本文のみを点検待ちから削除する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"),
        make_item("A-2"),
        bodies={"A-1.mark.md": "本文\n", "A-2.mark.md": "本文\n"},
        raw_files={"changes.yaml": _changes_yaml(changed, "{id: A-1}, {id: A-2}")},
    )
    # 実行
    result = commands.run_commit(
        root, "a", now=_fixed_now, inspection=_inspection(_inspected("A-1"), _inspected("A-2", finished=False))
    )
    # 検証
    changes = _read_changes(root)
    assert changes["body_check"] == {"waiting": [{"id": "A-2"}]}
    assert len(as_list(changes["sets"])) == set_count
    assert result["body_check"] == {"status": "failed", "reason": "時間切れ", "warnings": []}


def test_run_commit_without_inspection(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """点検の結果を指定しなければ、点検待ちを残してまとめる（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"),
        bodies={"A-1.mark.md": "本文\n"},
        raw_files={"changes.yaml": _changes_yaml("A-1", "{id: A-1}")},
    )
    # 実行
    result = commands.run_commit(root, "a", now=_fixed_now)
    # 検証
    changes = _read_changes(root)
    assert as_dicts(changes["sets"])[0]["changed"] == ["A-1"]
    assert changes["body_check"] == {"waiting": [{"id": "A-1"}]}
    assert "body_check" not in result


def test_check_hand_back_when_only_warnings(make_workspace: MakeWorkspace) -> None:
    """警告のみでは送出しない（正常系）。"""
    # 準備
    root = make_workspace()
    # 実行・検証（例外を送出しない）
    commands.check_hand_back(root, warning_lines=["A-1: docs/A-1.mark.md:1: 誤り"])


def test_prepare_commit(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """変更の検知の後の点検待ちを点検する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    inspected: list[tuple[Path, list[str], Path]] = []

    def _detect(target: Path) -> None:
        """A-1 を点検待ちに追加する。"""
        (target / RECORD_DIR / "changes.yaml").write_text(_changes_yaml("A-1", "{id: A-1}"), encoding="utf-8")

    def _inspect(target: Path, waiting: list[str], *, state_root: Path) -> body_check.BodyInspection:
        """引数を記録し、点検の結果を返却する。"""
        inspected.append((target, waiting, state_root))
        return _inspection(_inspected("A-1"))

    monkeypatch.setattr(commands, "detect_now", _detect)
    monkeypatch.setattr(commands, "inspect_bodies", _inspect)
    # 実行
    result = commands.prepare_commit(root, "a", state_root=tmp_path / "state")
    # 検証
    assert inspected == [(root, ["A-1"], tmp_path / "state")]
    assert result == _inspection(_inspected("A-1"))


@pytest.mark.parametrize(
    ("summary", "exists", "error"),
    [
        pytest.param("  ", True, ArgumentError, id="blank-summary"),
        pytest.param("a", False, WorkspaceNotFoundError, id="no-workspace"),
    ],
)
def test_prepare_commit_when_invalid(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    summary: str,
    error: type[errors.MindmapError],
    *,
    exists: bool,
) -> None:
    """引数かワークスペースの誤りでは点検しない（異常系）。"""
    # 準備
    root = make_workspace() if exists else tmp_path / "none"
    calls: list[str] = []
    monkeypatch.setattr(commands, "detect_now", ignoring_args(lambda: calls.append("detect")))
    monkeypatch.setattr(commands, "inspect_bodies", ignoring_args(lambda: calls.append("inspect")))
    # 実行・検証
    with pytest.raises(error):
        commands.prepare_commit(root, summary, state_root=tmp_path / "state")
    assert calls == []


def test_run_commit_when_hand_back_summary_blank(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """説明が空白だけなら、未着手のタスクがあっても引数の誤り（異常系）。"""
    # 準備
    root = make_workspace(make_item("T-1"))
    # 実行・検証
    with pytest.raises(ArgumentError, match="summary") as exc_info:
        commands.run_commit(root, "   ", now=_fixed_now, hand_back=True)
    assert exc_info.value.argument == "summary"


def test_run_commit_when_hand_back_no_workspace(tmp_path: Path) -> None:
    """ワークスペースが無ければ、tasks.yaml が壊れていてもワークスペースが無い誤り（異常系）。"""
    # 準備
    root = tmp_path / "workspace"
    (root / RECORD_DIR).mkdir(parents=True)
    (root / RECORD_DIR / "tasks.yaml").write_text("items: [\n", encoding="utf-8")
    # 実行・検証
    with pytest.raises(WorkspaceNotFoundError):
        commands.run_commit(root, "a", now=_fixed_now, hand_back=True)


# ===== 利用者の選択 =====

# 利用者の選択を確かめる検討事項の案
CHOICE_OPTIONS = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]


def test_run_adopt_when_user_choice(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """利用者の選択を片付けて返却し、削除する前の選択を変更履歴に残す（正常系）。"""
    # 準備
    chosen = {"key": "B", "at": DEFAULT_TIMESTAMP}
    root = make_workspace(make_item("D-1", options=CHOICE_OPTIONS, user_choice=chosen))
    # 実行
    payload = commands.run_adopt(root, [AdoptItem(id="D-1", key="B")], now=_fixed_now)
    # 検証
    assert payload_helpers.rows(payload["items"])[0]["user_choice"] == chosen
    decision = _read_items(root, "decisions.yaml")[0]
    assert "user_choice" not in decision
    assert decision["status"] == "決定済み"
    assert as_dict(as_dicts(as_dict(_read_history(root)["D-1"])["history"])[-1]["before"])["user_choice"] == chosen


def test_run_adopt_when_no_user_choice(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """利用者の選択を持たなければ結果の user_choice は None（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=CHOICE_OPTIONS))
    # 実行
    payload = commands.run_adopt(root, [AdoptItem(id="D-1", key="A")], now=_fixed_now)
    # 検証
    row = payload_helpers.rows(payload["items"])[0]
    assert "user_choice" in row
    assert row["user_choice"] is None


@pytest.mark.parametrize(
    ("removed", "expected_keys", "expected_choice"),
    [
        pytest.param("B", ["A", "C"], None, id="chosen_option"),
        pytest.param("C", ["A", "B"], "B", id="other_option"),
    ],
)
def test_run_edit_option_when_user_chosen_option_removed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    removed: str,
    expected_keys: list[str],
    expected_choice: str | None,
) -> None:
    """利用者が選んだ案を削除すると利用者の選択も削除し、ほかの案の削除では残す（正常系）。"""
    # 準備
    root = make_workspace(
        make_item(
            "D-1",
            options=[*CHOICE_OPTIONS, {"key": "C", "content": "案 C"}],
            user_choice={"key": "B", "at": DEFAULT_TIMESTAMP},
        )
    )
    # 実行
    commands.run_edit_option(root, "D-1", "remove", removed, None, now=_fixed_now)
    # 検証
    decision = _read_items(root, "decisions.yaml")[0]
    assert [option["key"] for option in as_dicts(decision["options"])] == expected_keys
    assert as_dict(decision.get("user_choice", {})).get("key") == expected_choice
    assert ("user_choice" in decision) == (expected_choice is not None)
    assert decision["status"] == "未決定"


def test_run_user_choices(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """利用者の選択を持つ検討事項だけを送信した日時の古い順に返却する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item(
            "D-1",
            options=CHOICE_OPTIONS,
            user_choice={"key": "B", "at": "2026-10-01T10:00:00+00:00"},
        ),
        make_item(
            "D-2",
            options=CHOICE_OPTIONS,
            user_choice={"key": "A", "at": "2026-10-01T09:00:00+00:00"},
        ),
        make_item("D-3", options=CHOICE_OPTIONS),
    )
    write_yaml(
        root / RECORD_DIR / "comments.yaml",
        {
            "seq": 1,
            "items": [
                {"id": "C-1", "target": "D-3", "choice": {"key": "A"}, "created": DEFAULT_TIMESTAMP}
            ],
        },
    )
    before = snapshot_tree(root)
    # 実行
    payload = commands.run_user_choices(root)
    # 検証
    items = payload_helpers.rows(payload["items"])
    assert [item["id"] for item in items] == ["D-2", "D-1"]
    assert (items[0]["key"], items[0]["content"], "note" in items[0]) == ("A", "案 A", False)
    assert (items[1]["key"], items[1]["content"], "note" in items[1]) == ("B", "案 B", False)
    assert items[1]["at"] == "2026-10-01T10:00:00+00:00"
    assert snapshot_tree(root) == before


def test_run_user_choices_when_none(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """利用者の選択が無ければ空（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=CHOICE_OPTIONS))
    # 実行
    payload = commands.run_user_choices(root)
    # 検証
    assert payload == {"items": []}


def test_run_user_choices_when_rule_mismatch(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """利用者の選択が案に無い記号を指すと返却しない（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", options=CHOICE_OPTIONS, user_choice={"key": "Z", "at": "2026-10-01T10:00:00+00:00"})
    )
    # 実行
    with pytest.raises(SchemaMismatchError) as exc_info:
        commands.run_user_choices(root)
    # 検証
    assert exc_info.value.lines[0].startswith("decisions.yaml: items[0].user_choice:")


def test_run_commit_when_publish(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """まとめた書き換えと一緒に、公開していない AI の書き込みと状態の記録を公開する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={
            "changes.yaml": (
                "last_seq: 2\n"
                "sets:\n"
                "  - {id: V-1, at: '2026-10-12T00:00:00+00:00', summary: D-1 を足す,"
                " until_seq: 1, added: [D-1], changed: []}\n"
                "pending: {added: [], changed: [D-1]}\n"
            )
        },
    )
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=DEFAULT_TIMESTAMP),
            make_post("TH-1-2", author="ai", body="[変更](#diff=next)", published=False),
            status="closed",
            events=[
                {
                    "kind": "closed",
                    "author": "ai",
                    "reason": None,
                    "created": DEFAULT_TIMESTAMP,
                    "published": False,
                }
            ],
        ),
    )
    # 実行
    payload = commands.run_commit(root, "D-1 を修正し、TH-1 に返信する", now=_fixed_now)
    # 検証
    assert (payload["id"], payload["changed"], payload["published"]) == ("V-2", ["D-1"], ["TH-1"])
    thread = _read_threads(root)[0]
    assert "published" not in as_dicts(thread["posts"])[1]
    assert "published" not in as_dicts(thread["events"])[0]
    assert as_dicts(thread["posts"])[1]["body"] == "[変更](#diff=V-2)"


def test_run_commit_when_publish_only(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """まとめる書き換えが無くても公開だけをする（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={"changes.yaml": "last_seq: 1\nsets: []\npending: {added: [], changed: []}\n"},
    )
    write_threads(
        root,
        make_thread("TH-1", published_values={"summary": "案の相談", "tags": []}),
        make_thread(
            "TH-2", make_post("TH-2-1", author="ai", body="[変更](#diff=next)"), published=False
        ),
    )
    changes_before = (root / RECORD_DIR / "changes.yaml").read_bytes()
    # 実行
    payload = commands.run_commit(root, "返信を公開する", now=_fixed_now)
    # 検証
    assert (payload["id"], payload["published"]) == (None, ["TH-1", "TH-2"])
    assert (root / RECORD_DIR / "changes.yaml").read_bytes() == changes_before
    assert as_dicts(_read_threads(root)[1]["posts"])[0]["body"] == "[変更](#diff=next)"


def test_run_commit_when_publish_fails(
    monkeypatch: pytest.MonkeyPatch,
    failing_replace: FailingReplace,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開を書けなければ、まとまりを書いた後に書き込みの失敗にする（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={"changes.yaml": "last_seq: 1\nsets: []\npending: {added: [D-1], changed: []}\n"},
    )
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1"), make_post("TH-1-2", author="ai", published=False)),
    )
    monkeypatch.setattr(os, "replace", failing_replace("threads.yaml"))
    # 実行・検証
    with pytest.raises(errors.WriteFailedError):
        commands.run_commit(root, "足す", now=_fixed_now)
    assert as_dicts(_read_changes(root)["sets"])[0]["added"] == ["D-1"]
    assert as_dicts(_read_threads(root)[0]["posts"])[1]["published"] is False


def _open_decisions_path(root: Path) -> Path:
    """決まっていない検討事項の記録のパスを返却する。"""
    return state.workspace_dir(state.state_root(os.environ), workspace_id_of(root)) / "open_decisions.json"


def _write_open_decisions(root: Path, *decisions: str) -> None:
    """決まっていない検討事項の記録を書き込む。"""
    path = _open_decisions_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"decisions": list(decisions)}), encoding="utf-8")


def _settled_items(make_item: MakeItem) -> list[dict[str, object]]:
    """決定済みの D-1 と、D-1 が指す確認中の A-1 を作る。"""
    return [
        make_item(
            "D-1",
            status="決定済み",
            options=[{"key": "A", "content": "案 A", "adopted": True}],
            related=[{"to": "A-1", "type": "see_also"}],
        ),
        make_item("A-1", status="確認中"),
    ]


@pytest.mark.parametrize(
    "pending",
    [pytest.param("[D-1]", id="pending"), pytest.param("[]", id="no_pending")],
)
@pytest.mark.parametrize(
    ("flags", "completed", "doc_status", "doc_in_set", "open_decisions"),
    [
        pytest.param({"hand_back": True}, ["A-1"], "完成", True, [], id="hand_back"),
        pytest.param({"complete_docs": True}, ["A-1"], "完成", True, [], id="complete_docs"),
        pytest.param({}, [], "確認中", False, ["D-1"], id="neither"),
    ],
)
def test_run_commit_when_docs_completed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    pending: str,
    flags: dict[str, bool],
    completed: list[str],
    doc_status: str,
    *,
    doc_in_set: bool,
    open_decisions: list[str],
) -> None:
    """判定する呼び出しだけが、完成にした資料を同じまとまりに入れる（正常系）。"""
    # 準備
    root = make_workspace(
        *_settled_items(make_item),
        raw_files={"changes.yaml": f"last_seq: 1\nsets: []\npending: {{added: [], changed: {pending}}}\n"},
        bodies={"A-1.mark.md": "本文\n"},
    )
    _write_open_decisions(root, "D-1")
    # 実行
    payload = commands.run_commit(
        root,
        "D-1 を決める",
        now=_fixed_now,
        hand_back=flags.get("hand_back", False),
        complete_docs=flags.get("complete_docs", False),
    )
    # 検証
    assert payload["completed_docs"] == completed
    assert ("A-1" in as_list(payload["changed"])) is doc_in_set
    assert _read_items(root, "docs.yaml")[0]["status"] == doc_status
    assert cast("object", json.loads(_open_decisions_path(root).read_text(encoding="utf-8"))) == {"decisions": open_decisions}


def _skip_completion(monkeypatch: pytest.MonkeyPatch) -> None:
    """資料の判定ができないとする。"""
    monkeypatch.setattr(commands, "complete_settled_docs", ignoring_args(lambda: None))


def _fail_open_decisions(monkeypatch: pytest.MonkeyPatch) -> None:
    """決まっていない検討事項の記録を書けないとする。"""

    def _save(*_args: object, **_kwargs: object) -> None:
        """書き込めないとして WriteFailedError を送出する。"""
        msg = "書き込めませんでした: open_decisions.json（置き換えできません）"
        raise errors.WriteFailedError(msg)

    monkeypatch.setattr(commands, "save_open_decisions", _save)


@pytest.mark.parametrize(
    ("fail", "expected_skipped"),
    [
        pytest.param(_skip_completion, 0, id="not_judged"),
        pytest.param(_fail_open_decisions, 1, id="save_failed"),
    ],
)
def test_run_commit_when_completion_skipped(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    fail: Callable[[pytest.MonkeyPatch], None],
    expected_skipped: int,
) -> None:
    """判定できない・記録を書けないときも、まとまりの追加と公開を続ける（異常系）。"""
    # 準備
    root = make_workspace(
        *_settled_items(make_item),
        raw_files={"changes.yaml": "last_seq: 1\nsets: []\npending: {added: [], changed: [D-1]}\n"},
        bodies={"A-1.mark.md": "本文\n"},
    )
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1"), make_post("TH-1-2", author="ai", seen=False, published=False)),
    )
    _write_open_decisions(root, "D-1")
    before = _open_decisions_path(root).read_bytes()
    fail(monkeypatch)
    # 実行
    with caplog.at_level(logging.WARNING):
        payload = commands.run_commit(root, "D-1 を決める", now=_fixed_now, hand_back=True)
    # 検証
    assert (payload["id"], payload["published"]) == ("V-1", ["TH-1"])
    assert _open_decisions_path(root).read_bytes() == before
    skipped = [record for record in caplog.records if record.getMessage().startswith("mindstella.docs.completion_skipped")]
    assert len(skipped) == expected_skipped


def _external_doc(make_item: MakeItem, item_id: str) -> dict[str, object]:
    """`body` を持たず、ext の develop の docs/a.md を指す外部の資料の行を作る。"""
    item = make_item(item_id, external={"source": "ext", "ref": "develop", "path": "docs/a.md"})
    del item["body"]
    return item


def test_run_check_with_external(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """外部の資料の問題と警告を含める（正常系）。"""
    # 準備
    root = make_workspace(_external_doc(make_item, "A-1"))
    problem = store.Problem(
        kind="missing_external",
        file=".mindstella/docs.yaml",
        id="A-1",
        key="items[0].external",
        detail="doc: docs/a.md",
    )
    warning = {
        "kind": "uncommittable_external",
        "file": ".mindstella/docs.yaml",
        "key": "items[0].external",
        "detail": "BranchNotAllowedError: 直コミットを許可していないブランチです",
    }
    called: list[tuple[list[str], int]] = []

    def _check_external(items: list[dict[str, object]], *, port: int, cwd: Path) -> tuple[list[store.Problem], list[dict[str, str]]]:
        """点検した資料の ID とポートを記録して、問題 1 件と警告 1 件を返却する。"""
        called.append(([str(item["id"]) for item in items], port))
        return [problem], [warning]

    monkeypatch.setattr(commands, "check_external", _check_external)
    # 実行
    payload = commands.run_check(root)
    # 検証
    assert payload["ok"] is False
    problems = payload_helpers.rows(payload["problems"])
    assert {"kind": "missing_external", "key": "items[0].external"}.items() <= problems[0].items()
    assert warning in payload_helpers.entries(payload["warnings"])
    assert called == [(["A-1"], 50002)]


@pytest.mark.parametrize(
    ("thread_target", "expected_target_external", "expected_calls"),
    [
        pytest.param("A-1", {"source": "ext", "ref": "develop", "path": "docs/a.md", "doc_id": "D1"}, 1, id="external"),
        pytest.param("A-2", None, 0, id="workspace_doc"),
    ],
)
def test_run_thread_with_external_target(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    monkeypatch: pytest.MonkeyPatch,
    thread_target: str,
    expected_target_external: dict[str, object] | None,
    expected_calls: int,
) -> None:
    """外部の資料へのスレッドに target_external を付ける（正常系）。"""
    # 準備
    root = make_workspace(_external_doc(make_item, "A-1"), make_item("A-2"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", read=True), target=thread_target))
    calls: list[object] = []

    def _external_target(ref: ExternalRef, *, port: int, cwd: Path) -> dict[str, object]:
        """呼ばれた外部の文書の指定を記録して、決めた値を返却する。"""
        calls.append(ref)
        return {"source": ref.source, "ref": ref.ref, "path": ref.path, "doc_id": "D1"}

    monkeypatch.setattr(commands, "external_target", _external_target)
    # 実行
    payload = commands.run_thread(root, ["TH-1"], unread_only=False, lock=_counting_lock([]))
    # 検証
    assert payload_helpers.rows(payload["items"])[0]["target_external"] == expected_target_external
    assert len(calls) == expected_calls


def test_run_thread_with_target_file(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLAUDE.md へのスレッドに target_file を付ける（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    ancestor = root.parent / "CLAUDE.md"
    ancestor.write_text("本文\n", encoding="utf-8")
    targets = [f"claude-md:{ancestor}", "local-rule", "claude-md:/a/CLAUDE.md", "D-1"]
    write_threads(
        root,
        *(
            make_thread(f"TH-{number}", make_post(f"TH-{number}-1", read=True), target=target)
            for number, target in enumerate(targets, start=1)
        ),
    )
    find = Finder({targets[0]: ancestor, "local-rule": root / "CLAUDE.local.md"})
    timeouts: list[float] = []

    def _with_git_tracked(files: Sequence[ClaudeMdFile], *, timeout: float) -> tuple[ClaudeMdFile, ...]:
        """上限の秒数を記録し、受けた一覧を返却する。"""
        timeouts.append(timeout)
        return tuple(files)

    monkeypatch.setattr(commands, "with_git_tracked", _with_git_tracked)
    # 実行
    payload = commands.run_thread(
        root,
        ["TH-1", "TH-2", "TH-3", "TH-4"],
        unread_only=False,
        lock=_counting_lock([]),
        find_claude_md=find,
    )
    # 検証
    files = [row["target_file"] for row in payload_helpers.rows(payload["items"])]
    assert [as_dict(file)["status"] for file in files[:3]] == ["ok", "missing", "not_applied"]
    assert files[3] is None
    assert (find.calls, timeouts) == (1, [10.0])


def test_run_thread_when_no_claude_md(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """CLAUDE.md へのスレッドが無ければ検索しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", read=True), target="D-1"))
    find = Finder({})
    # 実行
    payload = commands.run_thread(
        root, ["TH-1"], unread_only=False, lock=_counting_lock([]), find_claude_md=find
    )
    # 検証
    assert payload_helpers.rows(payload["items"])[0]["target_file"] is None
    assert find.calls == 0


def test_run_adopt_when_multiple(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """複数件を 1 回で書き、案が無い件だけをエラーにする（正常系）。"""
    # 準備
    options = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]
    root = make_workspace(*(make_item(f"D-{number}", options=options) for number in (1, 2, 3)))
    calls: list[int] = []
    original = commands.save_change

    def _save(workspace: store.Workspace, change: store.Change) -> object:
        """呼び出しを記録して、元の関数で書き込む。"""
        calls.append(1)
        return original(workspace, change)

    monkeypatch.setattr(commands, "save_change", _save)
    # 実行
    payload = commands.run_adopt(
        root,
        [
            AdoptItem(id="D-1", key="A"),
            AdoptItem(id="D-2", key="Z"),
            AdoptItem(id="D-3", key="B"),
            AdoptItem(id="D-1", key="B"),
        ],
        now=_fixed_now,
    )
    # 検証
    rows = payload_helpers.rows(payload["items"])
    assert [row["id"] for row in rows] == ["D-1", "D-2", "D-3", "D-1"]
    assert [row["error"] is None for row in rows] == [True, False, True, True]
    assert all(word in str(rows[1]["error"]) for word in ("Z", "A", "B"))
    assert rows[3]["previous"] == "A"
    saved = _read_items(root, "decisions.yaml")
    assert [item["status"] for item in saved] == ["決定済み", "未決定", "決定済み"]
    assert [option.get("adopted", False) for option in as_dicts(saved[0]["options"])] == [False, True]
    history = _read_history(root)
    first = as_dicts(as_dict(history["D-1"])["history"])
    third = as_dicts(as_dict(history["D-3"])["history"])
    assert (len(first), len(third)) == (2, 1)
    assert len({entry["seq"] for entry in [*first, *third]}) == 3
    assert len(calls) == 1


def test_run_thread_when_multiple(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """複数件を返却し、既読を 1 回で書く（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root, make_thread("TH-1", make_post("TH-1-1")), make_thread("TH-2", make_post("TH-2-1"))
    )
    calls: list[int] = []
    # 実行
    payload = commands.run_thread(
        root, ["TH-2", "TH-9", "TH-1", "TH-2"], unread_only=True, lock=_counting_lock(calls)
    )
    # 検証
    rows = payload_helpers.rows(payload["items"])
    assert [row["id"] for row in rows] == ["TH-2", "TH-9", "TH-1", "TH-2"]
    assert (sorted(rows[1]), "TH-9" in str(rows[1]["error"])) == (["error", "id"], True)
    assert [len(payload_helpers.rows(rows[index]["posts"])) for index in (0, 2, 3)] == [1, 1, 0]
    assert len(calls) == 1
    assert [as_dicts(thread["posts"])[0]["read"] for thread in _read_threads(root)] == [True, True]


def test_run_thread_when_same_external_target(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """同じ外部の資料は 1 回だけ取得する（正常系）。"""
    # 準備
    root = make_workspace(_external_doc(make_item, "A-1"))
    write_threads(root, make_thread("TH-1", target="A-1"), make_thread("TH-2", target="A-1"))
    calls: list[object] = []

    def _external_target(ref: ExternalRef, *, port: int, cwd: Path) -> dict[str, object]:
        """呼ばれた外部の文書の指定を記録して、決めた値を返却する。"""
        calls.append(ref)
        return {"doc_id": "D1"}

    monkeypatch.setattr(commands, "external_target", _external_target)
    # 実行
    payload = commands.run_thread(root, ["TH-1", "TH-2"], unread_only=False, lock=_counting_lock([]))
    # 検証
    assert [row["target_external"] for row in payload_helpers.rows(payload["items"])] == [
        {"doc_id": "D1"},
        {"doc_id": "D1"},
    ]
    assert len(calls) == 1


def test_run_reply(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """件ごとの結果を渡した順に返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"), make_thread("TH-2", status="closed"))
    # 実行
    payload = commands.run_reply(
        root,
        [
            ReplyItem(id="TH-1", body="返信です", summary="要約"),
            ReplyItem(id="TH-2", body="返信です", summary="要約"),
        ],
        now=_thread_now,
    )
    # 検証
    replied, rejected = payload_helpers.rows(payload["items"])
    assert replied == {
        "id": "TH-1",
        "error": None,
        "post": "TH-1-2",
        "created": THREAD_NOW,
        "taken": [],
        "feedback_pending": False,
        "published": False,
    }
    assert (sorted(rejected), rejected["id"]) == (["error", "id"], "TH-2")
    assert "set_thread_status" in str(rejected["error"])


def test_run_update_thread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """件ごとの結果を渡した順に返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", read=True)), make_thread("TH-2"))
    # 実行
    payload = commands.run_update_thread(
        root, [UpdateItem(id="TH-1", take=True), UpdateItem(id="TH-2")], now=_thread_now
    )
    # 検証
    updated, rejected = payload_helpers.rows(payload["items"])
    assert updated == {"id": "TH-1", "error": None, "taken": ["TH-1-1"], "feedback_pending": False}
    assert (sorted(rejected), rejected["id"]) == (["error", "id"], "TH-2")
    assert str(rejected["error"]).startswith("引数の誤り: summary:")


def _adopt_many(root: Path, count: int) -> dict[str, object]:
    """採用を count 件指定して呼ぶ。"""
    return commands.run_adopt(root, [AdoptItem(id="D-1", key="A")] * count)


def _reply_many(root: Path, count: int) -> dict[str, object]:
    """返信を count 件指定して呼ぶ。"""
    return commands.run_reply(root, [ReplyItem(id="TH-1", body="a", summary="b")] * count)


def _set_status_many(root: Path, count: int) -> dict[str, object]:
    """状態の書き換えを count 件指定して呼ぶ。"""
    return commands.run_set_thread_status(root, [StatusItem(id="TH-1", status="closed")] * count)


def _update_many(root: Path, count: int) -> dict[str, object]:
    """要約の書き換えを count 件指定して呼ぶ。"""
    return commands.run_update_thread(root, [UpdateItem(id="TH-1", summary="a")] * count)


def _thread_many(root: Path, count: int) -> dict[str, object]:
    """取得を count 件指定して呼ぶ。"""
    return commands.run_thread(root, ["TH-1"] * count, unread_only=True, lock=_counting_lock([]))


@pytest.mark.parametrize("count", [pytest.param(0, id="empty"), pytest.param(101, id="over_limit")])
@pytest.mark.parametrize(
    ("call", "expected_argument"),
    [
        pytest.param(_adopt_many, "items", id="adopt"),
        pytest.param(_reply_many, "items", id="reply"),
        pytest.param(_set_status_many, "items", id="set_thread_status"),
        pytest.param(_update_many, "items", id="update_thread"),
        pytest.param(_thread_many, "ids", id="thread"),
    ],
)
def test_items_count_limit(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    snapshot_tree: SnapshotTree,
    call: Callable[[Path, int], dict[str, object]],
    expected_argument: str,
    count: int,
) -> None:
    """件数の誤りは、何も書かずに断る（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=[OPTION_A]))
    write_threads(root, make_thread("TH-1"))
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(ArgumentError) as exc_info:
        call(root, count)
    assert exc_info.value.argument == expected_argument
    assert snapshot_tree(root) == before


@pytest.mark.parametrize(
    ("task_ids", "expected"),
    [
        pytest.param(
            ["T-10", "T-2", "T-3", "T-4"], ["T-2: 未着手: T-2の題", "T-10: 進行中: T-10の題"], id="open"
        ),
        pytest.param([], [], id="no_file"),
    ],
)
def test_open_task_lines(
    make_workspace: MakeWorkspace, make_item: MakeItem, task_ids: list[str], expected: list[str]
) -> None:
    """未着手・進行中だけを番号の順に返却する（正常系）。"""
    # 準備
    tasks = {
        "T-10": make_item("T-10", status="進行中"),
        "T-2": make_item("T-2"),
        "T-3": make_item("T-3", status="保留", reason="利用者が素材を置いたら"),
        "T-4": make_item("T-4", status="完了"),
    }
    root = make_workspace(*(tasks[task_id] for task_id in task_ids))
    # 実行
    result = commands.open_task_lines(root)
    # 検証
    assert result == expected


def test_run_commit_when_threads_undecided_without_hand_back(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """作業の途中の commit はスレッドの扱いを問わない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={"changes.yaml": "last_seq: 1\nsets: []\npending: {added: [D-1], changed: []}\n"},
    )
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", author="ai", seen=True)))
    # 実行
    payload = commands.run_commit(root, "途中", now=_fixed_now)
    # 検証
    assert payload["id"] == "V-1"


# 指摘の登録の指定が無いスレッドの見出し
FEEDBACK_HEADING = (
    "指摘の登録の指定が無いスレッドが残っています"
    "（reply・set_thread_status・update_thread の feedback で、登録先のタスクか、登録する指摘が無いことを"
    "指定してから呼び直してください）"
)

TAKEN_AT = "2026-10-12T01:00:00+00:00"


def _config(text: str) -> dict[str, str]:
    """`summary` に、引き渡した行を続けた config.yaml を返却する。"""
    return {"config.yaml": f"summary: 題名\nlinks: []\n{text}"}


def _taken_post(make_post: MakePost, post_id: str, feedback: dict[str, object]) -> dict[str, object]:
    """取り込み済みで、指摘の登録の指定を持つ利用者の書き込みを作る。"""
    return {**make_post(post_id, read=True, taken=TAKEN_AT), "feedback": feedback}


@pytest.mark.parametrize(
    ("config", "hand_back", "expected", "warnings"),
    [
        pytest.param("", True, None, 0, id="hand_back"),
        pytest.param("", False, {"status": "pending"}, 0, id="keep_hand"),
        pytest.param("feedback_check: true\n", True, {"status": "pending"}, 1, id="invalid"),
    ],
)
def test_run_commit_when_feedback_check_off(
    make_workspace: MakeWorkspace,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    caplog: pytest.LogCaptureFixture,
    config: str,
    expected: dict[str, object] | None,
    warnings: int,
    *,
    hand_back: bool,
) -> None:
    """確認が無効な場合のみ、手番を返す commit が未指定の記録を削除する（正常系）。"""
    # 準備
    root = make_workspace(raw_files=_config(config))
    write_threads(root, make_thread("TH-1", _taken_post(make_post, "TH-1-1", {"status": "pending"})))
    # 実行
    with caplog.at_level(logging.WARNING):
        commands.run_commit(root, "a", now=_fixed_now, hand_back=hand_back)
    # 検証
    assert as_dicts(_read_threads(root)[0]["posts"])[0].get("feedback") == expected
    messages = [record.getMessage() for record in caplog.records]
    assert sum(message.startswith("mindstella.commit.feedback_check_invalid") for message in messages) == warnings


@pytest.mark.parametrize(
    ("config", "pending"),
    [
        pytest.param("feedback_check: {enabled: true}\n", True, id="enabled"),
        pytest.param("feedback_check: {enabled: false}\n", False, id="disabled"),
        pytest.param("feedback_check: true\n", False, id="invalid"),
    ],
)
def test_run_reply_when_feedback(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    config: str,
    *,
    pending: bool,
) -> None:
    """件ごとの指定を記録し、未指定の書き込みが残るかを返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("T-1", status="保留", reason="素材待ち"), raw_files=_config(config))
    write_threads(root, *(make_thread(f"TH-{n}", make_post(f"TH-{n}-1", read=True)) for n in range(1, 5)))
    before = _read_threads(root)
    feedbacks = [
        FeedbackItem(status="registered", tasks=["T-1"]),
        None,
        FeedbackItem(status="registered", tasks=["T-1", "T-9"]),
        FeedbackItem(status="registered"),
    ]
    items = [
        ReplyItem(id=f"TH-{n}", body="返信です", summary="要約", take=True, feedback=feedback)
        for n, feedback in enumerate(feedbacks, start=1)
    ]
    # 実行
    payload = commands.run_reply(root, items, now=_thread_now)
    # 検証
    first, second, missing, invalid = payload_helpers.rows(payload["items"])
    assert (first["feedback_pending"], second["feedback_pending"]) == (False, pending)
    assert ("T-9" in str(missing["error"]), "T-1" in str(missing["error"])) == (True, False)
    assert str(invalid["error"]).startswith("引数の誤り: feedback")
    after = _read_threads(root)
    assert as_dicts(after[0]["posts"])[0]["feedback"] == {"status": "registered", "tasks": ["T-1"], "at": THREAD_NOW}
    assert after[2:] == before[2:]


@pytest.mark.parametrize(
    ("feedback", "expectation", "posts"),
    [
        pytest.param(FeedbackItem(status="none"), nullcontext(), 2, id="none"),
        pytest.param(
            FeedbackItem(status="registered", tasks=["T-1"]), pytest.raises(SchemaMismatchError), 1, id="registered"
        ),
    ],
)
def test_run_reply_when_tasks_broken(
    make_workspace: MakeWorkspace,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    feedback: FeedbackItem,
    expectation: AbstractContextManager[object],
    posts: int,
) -> None:
    """タスクは、登録先の指定がある場合のみ参照する（異常系）。"""
    # 準備
    root = make_workspace(raw_files={"tasks.yaml": "items: [\n"})
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", read=True)))
    item = ReplyItem(id="TH-1", body="返信です", summary="要約", take=True, feedback=feedback)
    # 実行・検証
    with expectation:
        commands.run_reply(root, [item], now=_thread_now)
    assert len(as_dicts(_read_threads(root)[0]["posts"])) == posts


def test_run_set_thread_status_when_feedback(
    make_workspace: MakeWorkspace, make_post: MakePost, make_thread: MakeThread, write_threads: WriteThreads
) -> None:
    """状態を変えない件にも指定を記録し、拒否した件には記録しない（正常系）。"""
    # 準備
    root = make_workspace()
    write_threads(
        root,
        make_thread("TH-1", _taken_post(make_post, "TH-1-1", {"status": "pending"}), status="closed"),
        make_thread(
            "TH-2",
            _taken_post(make_post, "TH-2-1", {"status": "pending"}),
            make_post("TH-2-2", author="ai", seen=False),
        ),
    )
    before = _read_threads(root)
    none = FeedbackItem(status="none")
    # 実行
    payload = commands.run_set_thread_status(
        root, [StatusItem(id=thread_id, status="closed", feedback=none) for thread_id in ("TH-1", "TH-2")], now=_thread_now
    )
    # 検証
    recorded, rejected = payload_helpers.rows(payload["items"])
    assert (recorded["changed"], recorded["published"], recorded["feedback_pending"]) == (False, True, False)
    assert sorted(rejected) == ["error", "id"]
    after = _read_threads(root)
    assert as_dict(as_dicts(after[0]["posts"])[0]["feedback"])["status"] == "none"
    assert after[1] == before[1]


def test_run_update_thread_when_feedback_only(
    make_workspace: MakeWorkspace, make_post: MakePost, make_thread: MakeThread, write_threads: WriteThreads
) -> None:
    """指定のみの件は、要約とタグを変えずに記録する（正常系）。"""
    # 準備
    root = make_workspace()
    write_threads(root, make_thread("TH-1", _taken_post(make_post, "TH-1-1", {"status": "pending"})))
    before = _read_threads(root)[0]
    # 実行
    payload = commands.run_update_thread(
        root, [UpdateItem(id="TH-1", feedback=FeedbackItem(status="none"))], now=_thread_now
    )
    # 検証
    assert payload_helpers.rows(payload["items"]) == [
        {"id": "TH-1", "error": None, "taken": [], "feedback_pending": False}
    ]
    after = _read_threads(root)[0]
    assert (after["summary"], after["tags"], "published_values" in after) == (before["summary"], before["tags"], False)


@pytest.mark.parametrize(
    ("with_task", "expected_message", "expected_lines"),
    [
        pytest.param(False, FEEDBACK_HEADING, ["TH-2: 本文", "TH-10: 要約 10"], id="feedback"),
        pytest.param(
            True,
            TASK_HEADING,
            ["T-1: 進行中: T-1の題", f"エラー: {FEEDBACK_HEADING}", "TH-2: 本文", "TH-10: 要約 10"],
            id="with_task",
        ),
    ],
)
def test_check_hand_back_when_feedback_pending(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    expected_message: str,
    expected_lines: list[str],
    *,
    with_task: bool,
) -> None:
    """未指定の書き込みを持つスレッドを並べて拒む（異常系）。"""
    # 準備
    root = make_workspace(*([make_item("T-1", status="進行中")] if with_task else []))
    pending: dict[str, object] = {"status": "pending"}
    registered: dict[str, object] = {"status": "registered", "tasks": ["T-1"], "at": TAKEN_AT}
    write_threads(
        root,
        make_thread("TH-10", _taken_post(make_post, "TH-10-1", pending), summary="要約 10"),
        make_thread(
            "TH-2", {**_taken_post(make_post, "TH-2-1", pending), "body": "本文"}, status="closed", summary=None
        ),
        make_thread("TH-3", _taken_post(make_post, "TH-3-1", registered)),
    )
    # 実行・検証
    with pytest.raises(errors.HandBackRejectedError) as exc_info:
        commands.check_hand_back(root, feedback_check=True)
    assert exc_info.value.args[0] == expected_message
    assert exc_info.value.lines == expected_lines


def test_check_hand_back_when_feedback_check_disabled(
    make_workspace: MakeWorkspace, make_post: MakePost, make_thread: MakeThread, write_threads: WriteThreads
) -> None:
    """確認が無効なら、未指定の書き込みがあっても送出しない（正常系）。"""
    # 準備
    root = make_workspace()
    write_threads(root, make_thread("TH-1", _taken_post(make_post, "TH-1-1", {"status": "pending"}), status="closed"))
    # 実行・検証（例外を送出しない）
    commands.check_hand_back(root, feedback_check=False)


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        pytest.param("feedback_check: {enabled: true}\n", True, id="enabled"),
        pytest.param("feedback_check: {enabled: false}\n", False, id="disabled"),
        pytest.param("", False, id="missing"),
        pytest.param("feedback_check: {enabled: true}\nhistory_limit: -1\n", True, id="other_key_invalid"),
    ],
)
def test_read_feedback_check(make_workspace: MakeWorkspace, config: str, *, expected: bool) -> None:
    """キーの有無と値で決定する（正常系）。"""
    # 準備
    root = make_workspace(raw_files=_config(config))
    # 実行
    result = commands._read_feedback_check(root)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    "config",
    [
        pytest.param("feedback_check: true\n", id="bool"),
        pytest.param("feedback_check: {}\n", id="empty"),
        pytest.param("feedback_check: {enabled: 'yes'}\n", id="text"),
        pytest.param("x: [\n", id="not_yaml"),
    ],
)
def test_read_feedback_check_when_invalid(make_workspace: MakeWorkspace, config: str) -> None:
    """構造が合わなければスキーマの誤り（異常系）。"""
    # 準備
    root = make_workspace(raw_files=_config(config))
    # 実行・検証
    with pytest.raises(SchemaMismatchError):
        commands._read_feedback_check(root)


@pytest.mark.parametrize(
    ("status", "tasks"),
    [pytest.param("registered", ["T-1", "T-2"], id="registered"), pytest.param("none", None, id="none")],
)
def test_check_feedback(status: str, tasks: list[str] | None) -> None:
    """合う組は通す（正常系）。"""
    # 実行・検証（例外を送出しない）
    commands._check_feedback(FeedbackItem.model_validate({"status": status, "tasks": tasks}))


@pytest.mark.parametrize(
    ("status", "tasks"),
    [
        pytest.param("registered", None, id="registered_only"),
        pytest.param("registered", [], id="registered_empty"),
        pytest.param("registered", ["T-1", "T-1"], id="duplicated"),
        pytest.param("none", ["T-1"], id="none_with_tasks"),
        pytest.param("none", [], id="none_empty"),
    ],
)
def test_check_feedback_when_invalid(status: str, tasks: list[str] | None) -> None:
    """合わない組は引数の誤り（異常系）。"""
    # 実行・検証
    with pytest.raises(ArgumentError) as exc_info:
        commands._check_feedback(FeedbackItem.model_validate({"status": status, "tasks": tasks}))
    assert exc_info.value.argument == "feedback"
