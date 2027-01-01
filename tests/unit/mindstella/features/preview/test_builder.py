"""builder.py（プレビューのデータの収集・埋め込み・書き出し）の単体テスト。"""

from __future__ import annotations

import http.server
import json
import re
import socket
import threading
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, cast, override

import pytest
import yaml

import payload_helpers
from export_helpers import (
    Mdmark,
    Script,
    dist_url,
    export_html,
    integrity_of,
    license_url,
    make_fetch,
    make_library,
    make_responses,
    mdmark_url,
    package_url,
    write_export_preview_dir,
)
from fakes import fake_like
from json_values import as_dict, as_dicts, as_list, as_str
from mindstella.features.preview import builder
from mindstella.integrations.mdmark import mdmark_ref
from mindstella.server import wiring
from mindstella.shared import errors, store
from mindstella.shared.errors import SchemaMismatchError, WriteFailedError
from mindstella.shared.history import read_point
from workspace_fixtures import ADOPTED_OPTIONS, DEFAULT_TIMESTAMP, RECORD_DIR

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fixture_types import MakeItem, MakeWorkspace, SnapshotTree

# リポジトリの直下（tests/unit/mindstella/features/preview の 5 つ上）
REPO_ROOT = Path(__file__).resolve().parents[5]

# 書き出した日時
BUILT_AT = "2026-10-02T08:00:00+00:00"


def _read_embedded(html: str) -> dict[str, object]:
    """HTML の mindmap-data の要素の中身を JSON として読み込む。"""
    inner = html.split(builder.DATA_OPEN, 1)[1].split("</script>", 1)[0]
    return as_dict(cast("object", json.loads(inner)))


