"""export（配る書き出し）の結合テスト。

正常系と、書き出す前に jsDelivr から取る異常系は、実際の jsDelivr へ HTTPS で届く環境で動かす。
"""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING, cast, override

import yaml

from json_values import as_dict, as_dicts, as_str
from workspace_fixtures import DEFAULT_TIMESTAMP, RECORD_DIR, free_port

from .http_helpers import http_request
from .mdmark_ref_helpers import FAKE_DEVELOP_VERSION, fake_npm_registry

if TYPE_CHECKING:
    from collections.abc import Callable

    from .fixture_types import (
        CallTool,
        MakeItem,
        MakeWorkspace,
        SnapshotTree,
        StartMdmarkRefServer,
        StartServer,
    )

# このファイルを基準にしたリポジトリの直下（tests/integration/server の 3 つ上）
REPO_ROOT_PARENT_DEPTH = 3
PREVIEW_DIR = (
    Path(__file__).resolve().parents[REPO_ROOT_PARENT_DEPTH]
    / "plugins"
    / "mindstella"
    / "skills"
    / "mindmap"
    / "preview"
)

# 書き出し用のビルドと、描画のライブラリの一覧
EXPORT_HTML_PATH = PREVIEW_DIR / "export" / "index.html"
LIBRARIES_PATH = PREVIEW_DIR / "libraries.json"

# 埋め込み先・ライセンスの表示の要素の開きタグ
DATA_ELEMENT_OPEN = '<script type="application/json" id="mindmap-data">'
LICENSES_ELEMENT_OPEN = '<script type="text/plain" id="mindmap-licenses">'
MDMARK_ELEMENT_OPEN = '<script type="text/plain" id="mindmap-mdmark">'
MDMARK_CSS_ELEMENT_OPEN = '<style id="mindmap-mdmark-css">'

# 配る書き出しが中身を持つ mdmark の部品の名前
MDMARK_PARTS = ("map", "view", "comments")

# 配る書き出しが書き出し用のビルドに追加する `</script>` を持つ要素の数（mdmark の JavaScript・部品の 3 つ・描画のライブラリの 3 つ・記録・ライセンスの表示）
EXPORT_ADDED_ELEMENTS = 9

# 色分けする言語を持つ本文を書き出すときに追加する import map の要素の数
IMPORT_MAP_ELEMENTS = 1

# 書き出した HTML の import map の要素の開きタグ
IMPORT_MAP_OPEN = '<script type="importmap">'

# 言語 python のコードブロックを持つ本文
PYTHON_CODE_BLOCK = "```python\nprint(1)\n```\n"

# 書き出しが配布ファイルを取る jsDelivr の基点（本物）
JSDELIVR_BASE_URL = "https://cdn.jsdelivr.net"

# 偽の npm registry が返却する develop のバージョンから g を除いた短縮 SHA の GitHub の tree
FAKE_DEVELOP_SOURCE = "Source: https://github.com/shuhei1101/mdmark/tree/1bfec6d"

# ライセンスの表示の、React の画面が中に持つライブラリの見出しと、その中にあるライブラリの例
FRONTEND_LICENSES_HEADING = "React の画面が中に持つライブラリ"
FRONTEND_LICENSE_EXAMPLE = "## react - "


# 資料の本文（要素を閉じる文字列を含む）
BODY_WITH_SCRIPT_TAG = "本文に </script> を含む\n"

# HTML で書き込んだ資料の本文（`<style>` と `<script>` と段落を持つ。`</script>` で埋め込みの要素を閉じない）
HTML_BODY = (
    "<style>p { color: red; }</style>\n"
    "<script>window.opened = true;</script>\n"
    "<p>一覧の画面</p>\n"
)



def _refusing_proxy_env() -> dict[str, str]:
    """jsDelivr に届かないようにする環境変数を返却する（空きを確認して閉じたポート＝接続をすぐ拒否する宛先のプロキシを通す）。"""
    proxy = f"http://127.0.0.1:{free_port()}"
    return {"HTTPS_PROXY": proxy, "https_proxy": proxy}

