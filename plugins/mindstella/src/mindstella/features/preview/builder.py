"""ワークスペースの記録を 1 つの JSON にまとめ、書き出し用のビルドに差し込んで配る書き出しを書き込む。"""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import random
import re
import shutil
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, cast
from urllib.parse import unquote

from mindstella.features.checks.checker import (
    IMAGE_PATH,
    embedded_paths,
    include_marker_paths,
    is_markdown_path,
    resolve_include,
)
from mindstella.features.favorites import load_favorites
from mindstella.features.history.history import load_changes, load_item_history, merge_item_history
from mindstella.features.history.read_point import load_turn_point
from mindstella.features.records.graph import list_ready
from mindstella.features.records.presets import preset_counts
from mindstella.integrations.mdmark import mdmark_ref
from mindstella.integrations.mdmark.mdmark_ref import (
    MDMARK_LATEST,
    MDMARK_NPM_PACKAGE,
    is_ref_settled,
    is_supported_tag,
    resolve_ref,
    resolve_ref_for_export,
    source_ref,
)
from mindstella.shared import store, wait_limits
from mindstella.shared.errors import (
    ArgumentError,
    DownloadFailedError,
    EmbeddedFileMissingError,
    WriteFailedError,
)
from mindstella.shared.files_serve import FILES_DIR, resolve_file
from mindstella.shared.html_body import mark_lines
from mindstella.shared.kinds import KINDS, RECORD_DIR, SETTINGS_FILE, workspace_path
from mindstella.shared.plugin_paths import PLUGIN_ROOT
from mindstella.shared.store import NowFn, Workspace, now_utc

if TYPE_CHECKING:
    from http.client import HTTPResponse

    from mindstella.features.preview.types import PreviewSources
    from mindstella.shared.record_types import Settings

# 本文の画像の記法がワークスペースの files/ を指すときの頭
_EMBEDDED_FILE_PREFIX = "../files/"

# 配る書き出しで HTML に埋める画像の拡張子と data: URL の MIME（ここに無い拡張子は動画・音声としてコピーする）
EMBED_IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}

# プレビューのビルドの出力のフォルダ
PREVIEW_DIR = PLUGIN_ROOT / "preview"

# プレビューのフォルダからの相対パス。React の画面の JS・CSS を中に持つ 1 枚の HTML
EXPORT_HTML_FILE = "export/index.html"

# プレビューのフォルダからの相対パス。描画のライブラリごとの package・version・url・integrity・global を並べた JSON の配列
LIBRARIES_FILE = "libraries.json"

# プレビューのフォルダからの相対パス。書き出し用のビルドのときに生成し、ライセンスの表示の最後に続ける
FRONTEND_LICENSES_FILE = "export/licenses.md"

# 配る書き出しに配置する、記録の JSON を中身に持つ要素の開きタグ（閉じタグは `</script>`）
DATA_OPEN = '<script type="application/json" id="mindmap-data">'

# 書き出し用のビルドの HTML から除外する、Google Fonts の `<link>`
FONT_LINK = re.compile(r"<link[^>]*fonts\.(?:googleapis|gstatic)\.com[^>]*>\s*")

# 書き出し用のビルドの HTML の最後のこのタグの前に差し込む（ビルドの JavaScript が文字列の `</body>` を持つため最後のものを使用する）
BODY_CLOSE = "</body>"

# 差し込む要素を閉じるタグ
_CLOSE_TAG = "</script>"
_STYLE_CLOSE_TAG = "</style>"

# 1 つの URL への要求の回数の上限（1 回目 + 取り直し）
FETCH_ATTEMPTS = 3

# 取り直しの間隔の上限の基準（秒）。n 回目の後は 0〜基準 × 2^(n-1) 秒の乱数
FETCH_BACKOFF_BASE_SEC = 1.0

# 応答の Retry-After に従って待つ秒数の上限
FETCH_RETRY_AFTER_MAX_SEC = 10.0

# 取り直す HTTP の状態コード（ほかに 5xx も取り直す）
_FETCH_RETRY_STATUSES = frozenset({HTTPStatus.FORBIDDEN, HTTPStatus.REQUEST_TIMEOUT, HTTPStatus.TOO_MANY_REQUESTS})

# サーバーのエラー（5xx）の範囲の上端（この値は含まない）
_SERVER_ERROR_STATUS_END = 600

# jsDelivr の、バージョンを固定したパッケージの中のファイルの URL の形式（mdmark の配布物とライセンスの本文を取るのに使用する）
CDN_PACKAGE_URL = "https://cdn.jsdelivr.net/npm/{package}@{version}/{path}"

# 配る書き出しに配置する、ライセンスの表示を中身に持つ要素の開きタグ（画面には出ない）
LICENSES_OPEN = '<script type="text/plain" id="mindmap-licenses">'

# 配る書き出しに配置する、mdmark の JavaScript を中身に持つ要素の開きタグ（閉じタグは `</script>`）。画面の JavaScript が中身から Blob の URL を作って `import()` する
_MDMARK_OPEN = '<script type="text/plain" id="mindmap-mdmark">'

# 配る書き出しに配置する、mdmark の CSS を中身に持つ要素の開きタグ（閉じタグは `</style>`）。画面の JavaScript が資料の HTML のエクスポートでこの中身を使用する
_MDMARK_CSS_OPEN = '<style id="mindmap-mdmark-css">'