def test_read_records(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """その場で読み込んだ記録を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行
    first = builder.read_records(root, now=lambda: BUILT_AT, sources=wiring.PREVIEW_SOURCES)
    (root / RECORD_DIR / "decisions.yaml").write_text(
        yaml.safe_dump(
            {"items": [make_item("D-1"), make_item("D-2")]}, allow_unicode=True, sort_keys=False
        ),
        encoding="utf-8",
    )
    second = builder.read_records(root, now=lambda: BUILT_AT, sources=wiring.PREVIEW_SOURCES)
    # 検証
    assert [item["id"] for item in payload_helpers.rows(first["decisions"])] == ["D-1"]
    assert [item["id"] for item in payload_helpers.rows(second["decisions"])] == ["D-1", "D-2"]
    assert second["built_at"] == BUILT_AT


def test_read_records_when_schema_mismatch(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """スキーマに合わなければ返却しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", status="完了"))
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        builder.read_records(root, now=lambda: BUILT_AT, sources=wiring.PREVIEW_SOURCES)
    assert exc_info.value.lines[0].startswith("decisions.yaml: items[0].status:")


def test_read_records_when_unchanged(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """書き換えたファイルのみを検証し直す（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        make_item("T-1"),
        make_item("R-1"),
        make_item("A-1"),
        make_item("G-1"),
        make_item("N-1"),
        make_item("L-1"),
    )
    builder.read_records(root, now=lambda: BUILT_AT, sources=wiring.PREVIEW_SOURCES)
    (root / RECORD_DIR / "tasks.yaml").write_text(
        yaml.safe_dump({"items": [make_item("T-1", title="書き換えた後")]}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    calls: list[str] = []
    real_file_problems = store._file_problems

    def _recording(file_name: str, value: object) -> list[store.Problem]:
        """呼ばれたファイル名を記録してから本物に任せる。"""
        calls.append(file_name)
        return real_file_problems(file_name, value)

    monkeypatch.setattr(store, "_file_problems", _recording)
    # 実行
    data = builder.read_records(root, now=lambda: BUILT_AT, sources=wiring.PREVIEW_SOURCES)
    # 検証
    assert calls == ["tasks.yaml"]
    assert [item["title"] for item in payload_helpers.rows(data["tasks"])] == ["書き換えた後"]


@pytest.mark.parametrize(
    ("mdmark_settings", "expected"),
    [
        pytest.param({"mdmark": {"version": "v0.17.2"}}, [], id="supported"),
        pytest.param({"mdmark": {"version": "latest"}}, ["latest"], id="latest"),
        pytest.param({"mdmark": {"version": "v0.16.0"}}, ["latest"], id="unsupported"),
        pytest.param({}, ["latest"], id="missing"),
    ],
)
def test_prepare_mdmark_ref(mdmark_settings: dict[str, object], expected: list[str]) -> None:
    """問い合わせが要る場合のみ、latest を解決する（正常系）。"""
    # 準備
    versions: list[str | None] = []

    def _resolve(version: str | None) -> str:
        """渡されたバージョンを記録し、決めた ref を返却する。"""
        versions.append(version)
        return "develop"

    # 実行
    builder.prepare_mdmark_ref(store.as_settings(mdmark_settings), resolve=_resolve)
    # 検証
    assert versions == expected


def _settings_with_kinds(base: dict[str, object], kinds: list[str] | None) -> dict[str, object] | None:
    """表示する種類の既定を kinds にした設定を返却する。kinds が None なら None を返却する。"""
    if kinds is None:
        return None
    return {**base, "display": {"visible_kinds": kinds}}


def _read_records_or_lines(root: Path, last_settings: dict[str, object] | None) -> dict[str, object]:
    """記録を読み込んで返却する。SchemaMismatchError のときは lines だけを持つ辞書で返却する。"""
    try:
        return builder.read_records(
            root,
            last_settings=None if last_settings is None else store.as_settings(last_settings),
            now=lambda: BUILT_AT, sources=wiring.PREVIEW_SOURCES
        )
    except SchemaMismatchError as error:
        return {"error_lines": error.lines}


@pytest.mark.parametrize(
    ("last_kinds", "expected_kinds", "problem_key"),
    [
        pytest.param(["decisions"], ["decisions"], "settings_problem", id="with_last_settings"),
        pytest.param(None, None, "error_lines", id="without_last_settings"),
    ],
)
def test_read_records_when_settings_invalid(
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    last_kinds: list[str] | None,
    expected_kinds: list[str] | None,
    problem_key: str,
) -> None:
    """config.yaml だけが合わなければ最後に通った設定で返却する（正常系）。"""
    # 準備
    root = make_workspace(settings=_settings_with_kinds(valid_settings, ["rainbow"]))
    last_settings = _settings_with_kinds(valid_settings, last_kinds)
    # 実行
    outcome = _read_records_or_lines(root, last_settings)
    # 検証
    assert as_dict(as_dict(outcome.get("settings", {})).get("display", {})).get("visible_kinds") == expected_kinds
    assert as_str(as_list(outcome[problem_key])[0]).startswith("config.yaml: display.visible_kinds")


def test_collect_preview_data(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """種類ごとのキーと、指された本文だけを集める（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.mark.md"),
        make_item("R-1", body="../docs/R-1.mark.md"),
        bodies={"A-1.mark.md": "資料の本文\n", "X-1.mark.md": "どこからも指されない本文\n"},
    )
    workspace = store.load_workspace(root)
    # 実行
    data = builder.collect_preview_data(workspace, built_at=BUILT_AT, mdmark_ref="develop", sources=wiring.PREVIEW_SOURCES)
    # 検証
    assert set(data) == {
        "settings",
        "decisions",
        "tasks",
        "research",
        "docs",
        "terms",
        "notes",
        "logs",
        "bodies",
        "marked_bodies",
        "changes",
        "derived",
        "preset_counts",
        "built_at",
        "settings_problem",
        "mdmark_ref",
        "favorites",
    }
    assert data["mdmark_ref"] == "develop"
    assert data["bodies"] == {"../docs/A-1.mark.md": "資料の本文\n"}
    assert data["marked_bodies"] == {}
    assert data["settings_problem"] is None


def test_collect_preview_data_with_html_body(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """HTML の本文は原文を bodies に、行のマーカーつきを marked_bodies に入れる（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.mark.md"),
        make_item("A-2", body="../docs/A-2.html"),
        bodies={"A-1.mark.md": "資料の本文\n", "A-2.html": "<p>a</p>"},
    )
    workspace = store.load_workspace(root)
    # 実行
    data = builder.collect_preview_data(workspace, built_at=BUILT_AT, mdmark_ref="develop", sources=wiring.PREVIEW_SOURCES)
    # 検証
    assert data["bodies"] == {"../docs/A-1.mark.md": "資料の本文\n", "../docs/A-2.html": "<p>a</p>"}
    assert data["marked_bodies"] == {"../docs/A-2.html": '<p data-line="1" data-line-end="1">a</p>'}


def test_collect_preview_data_with_changes(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """まとまりと変更履歴を含める（正常系）。"""
    # 準備
    entry = {"seq": 1, "at": BUILT_AT, "before": {"status": "未決定"}}
    changes: dict[str, object] = {
        "last_seq": 1,
        "sets": [
            {
                "id": "V-1",
                "at": BUILT_AT,
                "summary": "決める",
                "until_seq": 1,
                "added": [],
                "changed": ["D-1"],
            }
        ],
        "pending": {"added": [], "changed": []},
    }
    root = make_workspace(
        make_item("D-1", status="決定済み", history=[entry]),
        raw_files={"changes.yaml": yaml.safe_dump(changes, allow_unicode=True, sort_keys=False)},
    )
    workspace = store.load_workspace(root)
    # 実行
    data = builder.collect_preview_data(workspace, built_at=BUILT_AT, mdmark_ref="develop", sources=wiring.PREVIEW_SOURCES)
    # 検証
    assert data["changes"] == {**changes, "turn_seq": 0, "turn_at": None}
    assert payload_helpers.rows(data["decisions"])[0]["history"] == [entry]



def _record_nothing(root: Path) -> None:
    """差分の始まりを記録しない。"""


def _record_turn_point(root: Path) -> None:
    """差分の始まりを記録する。"""
    read_point.save_turn_point(root, 3, "2026-11-28T05:50:00+00:00")


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        pytest.param(_record_nothing, (0, None), id="missing"),
        pytest.param(
            _record_turn_point,
            (3, "2026-11-28T05:50:00+00:00"),
            id="recorded",
        ),
    ],
)
def test_collect_preview_data_turn_point(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    record: Callable[[Path], None],
    expected: tuple[int, str | None],
) -> None:
    """今回の差分の始まりを changes に入れる（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    record(root)
    workspace = store.load_workspace(root)
    # 実行
    data = builder.collect_preview_data(workspace, built_at=BUILT_AT, mdmark_ref="develop", sources=wiring.PREVIEW_SOURCES)
    # 検証
    changes_data = payload_helpers.row(data["changes"])
    assert (changes_data["turn_seq"], changes_data["turn_at"]) == expected


@pytest.mark.parametrize("timeouts", [pytest.param({"library_sec": 30.0}, id="given"), pytest.param(None, id="omitted")])
def test_collect_preview_data_with_timeouts(
    make_workspace: MakeWorkspace, make_item: MakeItem, timeouts: dict[str, float] | None
) -> None:
    """画面の待ちの上限は、指定された場合のみ入れる（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(make_item("D-1")))
    # 実行
    result = builder.collect_preview_data(
        workspace, built_at="2026-01-01T00:00:00+00:00", mdmark_ref="0.17.0", timeouts=timeouts, sources=wiring.PREVIEW_SOURCES
    )
    # 検証
    assert result.get("timeouts") == timeouts
    assert ("timeouts" in result) is (timeouts is not None)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        pytest.param(None, [], id="missing"),
        pytest.param(
            "items:\n- id: D-1\n  added: '2026-11-28T00:00:00+00:00'\n- id: D-9\n  added: '2026-11-28T00:01:00+00:00'\n",
            ["D-1", "D-9"],
            id="recorded",
        ),
    ],
)
def test_collect_preview_data_with_favorites(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    content: str | None,
    expected: list[str],
) -> None:
    """お気に入りを favorites に入れる（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    _write_text_if_given(root / RECORD_DIR / "favorites.yaml", content)
    workspace = store.load_workspace(root)
    # 実行
    data = builder.collect_preview_data(workspace, built_at=BUILT_AT, mdmark_ref="develop", sources=wiring.PREVIEW_SOURCES)
    # 検証
    assert data["favorites"] == expected


def _write_text_if_given(path: Path, content: str | None) -> None:
    """中身を引き渡されたときだけファイルを書き込む（None はファイルを作らない）。"""
    if content is None:
        return
    path.write_text(content, encoding="utf-8")

def test_escape_for_script() -> None:
    """置き換えた文字列は </script> を含まず、JSON として読み込むと元に戻る（正常系）。"""
    # 準備
    original = {"a": "</script>&<b>"}
    json_text = json.dumps(original, ensure_ascii=False)
    # 実行
    escaped = builder.escape_for_script(json_text)
    # 検証
    assert "<" not in escaped
    assert ">" not in escaped
    assert "&" not in escaped
    assert cast("object", json.loads(escaped)) == original


def test_derive_preview_values(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """着手できる検討事項だけを返却し、削除した値を持たない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", status="決定済み", options=ADOPTED_OPTIONS),
        make_item("D-2", related=[{"to": "D-1", "type": "depends_on"}]),
        make_item("D-3", related=[{"to": "D-4", "type": "depends_on"}]),
        make_item("D-4"),
    )
    workspace = store.load_workspace(root)
    # 実行
    derived = builder.derive_preview_values(workspace)
    # 検証
    assert derived == {"ready": ["D-2", "D-4"]}


# 配る書き出しのテストが libraries.json に配置する描画のライブラリ（実物の VENDOR_LIBRARIES にあるパッケージ）
MARKED_SCRIPTS: list[Script] = [("marked", b"/* marked */")]

# 配る書き出しのテストが取る mdmark の中身（JavaScript・CSS）
MDMARK: Mdmark = (b"/* mdmark */", b".mdmark{}")

# 組み立てのテストの mdmark の ref と中身（ライセンスはプレビューのフォルダのファイルから読み込み、同梱した依存は取る）
MDMARK_VERSION = "0.13.0"
MODULE: Mdmark = (b"/* m */", b".m{}")

# 手元の HTTP サーバーが 200 で返却する本文
SERVED_BODY = b"abc"


class _Handler(http.server.BaseHTTPRequestHandler):
    """/a.js は 200 で本文を、/no-content は 204 を返却し、それ以外は 404 を返却する手元の HTTP サーバーの処理。

    /flaky-{状態コード} は 1 回目だけその状態コード（429 は `Retry-After: 1` を付ける）で、2 回目から 200 で本文を返却する。
    /always-403 は何回でも 403 を返却する。パスごとの要求の回数を `requests` に数える。
    """

    requests: ClassVar[Counter[str]] = Counter()

    def do_GET(self) -> None:
        """GET を受けて、パスで 200 か 404 かを決める。"""
        self.requests[self.path] += 1
        if self.path.startswith("/flaky-") and self.requests[self.path] == 1:
            # 1 回目だけ一時的な失敗を返却する
            status = int(self.path.removeprefix("/flaky-"))
            self.send_response(status)
            if status == 429:
                self.send_header("Retry-After", "1")
            self.end_headers()
            return
        if self.path.startswith("/flaky-"):
            # 2 回目からは取れる
            self.send_response(200)
            self.end_headers()
            self.wfile.write(SERVED_BODY)
            return
        if self.path == "/always-403":
            # 何回でも 403
            self.send_error(403)
            return
        # /a.js だけが取れる
        if self.path == "/a.js":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(SERVED_BODY)
        elif self.path == "/no-content":
            # 200 以外の成功（本文が無い）
            self.send_response(204)
            self.end_headers()
        else:
            # それ以外は 404
            self.send_error(404)

    @override
    def log_message(self, format: str, *args: object) -> None:
        """標準エラーへのアクセスログを出さない。"""


def _failing_fetch(url: str) -> bytes:
    """どの URL も取れない fetch の代わり。"""
    msg = f"取れませんでした: {url}"
    raise errors.DownloadFailedError(msg)


def _assert_in_order(text: str, parts: list[str]) -> None:
    """parts の各文字列が、text の中にこの順で現れることを確認する。"""
    positions = [text.index(part) for part in parts]
    assert positions == sorted(positions)


def _export_responses() -> dict[str, bytes]:
    """配る書き出しで取る URL → 中身（marked・mdmark の配布ファイルとライセンスの本文）を返却する。"""
    responses = make_responses(MARKED_SCRIPTS, mdmark=MDMARK)
    responses[mdmark_url("THIRD_PARTY_LICENSES.txt")] = "束ねた本文".encode()
    return responses


@pytest.fixture
def export_preview_dir(tmp_path: Path) -> Path:
    """書き出し用のビルド・marked の 1 行の libraries.json・React の画面のライセンスを配置したプレビューのフォルダを返却する。"""
    folder = tmp_path / "preview"
    write_export_preview_dir(folder, MARKED_SCRIPTS)
    return folder


@pytest.fixture
def local_server(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """127.0.0.1 の空きポートで HTTP サーバーを起動し、`http://127.0.0.1:{ポート}` を返却する。"""
    # 環境のプロキシを通さずに、手元のサーバーへ届かせる
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    _Handler.requests.clear()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.fixture
def closed_url(monkeypatch: pytest.MonkeyPatch) -> str:
    """誰も待ち受けていないポートの URL を返却する。"""
    # 環境のプロキシを通さずに、手元のポートへ届かせる
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = cast("tuple[str, int]", sock.getsockname())[1]
    return f"http://127.0.0.1:{port}/a.js"


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """取り直しの `time.sleep` を待たずに秒数を記録する差し替えにし、`random.uniform` を上限を返却する差し替えにして、記録を返却する。"""
    recorded: list[float] = []
    monkeypatch.setattr(builder.time, "sleep", recorded.append)
    monkeypatch.setattr(builder.random, "uniform", fake_like(builder.random.uniform)(lambda a, b: b))
    return recorded


def test_replace_file(tmp_path: Path) -> None:
    """中身を書き込んで置き換える（正常系）。"""
    # 準備
    path = tmp_path / "a.html"
    path.write_text("古い", encoding="utf-8")
    # 実行
    builder.replace_file(path, "新しい")
    # 検証
    assert path.read_text(encoding="utf-8") == "新しい"
    assert list(tmp_path.glob("*.tmp")) == []


def test_replace_file_when_parent_missing(tmp_path: Path) -> None:
    """親のフォルダが無ければフォルダを作らずに失敗する（異常系）。"""
    # 準備
    path = tmp_path / "無い" / "a.html"
    # 実行・検証
    with pytest.raises(WriteFailedError, match=r"a\.html"):
        builder.replace_file(path, "新しい")
    assert not (tmp_path / "無い").exists()


def test_plan_embedded_files(make_workspace: MakeWorkspace, make_item: MakeItem, tmp_path: Path) -> None:
    """画像と動画・音声を振り分ける（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.mark.md"),
        make_item("A-2", body="../docs/A-2.html"),
        bodies={
            "A-1.mark.md": "![図](../files/shot.PNG)\n\n![構成図](../files/shape.svg)\n\n![録画](../files/clip.mp4#t=3)\n\n![声](../files/voice.mp3)\n",
            "A-2.html": '<img src="../files/other.png">\n',
        },
    )
    files = root / "files"
    files.mkdir()
    (files / "shot.PNG").write_bytes(b"\x89PNG")
    (files / "shape.svg").write_bytes(b"<svg/>")
    (files / "clip.mp4").write_bytes(b"mp4")
    (files / "voice.mp3").write_bytes(b"mp3")
    (files / "other.png").write_bytes(b"png")
    workspace = store.load_workspace(root)
    # 実行
    plan = builder.plan_embedded_files(workspace, out=tmp_path / "配る.html")
    # 検証
    assert plan.replacements["../files/shot.PNG"] == "data:image/png;base64,iVBORw=="
    assert plan.replacements["../files/shape.svg"] == "data:image/svg+xml;base64,PHN2Zy8+"
    assert plan.replacements["../files/clip.mp4#t=3"] == "./配る_files/clip.mp4#t=3"
    assert plan.replacements["../files/voice.mp3"] == "./配る_files/voice.mp3"
    assert "../files/other.png" not in plan.replacements
    assert plan.copies == [(files / "clip.mp4", "clip.mp4"), (files / "voice.mp3", "voice.mp3")]
    assert plan.missing == []


def test_plan_embedded_files_when_missing(
    make_workspace: MakeWorkspace, make_item: MakeItem, tmp_path: Path
) -> None:
    """無いファイルとフォルダの外部を指すパスを missing にする（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.mark.md"),
        bodies={"A-1.mark.md": "![録画](../files/missing.mp4)\n\n![設定](../files/../config.yaml)\n"},
    )
    (root / "files").mkdir()
    workspace = store.load_workspace(root)
    # 実行
    plan = builder.plan_embedded_files(workspace, out=tmp_path / "配る.html")
    # 検証
    assert plan.missing == [("A-1", "../files/missing.mp4"), ("A-1", "../files/../config.yaml")]


def test_copy_embedded_files(tmp_path: Path) -> None:
    """同じ名前を置き換え、ほかのファイルを残す（正常系）。"""
    # 準備
    source = tmp_path / "files"
    (source / "打ち合わせ").mkdir(parents=True)
    (source / "clip.mp4").write_bytes(b"new clip")
    (source / "打ち合わせ" / "voice.mp3").write_bytes(b"voice")
    dest = tmp_path / "配る_files"
    dest.mkdir()
    (dest / "clip.mp4").write_bytes(b"old clip")
    (dest / "old.mp3").write_bytes(b"old")
    copies = [(source / "clip.mp4", "clip.mp4"), (source / "打ち合わせ" / "voice.mp3", "打ち合わせ/voice.mp3")]
    # 実行
    builder.copy_embedded_files(copies, out=tmp_path / "配る.html")
    # 検証
    assert (dest / "clip.mp4").read_bytes() == b"new clip"
    assert (dest / "打ち合わせ" / "voice.mp3").read_bytes() == b"voice"
    assert (dest / "old.mp3").read_bytes() == b"old"


def test_copy_embedded_files_when_empty(tmp_path: Path) -> None:
    """コピーが無ければフォルダを作らない（正常系）。"""
    # 実行
    builder.copy_embedded_files([], out=tmp_path / "配る.html")
    # 検証
    assert not (tmp_path / "配る_files").exists()


def test_add_file_paths(tmp_path: Path) -> None:
    """項目に記録したファイルの絶対パスを入れる。本文を持つ項目は本文のファイル（正常系）。"""
    # 準備
    root = tmp_path / "w"
    data: dict[str, object] = {
        "docs": [{"id": "A-1", "body": "../docs/A-1.mark.md"}],
        "decisions": [{"id": "D-1"}],
    }
    # 実行
    builder.add_file_paths(data, root)
    # 検証
    assert as_dicts(data["docs"])[0]["file_path"] == str(tmp_path / "w" / "docs" / "A-1.mark.md")
    assert as_dicts(data["decisions"])[0]["file_path"] == str(tmp_path / "w" / ".mindstella" / "decisions.yaml")


def test_collect_include_texts(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """Markdown の本文が取り込む先を、取り込み先の Markdown のマーカーもたどって集める（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", body="../docs/A-1.mark.md"))
    (root / "files").mkdir()
    (root / "files" / "prompt.txt").write_text("プロンプト\n", encoding="utf-8")
    (root / "docs" / "parts").mkdir()
    (root / "docs" / "parts" / "a.mark.md").write_text(
        '<!-- include: {"path": "../../files/prompt.txt"} -->\n\n'
        '<!-- include: {"path": "a.mark.md"} -->\n',
        encoding="utf-8",
    )
    bodies = {
        "../docs/A-1.mark.md": (
            '<!-- include: {"path": "../files/prompt.txt"} -->\n\n'
            '<!-- include: {"path": "parts/a.mark.md"} -->\n'
        )
    }
    # 実行
    texts = builder.collect_include_texts(root, bodies)
    # 検証
    assert texts == {
        "files/prompt.txt": "プロンプト\n",
        "docs/parts/a.mark.md": (
            '<!-- include: {"path": "../../files/prompt.txt"} -->\n\n'
            '<!-- include: {"path": "a.mark.md"} -->\n'
        ),
    }


def test_collect_include_texts_when_unavailable(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """無い取り込み先・ワークスペースの外部・返却してよいフォルダの外部は入れない（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", body="../docs/A-1.mark.md"))
    (root.parent / "outside.txt").write_text("外部\n", encoding="utf-8")
    bodies = {
        "../docs/A-1.mark.md": (
            '<!-- include: {"path": "../files/none.txt"} -->\n\n'
            '<!-- include: {"path": "../../outside.txt"} -->\n\n'
            '<!-- include: {"path": "../.mindstella/decisions.yaml"} -->\n'
        )
    }
    # 実行
    texts = builder.collect_include_texts(root, bodies)
    # 検証
    assert texts == {}


def test_export_preview(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    export_preview_dir: Path,
    tmp_path: Path,
) -> None:
    """記録と取ったライブラリとライセンスの表示を持つ HTML を out に書き込み、ワークスペースは触らない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        make_item("A-1", body="../docs/A-1.mark.md"),
        bodies={"A-1.mark.md": "本文 </script>\n"},
    )
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    out = tmp_path / "配る.html"
    fetch, _calls = make_fetch(_export_responses())
    # 実行
    path = builder.export_preview(
        workspace, out=out, built_at=BUILT_AT, preview_dir=export_preview_dir, fetch=fetch, sources=wiring.PREVIEW_SOURCES
    )
    # 検証
    assert path == out
    html = out.read_text(encoding="utf-8")
    data = _read_embedded(html)
    assert data["decisions"] == [
        {**make_item("D-1"), "created": DEFAULT_TIMESTAMP, "updated": DEFAULT_TIMESTAMP}
    ]
    assert data["bodies"] == {"../docs/A-1.mark.md": "本文 </script>\n"}
    assert data["include_texts"] == {}
    assert "src=" not in html
    assert "href=" not in html
    assert builder.LICENSES_OPEN in html
    assert snapshot_tree(root) == before


def test_export_preview_with_embedded_files(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    export_preview_dir: Path,
    tmp_path: Path,
) -> None:
    """`<…>` で囲んだパスとタイトル付きのパスも、囲みとタイトルを残してパスだけを置き換える（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.mark.md"),
        bodies={"A-1.mark.md": '![録画](<../files/a b.mp4>)\n\n![図](../files/shot.png "説明")\n'},
    )
    files = root / "files"
    files.mkdir()
    (files / "a b.mp4").write_bytes(b"mp4")
    (files / "shot.png").write_bytes(b"\x89PNG")
    workspace = store.load_workspace(root)
    out = tmp_path / "配る.html"
    fetch, _calls = make_fetch(_export_responses())
    # 実行
    builder.export_preview(workspace, out=out, built_at=BUILT_AT, preview_dir=export_preview_dir, fetch=fetch, sources=wiring.PREVIEW_SOURCES)
    # 検証
    body = as_dict(_read_embedded(out.read_text(encoding="utf-8"))["bodies"])["../docs/A-1.mark.md"]
    assert body == '![録画](<./配る_files/a b.mp4>)\n\n![図](data:image/png;base64,iVBORw== "説明")\n'
    assert (tmp_path / "配る_files" / "a b.mp4").read_bytes() == b"mp4"


def test_export_preview_when_schema_mismatch(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    export_preview_dir: Path,
    tmp_path: Path,
) -> None:
    """問題があれば取らずに前の out を残す（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", status="完了"))
    workspace = store.load_workspace(root)
    out = tmp_path / "配る.html"
    out.write_text("前の配る\n", encoding="utf-8")
    fetch, calls = make_fetch(make_responses(MARKED_SCRIPTS))
    # 実行・検証
    with pytest.raises(SchemaMismatchError):
        builder.export_preview(
            workspace, out=out, built_at=BUILT_AT, preview_dir=export_preview_dir, fetch=fetch, sources=wiring.PREVIEW_SOURCES
        )
    assert out.read_text(encoding="utf-8") == "前の配る\n"
    assert calls == []


def test_export_preview_when_download_fails(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    export_preview_dir: Path,
    tmp_path: Path,
) -> None:
    """取れなければ前の out を残す（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    workspace = store.load_workspace(root)
    out = tmp_path / "配る.html"
    out.write_text("前の配る\n", encoding="utf-8")
    # 実行・検証
    with pytest.raises(errors.DownloadFailedError):
        builder.export_preview(
            workspace,
            out=out,
            built_at=BUILT_AT,
            preview_dir=export_preview_dir,
            fetch=_failing_fetch, sources=wiring.PREVIEW_SOURCES
        )
    assert out.read_text(encoding="utf-8") == "前の配る\n"


def test_export_preview_when_out_dir_missing(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    export_preview_dir: Path,
    tmp_path: Path,
) -> None:
    """out の親のフォルダが無ければ書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    workspace = store.load_workspace(root)
    out = tmp_path / "無い" / "配る.html"
    fetch, _calls = make_fetch(_export_responses())
    # 実行・検証
    with pytest.raises(WriteFailedError):
        builder.export_preview(
            workspace, out=out, built_at=BUILT_AT, preview_dir=export_preview_dir, fetch=fetch, sources=wiring.PREVIEW_SOURCES
        )
    assert not (tmp_path / "無い").exists()


def test_validate_export_out(tmp_path: Path) -> None:
    """大文字の拡張子も受け、絶対パスにする（正常系）。"""
    # 実行
    result = builder.validate_export_out(tmp_path / "sub" / ".." / "配る.HTML")
    # 検証
    assert result == tmp_path / "配る.HTML"


def test_validate_export_out_when_invalid(tmp_path: Path) -> None:
    """html でない out を弾く（異常系）。"""
    # 実行・検証
    with pytest.raises(errors.ArgumentError, match=r"out.*\.html"):
        builder.validate_export_out(tmp_path / "配る.txt")


def test_fetch_url(local_server: str) -> None:
    """本文を返却する（正常系）。"""
    # 実行
    body = builder.fetch_url(f"{local_server}/a.js")
    # 検証
    assert body == SERVED_BODY


def _closed_url(base: str, closed: str) -> str:
    """待ち受けていないポートの URL を返却する。"""
    return closed


def _missing_url(base: str, closed: str) -> str:
    """404 を返却する URL を返却する。"""
    return f"{base}/missing"


def _no_content_url(base: str, closed: str) -> str:
    """204 を返却する URL を返却する。"""
    return f"{base}/no-content"


@pytest.mark.parametrize(
    ("make_url", "expected_waits"),
    [
        pytest.param(_closed_url, [1.0, 2.0], id="closed_port"),
        pytest.param(_missing_url, [], id="not_found"),
        pytest.param(_no_content_url, [], id="no_content"),
    ],
)
def test_fetch_url_when_unreachable(
    local_server: str,
    closed_url: str,
    waits: list[float],
    make_url: Callable[[str, str], str],
    expected_waits: list[float],
) -> None:
    """届かないか 200 以外なら DownloadFailedError にする。届かないときだけ取り直す（異常系）。"""
    # 準備
    url = make_url(local_server, closed_url)
    # 実行・検証
    with pytest.raises(errors.DownloadFailedError, match=re.escape(url)):
        builder.fetch_url(url)
    # 取り直したときだけ間隔を待つ（閉じたポートは 3 回の要求、404・204 は 1 回）
    assert waits == expected_waits
    path = url.removeprefix(local_server)
    if path != url:
        assert _Handler.requests[path] == 1


@pytest.mark.parametrize(
    ("path", "expected_waits"),
    [
        pytest.param("/flaky-403", [1.0], id="forbidden"),
        pytest.param("/flaky-429", [1.0], id="too_many_requests"),
        pytest.param("/flaky-503", [1.0], id="service_unavailable"),
    ],
)
def test_fetch_url_when_transient_failure(
    local_server: str, waits: list[float], path: str, expected_waits: list[float]
) -> None:
    """一時的な失敗の後に取り直して本文を返却する（正常系）。"""
    # 実行
    body = builder.fetch_url(f"{local_server}{path}")
    # 検証
    assert body == SERVED_BODY
    assert _Handler.requests[path] == 2
    assert waits == expected_waits


def test_fetch_url_when_retries_exhausted(local_server: str, waits: list[float]) -> None:
    """上限まで取れなければ DownloadFailedError にする（異常系）。"""
    # 準備
    url = f"{local_server}/always-403"
    # 実行・検証
    with pytest.raises(errors.DownloadFailedError, match=re.escape(url) + r".*403"):
        builder.fetch_url(url)
    assert _Handler.requests["/always-403"] == 3
    assert waits == [1.0, 2.0]


def test_format_licenses() -> None:
    """ライブラリごとに名前・バージョン・著作権・ライセンス・入手先・本文を並べる（正常系）。"""
    # 準備
    first = builder.LicenseBlock(
        library=make_library(
            "a",
            name="A",
            notice="(c) A",
            license="MIT",
            repository="https://example.com/a",
            tag="v{version}",
        ),
        version="1.2.3",
        source_version="1.2.3",
        license_text="本文 A",
        bundled_text=None,
    )
    second = builder.LicenseBlock(
        library=make_library(
            "b",
            name="B",
            notice="(c) B",
            license="EPL-2.0",
            repository="https://example.com/b",
            tag="{version}",
        ),
        version="0.15.0-develop.f303255",
        source_version="f303255",
        license_text="本文 B",
        bundled_text="束ねた本文",
    )
    # 実行
    text = builder.format_licenses([first, second])
    # 検証
    _assert_in_order(
        text,
        [
            "A 1.2.3",
            "(c) A",
            "License: MIT",
            "Source: https://example.com/a/tree/v1.2.3",
            "本文 A",
            "\n\nB 0.15.0-develop.f303255",
            "(c) B",
            "License: EPL-2.0",
            "Source: https://example.com/b/tree/f303255",
            "本文 B",
            "B が中に持つライブラリ",
            "束ねた本文",
        ],
    )
    assert "A が中に持つライブラリ" not in text


# jsDelivr の npm の mdmark の配布物の URL の頭
MDMARK_CDN = "https://cdn.jsdelivr.net/npm/@shuhei_nishikawa/mdmark"


@pytest.mark.parametrize(
    ("ref", "path", "expected"),
    [
        pytest.param(
            "0.15.0-develop.f303255",
            "index.js",
            f"{MDMARK_CDN}@0.15.0-develop.f303255/dist/index.js",
            id="develop_build",
        ),
        pytest.param("develop", "index.css", f"{MDMARK_CDN}@develop/dist/index.css", id="dist_tag"),
        pytest.param("0.13.0", "map.js", f"{MDMARK_CDN}@0.13.0/dist/map.js", id="release"),
    ],
)
def test_mdmark_dist_url(ref: str, path: str, expected: str) -> None:
    """ref をそのまま URL に入れる（正常系）。"""
    # 実行・検証
    assert builder.mdmark_dist_url(ref, path) == expected


def test_mdmark_package_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """mdmark_ref.py の jsDelivr の基点を差し替えると、その基点の URL になる（正常系）。"""
    # 準備
    monkeypatch.setattr(mdmark_ref, "JSDELIVR_BASE_URL", "http://127.0.0.1:1")
    # 実行
    url = builder.mdmark_dist_url("0.13.0", "index.js")
    # 検証
    assert url == "http://127.0.0.1:1/npm/@shuhei_nishikawa/mdmark@0.13.0/dist/index.js"


def test_load_libraries(tmp_path: Path) -> None:
    """一覧を並びの順に読み込む（正常系）。"""
    # 準備
    scripts: list[Script] = [("b", b"/* b */"), ("a", b"/* a */")]
    write_export_preview_dir(tmp_path, scripts)
    # 実行
    result = builder.load_libraries(preview_dir=tmp_path)
    # 検証
    assert [(row.package, row.version, row.url, row.integrity) for row in result] == [
        ("b", "1.0.0", "https://cdn.jsdelivr.net/npm/b@1.0.0/b.js", integrity_of(b"/* b */")),
        ("a", "1.0.0", "https://cdn.jsdelivr.net/npm/a@1.0.0/a.js", integrity_of(b"/* a */")),
    ]


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(None, id="missing"),
        pytest.param('{"package": "a"}', id="not_list"),
        pytest.param(
            '[{"package": "a", "version": "1.0.0", "url": "https://cdn.jsdelivr.net/npm/a@1.0.0/a.js"}]',
            id="integrity_missing",
        ),
        pytest.param(
            '[{"package": "a", "version": "1.0.0", "url": "https://cdn.jsdelivr.net/npm/a/a.js",'
            ' "integrity": "sha384-AAA"}]',
            id="version_missing",
        ),
    ],
)
def test_load_libraries_when_invalid(tmp_path: Path, content: str | None) -> None:
    """形式の違う一覧（異常系）。"""
    # 準備
    if content is not None:
        (tmp_path / builder.LIBRARIES_FILE).write_text(content, encoding="utf-8")
    # 実行・検証
    with pytest.raises(ValueError, match="描画のライブラリの一覧が読めません"):
        builder.load_libraries(preview_dir=tmp_path)


