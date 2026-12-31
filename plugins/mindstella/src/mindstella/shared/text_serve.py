"""ワークスペースの `docs/`・`files/` の下のテキストのファイルのパスの解決・大きさと UTF-8 の確認・本文の読み込み。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from urllib.parse import quote, unquote

from mindstella.shared.files_serve import FILE_SECURITY_HEADERS, FILES_DIR, resolve_file

if TYPE_CHECKING:
    from pathlib import Path

# 配信がテキストの本文を返却するパスの頭
TEXT_PATH = "/text/"

# ワークスペースの直下の、本文を返却してよいフォルダの名前（`.mindstella/` と直下のファイルは返却しない）
TEXT_DIRS: tuple[str, ...] = ("docs", FILES_DIR)

# これを超えるファイルは読まずに 413 を返却する（バイト）。
# 端末の 5 つのワークスペースの docs/・files/ の Markdown・テキストの最大 94,413 バイトの 10 倍を 2 のべきへ切り上げた値
TEXT_MAX_BYTES = 1048576

# 200 に付けるヘッダー（404・413 には FILE_SECURITY_HEADERS だけを付ける）
TEXT_HEADERS: tuple[tuple[str, str], ...] = (
    ("Cache-Control", "no-cache"),
    *FILE_SECURITY_HEADERS,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TextResult:
    """読み込んだ本文か、返却できない理由。"""

    # ok: 本文を読めた / too_large: TEXT_MAX_BYTES を超える / not_text: UTF-8 として読めない
    kind: Literal["ok", "too_large", "not_text"]
    # kind が ok のときの本文（それ以外は空の文字列）
    text: str


def resolve_text(root: Path, sub_path: str) -> Path | None:
    """`/text/` より後ろのパスを、TEXT_DIRS のどれかの配下の通常のファイルに解決する。範囲の外・無い・フォルダなら None。"""
    decoded = unquote(sub_path)
    folder, separator, rest = decoded.partition("/")
    # フォルダの名前が返却してよいフォルダでない（直下のファイル・`.mindstella/` など）か、フォルダの名前だけのパス
    if not separator or folder not in TEXT_DIRS:
        return None
    # フォルダの配下への解決（空・NUL・外部・シンボリックリンクの先の外部・無い・フォルダは None）はファイルの配信と同じ判定に任せる
    return resolve_file(root / folder, quote(rest))


def read_text(path: Path) -> TextResult:
    """解決したファイルの大きさを確認し、UTF-8 で本文を読む。"""
    # 上限を超える: 中身を読まない
    if path.stat().st_size > TEXT_MAX_BYTES:
        return TextResult(kind="too_large", text="")
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        # 画像・動画など、テキストでないファイル
        return TextResult(kind="not_text", text="")
    # 改行・取り込みのマーカーは加工せずに返却する
    return TextResult(kind="ok", text=text)