# コードブロックの情報文字列の最初の単語（小文字）から highlight.js の言語名への対応（mdmark の commit d5105cc9 の
# src/code-block/code-block.syntax.ts の SYNTAX_LANGUAGES の複製。mdmark が言語を追加した場合は再度複製し、言語定義の integrity を LIBRARIES_FILE に追加する）
SYNTAX_LANGUAGES = {
    "typescript": "typescript",
    "ts": "typescript",
    "tsx": "typescript",
    "javascript": "javascript",
    "js": "javascript",
    "jsx": "javascript",
    "mjs": "javascript",
    "cjs": "javascript",
    "json": "json",
    "yaml": "yaml",
    "yml": "yaml",
    "python": "python",
    "py": "python",
    "bash": "bash",
    "sh": "bash",
    "shell": "bash",
    "zsh": "bash",
    "html": "xml",
    "xml": "xml",
    "css": "css",
    "markdown": "markdown",
    "md": "markdown",
    "sql": "sql",
    "dockerfile": "dockerfile",
    "docker": "dockerfile",
    "diff": "diff",
    "patch": "diff",
}

# Markdown のコードブロックの開始行の情報文字列を取り出す正規表現
FENCE_OPEN = re.compile(r"^ {0,3}(?:`{3,}|~{3,})[ \t]*([^\s`]*)", re.MULTILINE)

# 配る書き出しの import map のキーの頭（画面が config.syntax.url に指定する値と同じ）
SYNTAX_EXPORT_URL = "./highlightjs/"

# 色分けのライブラリの本体のファイル（LIBRARIES_FILE の files のキー）
_SYNTAX_CORE_FILE = "core.min.js"

# `CDN_PACKAGE_URL` の `package` に入れる mdmark の npm のパッケージ名
MDMARK_PACKAGE = MDMARK_NPM_PACKAGE

# `dist/index.js` が隣から `import()` する部品の配布ファイル
MDMARK_PART_FILES = ("map.js", "view.js", "comments.js")

# 配る書き出しに配置する、mdmark の部品を中身に持つ要素の開きタグ（`{name}` に部品の名前）
_MDMARK_PART_OPEN = '<script type="text/plain" id="mindmap-mdmark-{name}">'

# 差し込む中身が、script 要素を閉じる・開くタグを含むかを確認する文字列（小文字で比べる）
_SCRIPT_TAGS = ("</script", "<script")

# 差し込む CSS が、style 要素を閉じるタグを含むかを確認する文字列（小文字で比べる）
_STYLE_TAGS = ("</style",)


@dataclass(frozen=True, slots=True, kw_only=True)
class VendorLibrary:
    """描画のライブラリ 1 つの、ライセンスの表示に使用する値。"""

    # mdmark と libraries.json の package に結ぶ npm のパッケージ名
    package: str
    # 表示する名前
    name: str
    # 著作権の表示
    notice: str
    # 配るときのライセンスの名前（選べるライセンスを持つときは選んだもの）
    license: str
    # パッケージの中のライセンスの本文のファイル。取らずに `license_file` から読み込むライブラリは None
    license_path: str | None
    # ライセンスの本文を取らずに読み込む、プレビューのフォルダからの相対パス。`license_path` が None のライブラリだけが持つ
    license_file: str | None
    # 配布物が中に同梱した依存のライセンスを並べた、パッケージの中のファイル（取る）。`bundled_license_file` と両方は持たない。無ければ None
    bundled_license_path: str | None
    # 配布ファイルが中に同梱した依存のライセンスを並べたファイル（プレビューのフォルダからの相対パス）。無ければ None
    bundled_license_file: str | None
    # ソースコードのリポジトリの URL
    repository: str
    # バージョンのタグの形式（`{version}` に `LicenseBlock.source_version` を入れる）
    tag: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ExternalScript:
    """libraries.json の描画のライブラリ 1 つ。"""

    url: str
    # `sha384-{Base64}`
    integrity: str
    package: str
    version: str


@dataclass(frozen=True, slots=True, kw_only=True)
class SyntaxLibrary:
    """libraries.json の files を持つ行（mdmark が syntax.url から読み込む色分けのライブラリ）。"""

    package: str
    version: str
    # 本体と言語定義を置くフォルダの URL（末尾が /）
    url: str
    # フォルダからのパス → integrity（sha384-{Base64}）
    files: dict[str, str]


@dataclass(frozen=True, slots=True, kw_only=True)
class LicenseBlock:
    """ライブラリ 1 つのライセンスの表示を組み立てる材料。"""

    library: VendorLibrary
    # 外部の読み込みのバージョン
    version: str
    # 入手先（`VendorLibrary.tag` の `{version}`）に入れる値。mdmark は GitHub に実在する ref、それ以外は `version` と同じ
    source_version: str
    # 取ったか `license_file` から読み込んだライセンスの本文
    license_text: str
    # 同梱した依存のライセンス（`bundled_license_file` の中身か、`bundled_license_path` から取った本文）。無ければ None
    bundled_text: str | None