# 中に持つライブラリごとの、表示に出るライセンスの名前と著作権の表示（libraries.json のパッケージ名 → 表示）
EXPECTED_LICENSES = {
    "marked": ("marked", "MIT", "Copyright (c) 2018+, MarkedJS"),
    "mermaid": ("mermaid", "MIT", "Copyright (c) 2014 - 2022 Knut Sveidqvist"),
    "diff": ("jsdiff", "BSD-3-Clause", "Copyright (c) 2009-2015, Kevin Decker"),
    "@highlightjs/cdn-assets": ("highlight.js", "BSD-3-Clause", "Copyright (c) 2006, Ivan Sagalaev"),
}

# 書き換えのまとまりを 1 つ持つ `changes.yaml`
COMMITTED_CHANGES = (
    "last_seq: 0\nsets:\n- id: V-1\n  at: '2026-10-01T00:00:00+00:00'\n  summary: 足す\n"
    "  until_seq: 0\n  added: [D-1]\n  changed: []\npending:\n  added: []\n  changed: []\n"
)

# mdmark の表示に出るライセンスの名前と著作権の表示
EXPECTED_MDMARK_LICENSE = ("mdmark", "MIT", "Copyright (c) 2026 shuhei1101")

# mdmark の配布物が中に同梱した依存のライセンスの本文の先頭の行（`THIRD_PARTY_LICENSES.txt` の最初の依存）
MDMARK_BUNDLED_LICENSES_HEAD = "dayjs 1.11.23 (MIT)"


class _ExternalReferences(HTMLParser):
    """script・img の src と link の href のうち、`data:` 以外を指すものを持つ要素を集める。"""

    def __init__(self) -> None:
        """集めた要素のタグ名と属性の並びと、import map の要素の数を空で持つ。"""
        super().__init__()
        self.found: list[tuple[str, dict[str, str | None]]] = []
        self.import_maps = 0

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """外部のファイルや URL を指す属性を持つ要素と、import map の要素を記録する（ファビコンの `data:image/svg+xml` は外を指さない）。"""
        values = dict(attrs)
        if tag == "script" and values.get("type") == "importmap":
            self.import_maps += 1
        reference = values.get("src") if tag in ("script", "img") else values.get("href") if tag == "link" else None
        if reference is not None and not reference.startswith("data:"):
            self.found.append((tag, values))


def _stamped(item: dict[str, object]) -> dict[str, object]:
    """項目に、history.yaml の行の作成日時・更新日時（make_workspace の既定の日時）を合わせた構造を返却する。"""
    return {**item, "created": DEFAULT_TIMESTAMP, "updated": DEFAULT_TIMESTAMP}



def _read_element(html: str, open_tag: str) -> str:
    """HTML の指定した script 要素の中身を返却する。"""
    return html.split(open_tag, 1)[1].split("</script>", 1)[0]


def _library_versions() -> dict[str, str]:
    """描画のライブラリの一覧から、パッケージ名 → バージョンを読み込む。"""
    rows = as_dicts(cast("object", json.loads(LIBRARIES_PATH.read_text(encoding="utf-8"))))
    return {as_str(row["package"]): as_str(row["version"]) for row in rows}