def test_libraries_match_vendor_libraries() -> None:
    """本物の一覧と VENDOR_LIBRARIES が 1 対 1 で結べる（正常系）。"""
    # 準備
    libraries = builder.VENDOR_LIBRARIES
    # 実行
    scripts = builder.load_libraries()
    syntax = builder.load_syntax_library()
    # 検証
    assert [builder.MDMARK_PACKAGE, *(script.package for script in scripts), syntax.package] == [
        library.package for library in libraries
    ]
    # ライセンスの本文は、取る（license_path）か読み込む（license_file）かのちょうど一方
    assert [
        library.package
        for library in libraries
        if (library.license_path is None) == (library.license_file is None)
    ] == []
    local_files = [
        name
        for library in libraries
        for name in (library.license_file, library.bundled_license_file)
        if name is not None
    ]
    assert [name for name in local_files if not (builder.PREVIEW_DIR / name).is_file()] == []


# 組み立てのテストの描画のライブラリ（2 つのパッケージ）
ASSEMBLE_SCRIPTS: list[Script] = [("a", b"/* a */"), ("b", b"/* b */")]


def _assemble_mdmark_library() -> builder.VendorLibrary:
    """ライセンスをプレビューのフォルダの licenses/m.txt から読み込み、同梱した依存のライセンスを dist/T.txt から取る mdmark を返却する。"""
    return make_library(
        builder.MDMARK_PACKAGE,
        license_path=None,
        license_file="licenses/m.txt",
        bundled_license_path="dist/T.txt",
    )