# 配る書き出しに入れるライブラリ（`package` で mdmark と libraries.json の行と結ぶ。バージョン・URL・integrity は設定と libraries.json が持つ）
VENDOR_LIBRARIES = (
    VendorLibrary(
        package=MDMARK_PACKAGE,
        name="mdmark",
        notice="Copyright (c) 2026 shuhei1101",
        license="MIT",
        license_path=None,
        license_file="licenses/mdmark-LICENSE.txt",
        bundled_license_path="dist/THIRD_PARTY_LICENSES.txt",
        bundled_license_file=None,
        repository="https://github.com/shuhei1101/mdmark",
        tag="{version}",
    ),
    VendorLibrary(
        package="marked",
        name="marked",
        notice="Copyright (c) 2018+, MarkedJS / Copyright (c) 2011-2018, Christopher Jeffrey",
        license="MIT",
        license_path="LICENSE",
        license_file=None,
        bundled_license_path=None,
        bundled_license_file=None,
        repository="https://github.com/markedjs/marked",
        tag="v{version}",
    ),
    VendorLibrary(
        package="mermaid",
        name="mermaid",
        notice="Copyright (c) 2014 - 2022 Knut Sveidqvist",
        license="MIT",
        license_path="LICENSE",
        license_file=None,
        bundled_license_path=None,
        bundled_license_file="licenses/mermaid-bundled.txt",
        repository="https://github.com/mermaid-js/mermaid",
        tag="mermaid@{version}",
    ),
    VendorLibrary(
        package="diff",
        name="jsdiff",
        notice="Copyright (c) 2009-2015, Kevin Decker",
        license="BSD-3-Clause",
        license_path="LICENSE",
        license_file=None,
        bundled_license_path=None,
        bundled_license_file=None,
        repository="https://github.com/kpdecker/jsdiff",
        tag="v{version}",
    ),
    VendorLibrary(
        package="@highlightjs/cdn-assets",
        name="highlight.js",
        notice="Copyright (c) 2006, Ivan Sagalaev",
        license="BSD-3-Clause",
        license_path="LICENSE",
        license_file=None,
        bundled_license_path=None,
        bundled_license_file=None,
        repository="https://github.com/highlightjs/highlight.js",
        tag="{version}",
    ),
)

# URL を受けて本文のバイト列を返却する関数（取れなければ DownloadFailedError を送出する）
type FetchFn = Callable[[str], bytes]


def replace_file(path: Path, text: str) -> None:
    """同じフォルダの一時ファイルに書き込んでから `os.replace` で置き換える（途中で止まっても前のファイルを壊さない）。"""
    temp: Path | None = None
    try:
        temp = store.write_temp(path, text)
        os.replace(temp, path)
    except OSError as error:
        # 書き込みか置き換えに失敗した（親のフォルダが無いときも）: 残った一時ファイルを削除する
        if temp is not None:
            temp.unlink(missing_ok=True)
        raise store.write_failed(path, error) from error


def collect_preview_data(
    workspace: Workspace,
    *,
    built_at: str,
    mdmark_ref: str,
    sources: PreviewSources,
    settings_problem: list[str] | None = None,
    timeouts: dict[str, float] | None = None,
) -> dict[str, object]:
    """設定・7 種類・本文・まとまり・画面に出す値・プリセットの件数・読み込んだ日時・設定の問題・mdmark の ref・画面の待ちの上限を 1 つの辞書にまとめる（送信は含めない）。"""
    data: dict[str, object] = {"settings": workspace.settings}
    rows = load_item_history(workspace.root)
    # 種類ごとの items を、ファイル名から `.yaml` を落としたキーで、history.yaml の行を合わせて入れる
    for kind, spec in KINDS.items():
        data[spec.file.removesuffix(".yaml")] = [
            merge_item_history(item, rows) for item in workspace.items[kind]
        ]
    # 項目の body が指す本文だけを集める（読み込めないものは入れない）
    bodies: dict[str, str] = {}
    marked_bodies: dict[str, str] = {}
    read_body = store.body_reader(workspace)
    for kind in KINDS:
        for item in workspace.items[kind]:
            body = item.get("body")
            if not isinstance(body, str):
                continue
            text = read_body(body)
            if text is not None:
                bodies[body] = text
                # HTML の本文は、開きタグに原文の行のマーカーを追加したものも引き渡す
                if store.body_format(body) == "html":
                    marked_bodies[body] = mark_lines(text)
    data["bodies"] = bodies
    data["marked_bodies"] = marked_bodies
    # 書き換えのまとまり（項目の `history` は項目に合わせて入っている）
    changes = load_changes(workspace.root)
    # 今回の差分の始まり（無ければ 0 と None。画面は turn_seq より後のまとまりを今回の差分にする）
    turn_seq, turn_at = load_turn_point(workspace.root)
    data["changes"] = {**changes, "turn_seq": turn_seq, "turn_at": turn_at}
    data["derived"] = derive_preview_values(workspace)
    # プリセットごとの該当する項目の件数（保存せずそのつど数える）
    data["preset_counts"] = preset_counts(workspace)
    data["built_at"] = built_at
    # config.yaml がスキーマに合わないときの、合わない箇所の行（合うときと配る書き出しは null）
    data["settings_problem"] = settings_problem
    # 画面が読み込む mdmark の ref（設定の mdmark のバージョンを解決したもの）
    data["mdmark_ref"] = mdmark_ref
    # 画面の待ちの上限（配る書き出しは持たず、画面が既定値を使用する）
    if timeouts is not None:
        data["timeouts"] = timeouts
    # お気に入り（無ければ空。配る書き出しも書き出した時点の並びを持つ）
    data["favorites"] = load_favorites(workspace.root)
    return data


def add_file_paths(data: dict[str, object], root: Path) -> None:
    """記録の種類ごとの項目に、項目を記録したファイルの絶対パス `file_path` を入れる（root は resolve しない）。"""
    for spec in KINDS.values():
        items = data.get(spec.file.removesuffix(".yaml"))
        for item in items if store.is_list(items) else []:
            if not store.is_dict(item):
                continue
            body = item.get("body")
            # 本文を持つ項目は本文のファイル、持たない項目は種類ごとの YAML
            if isinstance(body, str):
                item["file_path"] = os.path.normpath(root / RECORD_DIR / body)
            else:
                item["file_path"] = str(root / RECORD_DIR / spec.file)