def _build_closes() -> int:
    """書き出し用のビルドの中の `</script>` の数を返却する。"""
    return EXPORT_HTML_PATH.read_text(encoding="utf-8").count("</script>")


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_mdmark_ref_server: StartMdmarkRefServer,
    snapshot_tree: SnapshotTree,
    tmp_path: Path,
    valid_settings: dict[str, object],
) -> None:
    """記録・画面・描画のライブラリ・色分け・ライセンスの表示を中に持つ 1 枚の HTML を `out` へ書き出す（正常系）。"""
    # 準備
    registry = fake_npm_registry()
    registry.start()
    root = make_workspace(
        make_item("D-1"),
        make_item("T-1"),
        make_item("R-1"),
        make_item("A-1"),
        make_item("G-1"),
        make_item("N-1"),
        make_item("L-1"),
        bodies={"A-1.mark.md": BODY_WITH_SCRIPT_TAG + PYTHON_CODE_BLOCK},
        raw_files={"changes.yaml": COMMITTED_CHANGES},
    )
    before = snapshot_tree(root)
    out = tmp_path / "配る.html"
    # 実行
    try:
        # 書き出しは解決した版の配布ファイルを jsDelivr から取るため、jsDelivr の基点は本物のままにする
        server = start_mdmark_ref_server(registry.base_url, JSDELIVR_BASE_URL)
        result = server.call("export", workspace=str(root), out=str(out))
    finally:
        registry.stop()
    # 検証
    assert result.is_error is False, result.text
    assert result.data == {"path": str(out)}
    html = out.read_text(encoding="utf-8")
    data = as_dict(cast("object", json.loads(_read_element(html, DATA_ELEMENT_OPEN))))
    assert data["settings"] == valid_settings
    assert data["decisions"] == [_stamped(make_item("D-1"))]
    assert data["tasks"] == [_stamped(make_item("T-1"))]
    assert data["research"] == [_stamped(make_item("R-1"))]
    assert data["docs"] == [_stamped(make_item("A-1"))]
    assert data["terms"] == [_stamped(make_item("G-1"))]
    assert data["notes"] == [_stamped(make_item("N-1"))]
    assert data["logs"] == [_stamped(make_item("L-1"))]
    assert data["bodies"] == {"../docs/A-1.mark.md": BODY_WITH_SCRIPT_TAG + PYTHON_CODE_BLOCK}
    assert [entry["id"] for entry in as_dicts(as_dict(data["changes"])["sets"])] == ["V-1"]
    # script・link・img が外部のファイルや URL を指さない
    references = _ExternalReferences()
    references.feed(html)
    assert references.found == []
    # ファビコンの link は data:image/svg+xml を指す
    assert re.search(r'<link rel="icon" type="image/svg\+xml" href="data:image/svg\+xml,', html) is not None
    # import map は 1 つで、highlight.js の本体と python の言語定義のみを data: の URL に割り当てる
    assert references.import_maps == 1
    imports = as_dict(as_dict(cast("object", json.loads(_read_element(html, IMPORT_MAP_OPEN))))["imports"])
    assert sorted(imports) == ["./highlightjs/core.min.js", "./highlightjs/languages/python.min.js"]
    assert [value for value in imports.values() if not str(value).startswith("data:text/javascript")] == []
    # 本文の </script> で要素が閉じていない（書き出し用のビルドの閉じタグの数に、追加した要素の 10 個を追加した数）
    assert html.count("</script>") == _build_closes() + EXPORT_ADDED_ELEMENTS + IMPORT_MAP_ELEMENTS
    # mdmark の JavaScript と部品の要素が中身を持つ
    assert _read_element(html, MDMARK_ELEMENT_OPEN) != ""
    for part in MDMARK_PARTS:
        assert _read_element(html, f'<script type="text/plain" id="mindmap-mdmark-{part}">') != ""
    # mdmark の CSS が id を持つ `<style>` の中身になる
    assert html.split(MDMARK_CSS_ELEMENT_OPEN, 1)[1].split("</style>", 1)[0] != ""
    # ライセンスの表示に、ライブラリごとの名前・バージョン・著作権の表示・ライセンスの名前がある
    licenses = _read_element(html, LICENSES_ELEMENT_OPEN)
    versions = _library_versions()
    for package, (name, license_name, notice) in EXPECTED_LICENSES.items():
        assert f"{name} {versions[package]}" in licenses
        assert notice in licenses
        assert f"License: {license_name}" in licenses
    # mdmark は、名前・バージョン・著作権の表示・ライセンスの名前と、配布物が中に同梱した依存のライセンスの本文を持つ
    _, mdmark_license, mdmark_notice = EXPECTED_MDMARK_LICENSE
    # 設定のバージョンが無いワークスペースは dist-tags.develop のバージョンを書き出し、入手先は g を除いた短縮 SHA の tree を指す
    assert f"mdmark {FAKE_DEVELOP_VERSION}\n" in licenses, licenses[:500]
    assert FAKE_DEVELOP_SOURCE in licenses
    assert mdmark_notice in licenses
    assert f"License: {mdmark_license}" in licenses
    assert MDMARK_BUNDLED_LICENSES_HEAD in licenses
    # React の画面が中に同梱したライブラリのライセンスが、見出しの後に続く
    assert FRONTEND_LICENSES_HEADING in licenses
    assert FRONTEND_LICENSE_EXAMPLE in licenses.split(FRONTEND_LICENSES_HEADING, 1)[1]
    # ワークスペースは書き換えない
    assert snapshot_tree(root) == before