def _assemble_preview_dir(
    tmp_path: Path, html: str | None = None, scripts: list[Script] = ASSEMBLE_SCRIPTS
) -> Path:
    """組み立てのテストのプレビューのフォルダ（scripts の libraries.json と licenses/m.txt）を返却する。"""
    folder = tmp_path / "preview"
    write_export_preview_dir(folder, scripts, html)
    (folder / "licenses" / "m.txt").write_text("本文 m", encoding="utf-8")
    return folder


def _assemble_responses(scripts: list[Script]) -> dict[str, bytes]:
    """組み立てのテストで取る URL → 中身（mdmark・配布ファイル・ライセンスの本文）を返却する。"""
    responses = make_responses(scripts, mdmark=MODULE, mdmark_ref=MDMARK_VERSION)
    responses[mdmark_url("T.txt", MDMARK_VERSION)] = "束ねた本文 m".encode()
    return responses


def test_font_link() -> None:
    """画面の HTML から、Google Fonts の link 要素を全て除外できる（正常系）。"""
    # 準備
    source = (REPO_ROOT / "frontend/index.html").read_text(encoding="utf-8")
    # 実行
    result = builder.FONT_LINK.sub("", source)
    # 検証
    assert "fonts.googleapis.com" in source
    assert "fonts.g" not in result