def collect_include_texts(root: Path, bodies: dict[str, str]) -> dict[str, str]:
    """Markdown の本文が取り込む先の本文を、ワークスペースの直下からのパスをキーに集める（取り込み先の Markdown もたどる）。"""
    texts: dict[str, str] = {}
    visited: set[str] = set()
    # 起点の文書のワークスペースの直下からのパスと本文
    pending: list[tuple[str, str]] = [
        (workspace_path(body), text) for body, text in bodies.items() if store.body_format(body) == "markdown"
    ]
    while pending:
        doc_path, markdown = pending.pop(0)
        # ワークスペースの外部の本文は起点にしない
        if doc_path.startswith("../"):
            continue
        for marker_path in include_marker_paths(markdown):
            target = resolve_include(root, doc_path, marker_path)
            if target.path in visited:
                continue
            visited.add(target.path)
            if target.kind != "ok":
                continue
            texts[target.path] = target.text
            if is_markdown_path(target.path):
                pending.append((target.path, target.text))
    return texts


def read_records(
    root: Path,
    *,
    sources: PreviewSources,
    last_settings: Settings | None = None,
    now: NowFn = now_utc,
    resolve: Callable[[str | None], str] = resolve_ref,
) -> dict[str, object]:
    """ワークスペースをその場で読み込んで検証し、記録の取得の辞書にして返却する。config.yaml だけが合わないときは last_settings で返却する。"""
    workspace = store.load_workspace(root)
    # 中身が前回と同じファイルは、前回の検証の結果を使用する
    problems = store.validate_workspace(workspace, unchanged=workspace.raw)
    # config.yaml の問題とそれ以外に分ける
    settings_problems = [problem for problem in problems if problem.file == SETTINGS_FILE]
    other_problems = [problem for problem in problems if problem.file != SETTINGS_FILE]
    # config.yaml 以外に問題があるときは返却しない
    if other_problems:
        raise store.build_mismatch_error(other_problems, workspace)
    # config.yaml が合わないが、最後に検査に通った設定が無いときも返却しない
    if settings_problems and last_settings is None:
        raise store.build_mismatch_error(settings_problems, workspace)
    # config.yaml だけが合わない: 最後に検査に通った設定に差し替え、合わない箇所を添える
    if settings_problems:
        lines = [
            f"{problem.file}: {problem.key or store.WHOLE_PATH}: {problem.detail}"
            for problem in settings_problems
        ]
        settings = store.as_settings(last_settings)
        return collect_preview_data(
            replace(workspace, settings=settings),
            built_at=now(),
            mdmark_ref=resolve(_mdmark_version(settings)),
            timeouts=_screen_timeouts(),
            settings_problem=lines,
        )
    return collect_preview_data(
        workspace,
        built_at=now(),
        mdmark_ref=resolve(_mdmark_version(workspace.settings)),
        timeouts=_screen_timeouts(),
    )


def _screen_timeouts() -> dict[str, float]:
    """画面へ引き渡す待ちの上限の秒数を返却する。"""
    names = ("library", "file_check", "post_reveal", "recording")
    return {f"{name}_sec": wait_limits.sec(f"preview.{name}") for name in names}


def prepare_mdmark_ref(settings: Settings, resolve: Callable[[str | None], str] = resolve_ref) -> None:
    """設定の mdmark のバージョンが問い合わせを要する場合のみ、ref を問い合わせて結果を解決器に保持させる（記録の応答の組み立てを始める前に呼ぶ）。"""
    version = _mdmark_version(settings)
    # 受け付けるタグ: 問い合わせずに ref が決まる
    if version is not None and is_supported_tag(version):
        return
    # 受け付けないタグをそのまま渡すと、組み立ての分と合わせて警告が 2 行出る
    resolve(MDMARK_LATEST)


def is_mdmark_ref_settled(data: Mapping[str, object], check: Callable[[str | None, str], bool] = is_ref_settled) -> bool:
    """記録の `mdmark_ref` が最新の結果か（問い合わせの終了を待たずに返却した値ではないか）を返却する。"""
    return check(_mdmark_version(store.as_settings(data["settings"])), str(data["mdmark_ref"]))


def _mdmark_version(settings: Settings) -> str | None:
    """設定の `mdmark.version` を返却する（無ければ None）。"""
    mdmark_settings = settings.get("mdmark") or {}
    return mdmark_settings.get("version")


def escape_for_script(json_text: str) -> str:
    """JSON の文字列の `<`・`>`・`&` を、JSON の Unicode エスケープに置き換える。"""
    # `&` を先に置き換える（後の置き換えが作る文字を巻き込まない）
    return json_text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")


def mdmark_package_url() -> str:
    """mdmark のパッケージの中のファイルの URL の形式（`CDN_PACKAGE_URL` と同じ構造で、基点は `mdmark_ref.JSDELIVR_BASE_URL`）を返却する。"""
    return f"{mdmark_ref.JSDELIVR_BASE_URL}/npm/{{package}}@{{version}}/{{path}}"


def mdmark_dist_url(ref: str, path: str) -> str:
    """解決した mdmark の ref の、jsDelivr の `dist/{path}` の URL を返却する。"""
    return mdmark_package_url().format(package=MDMARK_PACKAGE, version=ref, path=f"dist/{path}")


def derive_preview_values(workspace: Workspace) -> dict[str, object]:
    """表に出す着手できる検討事項を、記録の取得の `derived` にして返却する。"""
    return {"ready": list_ready(workspace)}


def validate_export_out(out: Path) -> Path:
    """`out` が `.html` で終わることを確認し、`resolve()` した絶対パスにして返却する。"""
    # 拡張子は大文字・小文字を区別しない
    if out.suffix.lower() != ".html":
        msg = "out"
        raise ArgumentError(msg, f".html のファイルを指してください: {out}")
    return out.resolve()


def _retry_after(error: urllib.error.HTTPError) -> float | None:
    """応答の Retry-After（秒）を `FETCH_RETRY_AFTER_MAX_SEC` を上限に返却する。無いか秒で読み込めなければ None。"""
    value = error.headers.get("Retry-After")
    if value is None or not value.strip().isdigit():
        return None
    return min(float(value.strip()), FETCH_RETRY_AFTER_MAX_SEC)