def test_normal_when_html_body(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    serve_preview: Callable[[Path], str],
    tmp_path: Path,
) -> None:
    """HTML の本文も、原文と行のマーカーを追加したものを埋め込みのデータに入れる（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.html"), bodies={"A-1.html": HTML_BODY}
    )
    out = tmp_path / "配る.html"
    # 実行
    result = call_tool("export", workspace=str(root), out=str(out))
    # 検証
    assert result.is_error is False, result.text
    html = out.read_text(encoding="utf-8")
    data = as_dict(cast("object", json.loads(_read_element(html, DATA_ELEMENT_OPEN))))
    assert as_dict(data["bodies"])["../docs/A-1.html"] == HTML_BODY
    # 『記録の取得』と同じ行のマーカーつきの本文を持つ
    records = http_request(serve_preview(root), "/api/records").json()
    assert as_dict(data["marked_bodies"])["../docs/A-1.html"] == as_dict(records["marked_bodies"])["../docs/A-1.html"]
    # 本文の `</script>` で埋め込みの要素が閉じていない
    assert html.count("</script>") == _build_closes() + EXPORT_ADDED_ELEMENTS
    # 色分けの対象のコードブロックが無いため、import map が無い
    references = _ExternalReferences()
    references.feed(html)
    assert references.import_maps == 0


def test_normal_when_includes_embedded(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    tmp_path: Path,
) -> None:
    """本文の取り込みのマーカーが指すファイルを入れ子まで `include_texts` に入れ、ワークスペースの外部と取得できないファイルは入れない（正常系）。"""
    # 準備
    doc_body = (
        "# 資料\n\n"
        '<!-- include: {"path": "../files/prompt.txt"} -->\n\n'
        '<!-- include: {"path": "parts/overview.mark.md"} -->\n\n'
        '<!-- include: {"path": "../../outside.txt"} -->\n\n'
        '<!-- include: {"path": "../files/missing.txt"} -->\n'
    )
    overview = '## 概要\n\n<!-- include: {"path": "../../files/note.txt"} -->\n'
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.mark.md"),
        make_item("D-1", body="../docs/D-1.mark.md"),
        bodies={
            "A-1.mark.md": doc_body,
            "D-1.mark.md": '<!-- include: {"path": "../files/note.txt"} -->\n',
        },
    )
    (root / "files").mkdir()
    (root / "files" / "prompt.txt").write_text("プロンプトの本文\n", encoding="utf-8")
    (root / "files" / "note.txt").write_text("メモの本文\n", encoding="utf-8")
    (root / "docs" / "parts").mkdir()
    (root / "docs" / "parts" / "overview.mark.md").write_text(overview, encoding="utf-8")
    (tmp_path / "outside.txt").write_text("外部の本文\n", encoding="utf-8")
    out = tmp_path / "配る.html"
    # 実行
    result = call_tool("export", workspace=str(root), out=str(out))
    # 検証
    assert result.is_error is False, result.text
    data = as_dict(cast("object", json.loads(_read_element(out.read_text(encoding="utf-8"), DATA_ELEMENT_OPEN))))
    assert data["include_texts"] == {
        "files/prompt.txt": "プロンプトの本文\n",
        "files/note.txt": "メモの本文\n",
        "docs/parts/overview.mark.md": overview,
    }
    for kind in ("decisions", "tasks", "research", "docs", "terms", "notes", "logs"):
        assert all("file_path" not in item for item in as_dicts(data.get(kind, [])))


def test_normal_when_media_embedded(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    tmp_path: Path,
) -> None:
    """画像は埋め込みの記録に data: URL で入れ、動画・音声は out の隣の `{名前}_files/` へコピーする（正常系）。"""
    # 準備
    body = "![動画](../files/clip.mp4)\n\n![画面](../files/shot.png)\n\n![構成図](../files/shape.svg)\n"
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": body})
    files = root / "files"
    files.mkdir()
    (files / "clip.mp4").write_bytes(b"\x00\x01clip")
    (files / "shot.png").write_bytes(b"\x89PNG")
    (files / "shape.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"/>', encoding="utf-8")
    out_dir = tmp_path / "out"
    media_dir = out_dir / "配る_files"
    media_dir.mkdir(parents=True)
    (media_dir / "old.mp3").write_bytes(b"old")
    out = out_dir / "配る.html"
    body_file = root / "docs" / "A-1.mark.md"
    before = body_file.read_bytes()
    # 実行
    result = call_tool("export", workspace=str(root), out=str(out))
    # 検証
    assert result.is_error is False, result.text
    assert (media_dir / "clip.mp4").read_bytes() == (files / "clip.mp4").read_bytes()
    assert (media_dir / "old.mp3").read_bytes() == b"old"
    assert not (media_dir / "shot.png").exists()
    assert not (media_dir / "shape.svg").exists()
    data = as_dict(cast("object", json.loads(_read_element(out.read_text(encoding="utf-8"), DATA_ELEMENT_OPEN))))
    exported = as_str(as_dict(data["bodies"])["../docs/A-1.mark.md"])
    assert "](./配る_files/clip.mp4)" in exported
    assert "](data:image/png;base64," in exported
    assert "](data:image/svg+xml;base64," in exported
    assert "../files/" not in exported
    assert body_file.read_bytes() == before


def test_error_when_embedded_file_missing(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    tmp_path: Path,
) -> None:
    """本文が指すファイルが無いと、前に書き出した out を残して終わる（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    out = tmp_path / "配る.html"
    assert call_tool("export", workspace=str(root), out=str(out)).is_error is False
    before = out.read_bytes()
    (root / "docs" / "A-1.mark.md").write_text("![動画](../files/missing.mp4)\n", encoding="utf-8")
    # 実行
    result = call_tool("export", workspace=str(root), out=str(out))
    # 検証
    assert result.is_error is True
    assert "A-1" in result.text
    assert "../files/missing.mp4" in result.text
    assert out.read_bytes() == before
    assert not (tmp_path / "配る_files").exists()