def test_assemble_export_html(tmp_path: Path) -> None:
    """最後の </body> の前に mdmark・ライブラリ・記録・ライセンスを差し込む（正常系）。"""
    # 準備
    folder = _assemble_preview_dir(tmp_path, export_html('<script>const s = "</body>";</script>'))
    fetch, _calls = make_fetch(_assemble_responses(ASSEMBLE_SCRIPTS))
    libraries = (_assemble_mdmark_library(), make_library("a"), make_library("b"))
    data = {"bodies": {"../docs/A-1.mark.md": "本文 </script>\n"}}
    # 実行
    html = builder.assemble_export_html(
        data, preview_dir=folder, libraries=libraries, fetch=fetch, mdmark_ref=MDMARK_VERSION
    )
    # 検証
    assert "https://" not in html
    assert "fonts.googleapis.com" not in html
    assert '<script>const s = "</body>";</script>' in html
    assert html.endswith("</body></html>")
    _assert_in_order(
        html,
        [
            '<script>const s = "</body>";</script>',
            ".m{}",
            "/* m */",
            "/* a */",
            "/* b */",
            builder.DATA_OPEN,
            builder.LICENSES_OPEN,
            "</body></html>",
        ],
    )
    assert _read_embedded(html) == data
    licenses = html.split(builder.LICENSES_OPEN, 1)[1].split("</script>", 1)[0]
    _assert_in_order(licenses, ["本文 m", "束ねた本文 m", "本文 a", "本文 b", "React の画面が中に持つライブラリ"])
    assert licenses.rstrip().endswith("React の依存")