def _is_retryable_status(status: int) -> bool:
    """一時的な失敗として取り直す状態コードか（403・408・429・5xx）。"""
    return status in _FETCH_RETRY_STATUSES or HTTPStatus.INTERNAL_SERVER_ERROR <= status < _SERVER_ERROR_STATUS_END


def fetch_url(url: str, timeout: float | None = None) -> bytes:
    """URL を GET し、一時的な失敗は取り直して本文のバイト列を返却する。`timeout` を省くと `jsdelivr.request` の上限で待つ。"""
    limit = wait_limits.sec("jsdelivr.request") if timeout is None else timeout
    for attempt in range(1, FETCH_ATTEMPTS + 1):
        wait: float | None = None
        try:
            with cast("HTTPResponse", urllib.request.urlopen(url, timeout=limit)) as response:
                status = response.status
                body = response.read()
        except urllib.error.HTTPError as error:
            # 200 以外が返った（HTTPError は URLError の子なので先に分ける）
            reason: object = f"HTTP {error.code}"
            if not _is_retryable_status(error.code):
                msg = f"取れませんでした: {url}（{reason}）"
                raise DownloadFailedError(msg) from error
            wait = _retry_after(error)
            last_error: BaseException = error
        except (OSError, http.client.HTTPException) as error:
            # 届かない・待ちの上限を超えた
            reason = wait_limits.failure_reason(error, wait_limits.describe("jsdelivr.request"))
            last_error = error
        else:
            # 200 以外の成功（204 など）も、配布ファイルとして使用できない
            if status != HTTPStatus.OK:
                msg = f"取れませんでした: {url}（HTTP {status}）"
                raise DownloadFailedError(msg)
            return body
        if attempt == FETCH_ATTEMPTS:
            msg = f"取れませんでした: {url}（{reason}）"
            raise DownloadFailedError(msg) from last_error
        # 間を空けて取り直す（Retry-After が無ければ指数バックオフ + full jitter）
        time.sleep(wait if wait is not None else random.uniform(0, FETCH_BACKOFF_BASE_SEC * 2.0 ** (attempt - 1)))
    msg = "unreachable"
    raise AssertionError(msg)


def _fetch_checked(*, fetch: FetchFn, url: str, integrity: str) -> bytes:
    """URL の中身を取り、sha384 を Base64 にした `sha384-{値}` が integrity と同じことを確認して返却する。違えば DownloadFailedError にする。"""
    content = fetch(url)
    digest = base64.b64encode(hashlib.sha384(content).digest()).decode("ascii")
    if f"sha384-{digest}" != integrity:
        msg = f"integrity が合いません: {url}"
        raise DownloadFailedError(msg)
    return content


def _license_texts(
    *, library: VendorLibrary, base_url: str, version: str, preview_dir: Path, fetch: FetchFn
) -> tuple[str, str, str | None, str | None]:
    """ライブラリのライセンスの本文と同梱した依存のライセンスを、取るかプレビューのフォルダから読み込んで返却する（本文・本文の出典・同梱した依存・その出典）。

    出典は、取ったなら URL、読み込んだならプレビューのフォルダからの相対パス（無害化の確認のメッセージに使用する）。
    """
    # ライセンスの本文: 取る（license_path）か、プレビューのフォルダから読み込む（license_file）か
    if library.license_path is not None:
        license_source = base_url.format(package=library.package, version=version, path=library.license_path)
        license_text = fetch(license_source).decode("utf-8")
    else:
        license_source = library.license_file or ""
        license_text = (preview_dir / license_source).read_text(encoding="utf-8")
    # 同梱した依存のライセンス: 取る（bundled_license_path）か、プレビューのフォルダから読み込む（bundled_license_file）か
    bundled_source: str | None
    if library.bundled_license_path is not None:
        bundled_source = base_url.format(package=library.package, version=version, path=library.bundled_license_path)
        bundled_text: str | None = fetch(bundled_source).decode("utf-8")
    elif library.bundled_license_file is not None:
        bundled_source = library.bundled_license_file
        bundled_text = (preview_dir / bundled_source).read_text(encoding="utf-8")
    else:
        bundled_source = None
        bundled_text = None
    return license_text, license_source, bundled_text, bundled_source


def _reject_tags(*, source: str | None, text: str | None, tags: tuple[str, ...]) -> None:
    """text が tags のどれかを含むときは ValueError にする（大文字・小文字を区別しない）。"""
    if text is None:
        return
    lowered = text.lower()
    for tag in tags:
        if tag in lowered:
            msg = f"取った {source} が {tag} を含みます"
            raise ValueError(msg)


def format_licenses(blocks: list[LicenseBlock]) -> str:
    """ライブラリごとの名前・バージョン・著作権・ライセンス・入手先・本文・同梱した依存のライセンスを並べた文字列を返却する。"""
    texts: list[str] = []
    for block in blocks:
        library = block.library
        tag = library.tag.replace("{version}", block.source_version)
        lines = [
            f"{library.name} {block.version}",
            library.notice,
            f"License: {library.license}",
            f"Source: {library.repository}/tree/{tag}",
            "",
            block.license_text.rstrip("\n"),
        ]
        # 同梱した依存のライセンスを持つライブラリは、本文の後に見出しと一緒に続ける
        if block.bundled_text is not None:
            lines += [
                "",
                f"{library.name} が中に持つライブラリ",
                "",
                block.bundled_text.rstrip("\n"),
            ]
        texts.append("\n".join(lines))
    return "\n\n".join(texts)