def test_error_when_out_not_html(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
    tmp_path: Path,
) -> None:
    """書き出す先が .html で終わらないと、何も書き込まずに終わる（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    before = snapshot_tree(root)
    out = tmp_path / "配る.txt"
    # 実行
    result = call_tool("export", workspace=str(root), out=str(out))
    # 検証
    assert result.is_error is True
    assert "out" in result.text
    assert not out.exists()
    assert snapshot_tree(root) == before


def test_error_when_workspace_not_found(tmp_path: Path, call_tool: CallTool) -> None:
    """config.yaml が無いフォルダを指すと何も書き込まずに終わる（異常系）。"""
    # 準備
    root = tmp_path / "empty"
    root.mkdir()
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    out = out_dir / "配る.html"
    # 実行
    result = call_tool("export", workspace=str(root), out=str(out))
    # 検証
    assert result.is_error is True
    assert str(root) in result.text
    assert not out.exists()


def test_error_when_schema_mismatch(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    tmp_path: Path,
) -> None:
    """手で崩した YAML があると、前に書き出した `out` のファイルを残して終わる（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    out = tmp_path / "配る.html"
    assert call_tool("export", workspace=str(root), out=str(out)).is_error is False
    before = out.read_bytes()
    (root / RECORD_DIR / "decisions.yaml").write_text(
        yaml.safe_dump({"items": [make_item("D-1", status="完了")]}, allow_unicode=True),
        encoding="utf-8",
    )
    # 実行
    result = call_tool("export", workspace=str(root), out=str(out))
    # 検証
    assert result.is_error is True
    assert "decisions.yaml: items[0].status:" in result.text
    assert out.read_bytes() == before


def test_error_when_out_dir_missing(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    tmp_path: Path,
) -> None:
    """`out` の親のフォルダが無いと、フォルダを作らずに終わる（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    out = tmp_path / "無い" / "配る.html"
    # 実行
    result = call_tool("export", workspace=str(root), out=str(out))
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: ")
    assert str(out) in result.text
    assert "Traceback" not in result.text
    assert not (tmp_path / "無い").exists()


def test_error_when_download_fails(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    start_server: StartServer,
    tmp_path: Path,
) -> None:
    """jsDelivr に届かないと、何も書き込まずに終わる（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    out = tmp_path / "配る.html"
    assert call_tool("export", workspace=str(root), out=str(out)).is_error is False
    before = out.read_bytes()
    # 接続をすぐ拒否する宛先のプロキシを通すため、環境変数を追加したサーバーを起動する
    offline_server = start_server(extra_env=_refusing_proxy_env())
    # 実行
    result = offline_server.call("export", workspace=str(root), out=str(out))
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: ")
    assert "https://cdn.jsdelivr.net/" in result.text
    assert "Traceback" not in result.text
    assert out.read_bytes() == before