@pytest.mark.parametrize(
    ("html", "listed", "fetched", "error", "match"),
    [
        pytest.param(
            "<html><body></html>",
            ASSEMBLE_SCRIPTS,
            ASSEMBLE_SCRIPTS,
            ValueError,
            "</body> がありません",
            id="body_missing",
        ),
        pytest.param(
            None,
            ASSEMBLE_SCRIPTS,
            [("a", b"/* x */"), ("b", b"/* b */")],
            errors.DownloadFailedError,
            re.escape(dist_url("a")),
            id="integrity_mismatch",
        ),
        pytest.param(
            None,
            [("a", b"/* a */"), ("b", b"x </SCRIPT> y")],
            [("a", b"/* a */"), ("b", b"x </SCRIPT> y")],
            ValueError,
            re.escape(dist_url("b")),
            id="closing_tag",
        ),
    ],
)
def test_assemble_export_html_when_invalid(
    tmp_path: Path,
    html: str | None,
    listed: list[Script],
    fetched: list[Script],
    error: type[Exception],
    match: str,
) -> None:
    """ビルド・配布ファイルが違う（異常系）。"""
    # 準備
    # libraries.json の integrity は listed の中身のもの。取る中身は fetched にする
    folder = _assemble_preview_dir(tmp_path, html, listed)
    fetch, _calls = make_fetch(_assemble_responses(fetched))
    libraries = (_assemble_mdmark_library(), make_library("a"), make_library("b"))
    # 実行・検証
    with pytest.raises(error, match=match):
        builder.assemble_export_html(
            {}, preview_dir=folder, libraries=libraries, fetch=fetch, mdmark_ref=MDMARK_VERSION
        )