def load_libraries(*, preview_dir: Path = PREVIEW_DIR) -> list[ExternalScript]:
    """`LIBRARIES_FILE` を読み込み、並びの順に `ExternalScript` にして返却する。"""
    path = preview_dir / LIBRARIES_FILE
    try:
        rows = cast("object", json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        msg = f"描画のライブラリの一覧が読めません: {error}"
        raise ValueError(msg) from error
    # 同梱の一覧の誤り: 配列でない
    if not store.is_list(rows):
        msg = "描画のライブラリの一覧が読めません: 配列ではありません"
        raise ValueError(msg)
    scripts: list[ExternalScript] = []
    for row in rows:
        record: dict[str, object] = row if store.is_dict(row) else {}
        # files を持つ行は色分けのライブラリ（load_syntax_library が読む）
        if "files" in record:
            continue
        package = record.get("package")
        version = record.get("version")
        url = record.get("url")
        integrity = record.get("integrity")
        # 同梱の一覧の誤り: 必要なキーが無い
        if not (
            isinstance(package, str)
            and isinstance(version, str)
            and isinstance(url, str)
            and isinstance(integrity, str)
        ):
            missing = [
                key
                for key in ("package", "version", "url", "integrity")
                if not isinstance(record.get(key), str)
            ]
            msg = f"描画のライブラリの一覧が読めません: {', '.join(missing)} がありません（{row}）"
            raise ValueError(msg)
        prefix = CDN_PACKAGE_URL.format(package=package, version=version, path="")
        # 同梱の一覧の誤り: バージョンを固定した jsDelivr の URL でない
        if not url.startswith(prefix):
            msg = f"描画のライブラリの一覧が読めません: バージョンを固定した URL ではありません（{url}）"
            raise ValueError(msg)
        scripts.append(ExternalScript(package=package, version=version, url=url, integrity=integrity))
    return scripts


def used_syntax_languages(bodies: Mapping[str, str], include_texts: Mapping[str, str]) -> list[str]:
    """Markdown の本文と取り込み先のコードブロックから、埋める highlight.js の言語名を集める。"""
    languages: set[str] = set()
    for name, text in (*bodies.items(), *include_texts.items()):
        # HTML の本文と Markdown でない取り込み先は対象にしない
        if not name.endswith(".md"):
            continue
        for matched in FENCE_OPEN.finditer(text):
            language = SYNTAX_LANGUAGES.get(matched.group(1).split(":", 1)[0].lower())
            if language is not None:
                languages.add(language)
    return sorted(languages)


def load_syntax_library(*, preview_dir: Path = PREVIEW_DIR) -> SyntaxLibrary:
    """`LIBRARIES_FILE` の `files` を持つ行を `SyntaxLibrary` にして返却する。"""
    path = preview_dir / LIBRARIES_FILE
    try:
        rows = cast("object", json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        msg = f"描画のライブラリの一覧が読めません: {error}"
        raise ValueError(msg) from error
    records = [row for row in rows if store.is_dict(row) and "files" in row] if store.is_list(rows) else []
    # 同梱の一覧の誤り: 色分けの行がちょうど 1 つでない
    if len(records) != 1:
        msg = f"描画のライブラリの一覧が読めません: files を持つ行が {len(records)} 個あります"
        raise ValueError(msg)
    record: dict[str, object] = records[0]
    package, version, url, files = (record.get(key) for key in ("package", "version", "url", "files"))
    if not (isinstance(package, str) and isinstance(version, str) and isinstance(url, str) and store.is_dict(files)):
        msg = f"描画のライブラリの一覧が読めません: 色分けの行の形式が違います（{record}）"
        raise ValueError(msg)
    if not url.startswith(CDN_PACKAGE_URL.format(package=package, version=version, path="")):
        msg = f"描画のライブラリの一覧が読めません: バージョンを固定した URL ではありません（{url}）"
        raise ValueError(msg)
    integrities = {str(key): value for key, value in files.items() if isinstance(value, str)}
    required = [_SYNTAX_CORE_FILE, *(f"languages/{name}.min.js" for name in sorted(set(SYNTAX_LANGUAGES.values())))]
    missing = [name for name in required if name not in integrities]
    if missing:
        msg = f"描画のライブラリの一覧が読めません: {', '.join(missing)} がありません（{url}）"
        raise ValueError(msg)
    return SyntaxLibrary(package=package, version=version, url=url, files=integrities)


def build_syntax_import_map(languages: list[str], syntax: SyntaxLibrary, *, fetch: FetchFn) -> str:
    """本体と言語定義を取って integrity を確認し、`data:` の URL に割り当てた `<script type="importmap">` を返却する。"""
    imports: dict[str, str] = {}
    for name in (_SYNTAX_CORE_FILE, *(f"languages/{language}.min.js" for language in languages)):
        content = _fetch_checked(fetch=fetch, url=f"{syntax.url}{name}", integrity=syntax.files[name])
        imports[f"{SYNTAX_EXPORT_URL}{name}"] = f"data:text/javascript;base64,{base64.b64encode(content).decode('ascii')}"
    return f'<script type="importmap">{json.dumps({"imports": imports})}{_CLOSE_TAG}'


def assemble_export_html(
    data: Mapping[str, object],
    *,
    preview_dir: Path = PREVIEW_DIR,
    libraries: tuple[VendorLibrary, ...] = VENDOR_LIBRARIES,
    fetch: FetchFn = fetch_url,
    mdmark_ref: str,
    syntax_languages: Sequence[str] = (),
) -> str:
    """書き出し用のビルドに、取った mdmark・描画のライブラリ・記録・ライセンスの表示を差し込んだ HTML を返却する。"""
    html = FONT_LINK.sub("", (preview_dir / EXPORT_HTML_FILE).read_text(encoding="utf-8"))
    position = html.rfind(BODY_CLOSE)
    # 同梱のビルドの誤り: 差し込む位置が無い
    if position < 0:
        msg = "書き出し用のビルドに </body> がありません"
        raise ValueError(msg)
    scripts = load_libraries(preview_dir=preview_dir)
    # 取る前に、mdmark とライブラリごとのライセンスの表示の材料（VendorLibrary）を引く
    by_package = {library.package: library for library in libraries}
    for package in (MDMARK_PACKAGE, *(script.package for script in scripts)):
        if package not in by_package:
            msg = f"ライセンスの表示が無い描画のライブラリ: {package}"
            raise ValueError(msg)

    # mdmark は解決した ref の配布ファイルを取る（integrity は確認しない）
    mdmark_files: dict[str, str] = {}
    for name in ("index.css", "index.js", *MDMARK_PART_FILES):
        url = mdmark_dist_url(mdmark_ref, name)
        text = fetch(url).decode("utf-8")
        # 取った中身が script 要素を閉じる・開くタグ（CSS は style 要素を閉じるタグ）を含むと、埋め込んだ要素が壊れる
        _reject_tags(source=url, text=text, tags=_STYLE_TAGS if name.endswith(".css") else _SCRIPT_TAGS)
        mdmark_files[name] = text
    blocks = [
        _license_block(
            by_package[MDMARK_PACKAGE],
            mdmark_package_url(),
            mdmark_ref,
            preview_dir,
            fetch,
            source_version=source_ref(mdmark_ref),
        )
    ]

    script_elements: list[str] = []
    for script in scripts:
        dist_text = _fetch_checked(fetch=fetch, url=script.url, integrity=script.integrity).decode("utf-8")
        _reject_tags(source=script.url, text=dist_text, tags=_SCRIPT_TAGS)
        script_elements.append(f"<script>{dist_text}{_CLOSE_TAG}")
        blocks.append(_license_block(by_package[script.package], CDN_PACKAGE_URL, script.version, preview_dir, fetch))

    # 色分けする言語がある: import map を元の HTML の最初の <script の前に差し込み、highlight.js のライセンスを加える
    if syntax_languages:
        syntax = load_syntax_library(preview_dir=preview_dir)
        if syntax.package not in by_package:
            msg = f"ライセンスの表示が無い描画のライブラリ: {syntax.package}"
            raise ValueError(msg)
        import_map = build_syntax_import_map(list(syntax_languages), syntax, fetch=fetch)
        blocks.append(_license_block(by_package[syntax.package], CDN_PACKAGE_URL, syntax.version, preview_dir, fetch))
        first_script = html.find("<script")
        if first_script < 0 or first_script > position:
            first_script = position
        html = html[:first_script] + import_map + html[first_script:]
        position += len(import_map)

    frontend_licenses = (preview_dir / FRONTEND_LICENSES_FILE).read_text(encoding="utf-8")
    _reject_tags(source=FRONTEND_LICENSES_FILE, text=frontend_licenses, tags=_SCRIPT_TAGS)
    licenses = (
        f"{format_licenses(blocks)}\n\nReact の画面が中に持つライブラリ\n\n{frontend_licenses.rstrip()}\n"
    )
    parts = "".join(
        f"{_MDMARK_PART_OPEN.format(name=Path(name).stem)}{mdmark_files[name]}{_CLOSE_TAG}"
        for name in MDMARK_PART_FILES
    )
    json_text = escape_for_script(json.dumps(data, ensure_ascii=False))
    inserted = (
        f"{_MDMARK_CSS_OPEN}{mdmark_files['index.css']}{_STYLE_CLOSE_TAG}"
        f"{_MDMARK_OPEN}{mdmark_files['index.js']}{_CLOSE_TAG}"
        f"{parts}"
        + "".join(script_elements)
        + f"{DATA_OPEN}{json_text}{_CLOSE_TAG}"
        f"{LICENSES_OPEN}{licenses}{_CLOSE_TAG}"
    )
    return html[:position] + inserted + html[position:]


def _license_block(
    library: VendorLibrary,
    base_url: str,
    version: str,
    preview_dir: Path,
    fetch: FetchFn,
    *,
    source_version: str | None = None,
) -> LicenseBlock:
    """ライブラリのライセンスの本文と同梱した依存のライセンスを取るか読み込み、タグを含まないことを確認して返却する。"""
    license_text, license_source, bundled_text, bundled_source = _license_texts(
        library=library, base_url=base_url, version=version, preview_dir=preview_dir, fetch=fetch
    )
    for source, text in ((license_source, license_text), (bundled_source, bundled_text)):
        _reject_tags(source=source, text=text, tags=_SCRIPT_TAGS)
    return LicenseBlock(
        library=library,
        version=version,
        source_version=version if source_version is None else source_version,
        license_text=license_text,
        bundled_text=bundled_text,
    )


def export_preview(
    workspace: Workspace,
    *,
    out: Path,
    built_at: str,
    sources: PreviewSources,
    preview_dir: Path = PREVIEW_DIR,
    fetch: FetchFn = fetch_url,
    resolve: Callable[[str | None], str] = resolve_ref_for_export,
) -> Path:
    """検証してから、書き出し用のビルドに描画のライブラリ・ライセンスの表示・記録を差し込み、`out` を置き換える。"""
    # 問題があるときは取らず、書き込まない（前の out を残す）
    problems = store.validate_workspace(workspace)
    if problems:
        raise store.build_mismatch_error(problems, workspace)

    # 本文が指すファイルが無い: 取らず、何も書き込まない（前の out と {名前}_files/ を残す）
    plan = plan_embedded_files(workspace, out=out)
    if plan.missing:
        lines = "\n".join(f"{item_id}: {path}" for item_id, path in plan.missing)
        msg = f"本文が埋め込んだファイルを読み込めません:\n{lines}"
        raise EmbeddedFileMissingError(msg)

    # 取れないときは DownloadFailedError がそのまま上がる（書き込まない）
    ref = resolve(_mdmark_version(workspace.settings))
    data = collect_preview_data(workspace, built_at=built_at, mdmark_ref=ref)
    # 埋め込みの記録の本文だけを置き換える（ワークスペースの本文のファイルは書き換えない）
    bodies = data["bodies"]
    texts: dict[str, object] = bodies if store.is_dict(bodies) else {}
    replaced = {
        name: _replace_embedded(text, plan.replacements)
        for name, text in texts.items()
        if isinstance(text, str)
    }
    include_texts = collect_include_texts(workspace.root, replaced)
    data["bodies"] = replaced
    data["include_texts"] = include_texts
    html = assemble_export_html(
        data,
        preview_dir=preview_dir,
        fetch=fetch,
        mdmark_ref=ref,
        syntax_languages=used_syntax_languages(replaced, include_texts),
    )
    # 動画・音声を先にコピーし、失敗したら out を書き換えない
    copy_embedded_files(plan.copies, out=out)
    replace_file(out, html)
    return out


@dataclass(frozen=True, slots=True, kw_only=True)
class _EmbeddedPlan:
    """配る書き出しで、資料の本文が埋め込んだファイルの振り分け。"""

    # 本文のパス → 置き換える値（画像は data: URL、動画・音声は ./{out.stem}_files/{名前}）
    replacements: dict[str, str]
    # コピー元の絶対パスと {out.stem}_files/ からの名前
    copies: list[tuple[Path, str]]
    # 読み込めないファイルの資料の ID と本文のパス
    missing: list[tuple[str, str]]


def plan_embedded_files(workspace: Workspace, *, out: Path) -> _EmbeddedPlan:
    """資料の Markdown の本文が画像の記法で指す `../files/{名前}` を、画像の data: URL と動画・音声のコピーに振り分ける。"""
    files_dir = workspace.root / FILES_DIR
    media_dir = f"{out.stem}_files"
    replacements: dict[str, str] = {}
    copies: dict[str, Path] = {}
    missing: list[tuple[str, str]] = []
    for item in workspace.items["docs"]:
        body = item.get("body")
        # Markdown の本文だけを対象にする（HTML の本文は置き換えない）
        if not isinstance(body, str) or not body.endswith(".md"):
            continue
        text = store.read_body(workspace, body)
        if text is None:
            continue
        for written in embedded_paths(text):
            if not written.startswith(_EMBEDDED_FILE_PREFIX) or written in replacements:
                continue
            # `#`・`?` より後ろは再生位置などで、ファイルの名前に含めない
            name_part, suffix = _split_suffix(written.removeprefix(_EMBEDDED_FILE_PREFIX))
            name = unquote(name_part)
            source = resolve_file(files_dir, name_part)
            # 無い・フォルダの外部を指す: 書き出さずに知らせる
            if source is None:
                missing.append((str(item.get("id")), written))
                continue
            mime = EMBED_IMAGE_TYPES.get(source.suffix.lower())
            # 画像: 中身を data: URL にして本文に埋める
            if mime is not None:
                encoded = base64.b64encode(source.read_bytes()).decode("ascii")
                replacements[written] = f"data:{mime};base64,{encoded}"
            else:
                # 動画・音声: 隣のフォルダへコピーし、本文はそのフォルダを指す
                copies.setdefault(name, source)
                replacements[written] = f"./{media_dir}/{name_part}{suffix}"
    return _EmbeddedPlan(
        replacements=replacements,
        copies=[(source, name) for name, source in copies.items()],
        missing=missing,
    )


def copy_embedded_files(copies: Sequence[tuple[Path, str]], *, out: Path) -> None:
    """動画・音声を `out` と同じフォルダの `{out.stem}_files/` へ、同じ名前のファイルだけを置き換えてコピーする。"""
    # コピーが無い: フォルダを作らない
    if not copies:
        return
    media_dir = out.parent / f"{out.stem}_files"
    for source, name in copies:
        target = media_dir / name
        temp_name: str | None = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            # 同じフォルダの一時ファイルへコピーしてから置き換える（中身はメモリに載せない）
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=f".{target.name}.", delete=False) as temp:
                temp_name = temp.name
            shutil.copyfile(source, temp_name)
            os.replace(temp_name, target)
        except OSError as error:
            if temp_name is not None:
                Path(temp_name).unlink(missing_ok=True)
            msg = f"書き込めませんでした: {target}（{error}）"
            raise WriteFailedError(msg) from error


def _split_suffix(path: str) -> tuple[str, str]:
    """`#`・`?` より前と、それ以降（再生位置など）に分ける。"""
    match = re.search(r"[#?]", path)
    if match is None:
        return path, ""
    return path[: match.start()], path[match.start() :]


def _replace_embedded(text: str, replacements: dict[str, str]) -> str:
    """画像の記法のパスの部分だけを置き換える（`<…>` の囲みとタイトルは残す）。"""

    def replace(matched: re.Match[str]) -> str:
        path = matched[1]
        wrapped = path.startswith("<") and path.endswith(">")
        value = replacements.get(path[1:-1] if wrapped else path)
        # 置き換えの対象でないパス: そのまま残す
        if value is None:
            return matched[0]
        start, end = matched.start(1) - matched.start(0), matched.end(1) - matched.start(0)
        return matched[0][:start] + (f"<{value}>" if wrapped else value) + matched[0][end:]

    return IMAGE_PATH.sub(replace, text)