# 色分けのライブラリのパッケージ（テストの libraries.json の行と、ライセンスの表示に使用するライブラリ）
SYNTAX_PACKAGE = "@highlightjs/cdn-assets"


def _syntax_files() -> dict[str, bytes]:
    """色分けのライブラリのフォルダからのパス → 中身（本体と、対応表の全ての言語定義）を返却する。"""
    names = ["core.min.js", *(f"languages/{name}.min.js" for name in sorted(set(builder.SYNTAX_LANGUAGES.values())))]
    return {name: f"/* {name} */".encode() for name in names}


def _write_syntax_row(folder: Path, files: dict[str, bytes], *, omit: str | None = None) -> None:
    """プレビューのフォルダの libraries.json に、色分けのライブラリの行（omit のパスを除いた files の integrity）を追加する。"""
    path = folder / builder.LIBRARIES_FILE
    rows = as_list(cast("object", json.loads(path.read_text(encoding="utf-8"))))
    rows.append(
        {
            "package": SYNTAX_PACKAGE,
            "version": "1.0.0",
            "url": package_url(SYNTAX_PACKAGE, "es/"),
            "files": {name: integrity_of(content) for name, content in files.items() if name != omit},
        }
    )
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")


def test_used_syntax_languages() -> None:
    """本文と取り込み先のコードブロックの言語を対応表で変えて集める（正常系）。"""
    # 準備
    bodies = {
        "../docs/A-1.mark.md": "```py\nprint(1)\n```\n\n~~~TS:app.ts\nconst a = 1;\n~~~\n\n```mermaid\nflowchart LR\n```\n\n```\nplain\n```\n",
        "../docs/A-2.html": "<pre>```css\na{}\n```</pre>",
    }
    include_texts = {"docs/parts/a.mark.md": "```yml\na: 1\n```\n", "files/b.txt": "```sql\nselect 1;\n```\n"}
    # 実行
    languages = builder.used_syntax_languages(bodies, include_texts)
    # 検証
    assert languages == ["python", "typescript", "yaml"]


def test_load_syntax_library() -> None:
    """同梱の libraries.json の色分けの行を読み込む（正常系）。"""
    # 実行
    syntax = builder.load_syntax_library()
    # 検証
    assert syntax.package == SYNTAX_PACKAGE
    assert set(syntax.files) == set(_syntax_files())


@pytest.mark.parametrize(
    "omit",
    [pytest.param(None, id="row_missing"), pytest.param("languages/python.min.js", id="language_missing")],
)
def test_load_syntax_library_when_invalid(tmp_path: Path, omit: str | None) -> None:
    """形式が違う行は同梱の誤りにする（異常系）。"""
    # 準備
    write_export_preview_dir(tmp_path, MARKED_SCRIPTS)
    if omit is not None:
        _write_syntax_row(tmp_path, _syntax_files(), omit=omit)
    # 実行・検証
    with pytest.raises(ValueError, match="描画のライブラリの一覧が読めません"):
        builder.load_syntax_library(preview_dir=tmp_path)


def _syntax_library(files: dict[str, bytes]) -> builder.SyntaxLibrary:
    """files の integrity を持つ色分けのライブラリの行を作る。"""
    return builder.SyntaxLibrary(
        package=SYNTAX_PACKAGE,
        version="1.0.0",
        url=package_url(SYNTAX_PACKAGE, "es/"),
        files={name: integrity_of(content) for name, content in files.items()},
    )


def _syntax_responses(files: dict[str, bytes]) -> dict[str, bytes]:
    """色分けのライブラリの URL → 中身を返却する。"""
    return {package_url(SYNTAX_PACKAGE, f"es/{name}"): content for name, content in files.items()}


def _import_map_of(html: str) -> dict[str, str]:
    """HTML の import map の imports を返却する。"""
    text = html.split('<script type="importmap">', 1)[1].split("</script>", 1)[0]
    return cast("dict[str, str]", as_dict(cast("object", json.loads(text)))["imports"])


def test_build_syntax_import_map() -> None:
    """本体と言語定義を data: の URL に割り当てる（正常系）。"""
    # 準備
    files = _syntax_files()
    fetch, _calls = make_fetch(_syntax_responses(files))
    # 実行
    html = builder.build_syntax_import_map(["python", "yaml"], _syntax_library(files), fetch=fetch)
    # 検証
    imports = _import_map_of(html)
    assert sorted(imports) == [
        "./highlightjs/core.min.js",
        "./highlightjs/languages/python.min.js",
        "./highlightjs/languages/yaml.min.js",
    ]
    assert imports["./highlightjs/core.min.js"] == "data:text/javascript;base64,LyogY29yZS5taW4uanMgKi8="
    assert html.startswith('<script type="importmap">')
    assert html.endswith("</script>")


def test_build_syntax_import_map_when_integrity_mismatch() -> None:
    """integrity が合わなければ書き出さない（異常系）。"""
    # 準備
    files = _syntax_files()
    responses = _syntax_responses(files)
    responses[package_url(SYNTAX_PACKAGE, "es/languages/python.min.js")] = b"/* other */"
    fetch, _calls = make_fetch(responses)
    # 実行・検証
    with pytest.raises(errors.DownloadFailedError, match=r"python\.min\.js"):
        builder.build_syntax_import_map(["python"], _syntax_library(files), fetch=fetch)


@pytest.mark.parametrize(
    ("languages", "embedded"),
    [pytest.param(["python"], True, id="with_code_block"), pytest.param([], False, id="without_code_block")],
)
def test_assemble_export_html_when_syntax(tmp_path: Path, languages: list[str], *, embedded: bool) -> None:
    """色分けする言語があれば import map と highlight.js のライセンスを加え、無ければ加えない（正常系）。"""
    # 準備
    folder = _assemble_preview_dir(tmp_path, export_html())
    files = _syntax_files()
    _write_syntax_row(folder, files)
    responses = {**_assemble_responses(ASSEMBLE_SCRIPTS), **_syntax_responses(files)}
    responses[license_url(SYNTAX_PACKAGE)] = "BSD-3-Clause の本文".encode()
    fetch, calls = make_fetch(responses)
    libraries = (
        _assemble_mdmark_library(),
        make_library("a"),
        make_library("b"),
        make_library(SYNTAX_PACKAGE, name="highlight.js"),
    )
    # 実行
    html = builder.assemble_export_html(
        {"bodies": {}},
        preview_dir=folder,
        libraries=libraries,
        fetch=fetch,
        mdmark_ref=MDMARK_VERSION,
        syntax_languages=languages,
    )
    # 検証
    licenses = html.split(builder.LICENSES_OPEN, 1)[1].split("</script>", 1)[0]
    assert ('<script type="importmap">' in html) is embedded
    assert ("highlight.js" in licenses) is embedded
    assert any(SYNTAX_PACKAGE in url for url in calls) is embedded


def test_assemble_export_html_when_syntax_order(tmp_path: Path) -> None:
    """import map を最初の <script より前に 1 つだけ差し込み、python の本体と言語定義のみを割り当てる（正常系）。"""
    # 準備
    folder = _assemble_preview_dir(tmp_path, export_html())
    files = _syntax_files()
    _write_syntax_row(folder, files)
    responses = {**_assemble_responses(ASSEMBLE_SCRIPTS), **_syntax_responses(files)}
    responses[license_url(SYNTAX_PACKAGE)] = "BSD-3-Clause の本文".encode()
    fetch, _calls = make_fetch(responses)
    libraries = (
        _assemble_mdmark_library(),
        make_library("a"),
        make_library("b"),
        make_library(SYNTAX_PACKAGE, name="highlight.js"),
    )
    # 実行
    html = builder.assemble_export_html(
        {"bodies": {}},
        preview_dir=folder,
        libraries=libraries,
        fetch=fetch,
        mdmark_ref=MDMARK_VERSION,
        syntax_languages=["python"],
    )
    # 検証
    assert html.count('<script type="importmap">') == 1
    assert html.index('<script type="importmap">') == html.index("<script")
    assert sorted(_import_map_of(html)) == ["./highlightjs/core.min.js", "./highlightjs/languages/python.min.js"]
    assert all(value.startswith("data:text/javascript;base64,") for value in _import_map_of(html).values())


def test_export_preview_when_source_ref(
    make_workspace: MakeWorkspace, make_item: MakeItem, export_preview_dir: Path, tmp_path: Path
) -> None:
    """mdmark のライセンスの入手先が develop ビルドの `g` を除いた短縮 SHA を指す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    workspace = store.load_workspace(root)
    out = tmp_path / "配る.html"
    ref = "0.15.0-develop.g1bfec6d"
    responses = make_responses(MARKED_SCRIPTS, mdmark=MDMARK, mdmark_ref=ref)
    responses[mdmark_url("THIRD_PARTY_LICENSES.txt", ref)] = "束ねた本文".encode()
    fetch, _calls = make_fetch(responses)
    # 実行
    builder.export_preview(
        workspace, out=out, built_at=BUILT_AT, preview_dir=export_preview_dir, fetch=fetch, resolve=lambda _v: ref, sources=wiring.PREVIEW_SOURCES
    )
    # 検証
    html = out.read_text(encoding="utf-8")
    assert "Source: https://github.com/shuhei1101/mdmark/tree/1bfec6d" in html

