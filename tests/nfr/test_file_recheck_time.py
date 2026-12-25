"""NFR-50『描いた後のファイルの再確認の時間』の非機能要件テスト。"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, cast
from urllib.parse import urlsplit

from record_write_helpers import write_items

if TYPE_CHECKING:
    from playwright.sync_api import Page

    from workspace_fixtures import CallTool, MakeItem, MakeWorkspace

# 記録の書き換えから、上書きしたファイルの要素の URL が替わるまでの上限（秒）
LIMIT_SEC = 2.0

# 計測する回数
TIMES = 10

# 本文が指すファイルの数
FILES = 100

# 1 回の書き換えで URL が替わるのを待つ上限（ミリ秒）。上限を超えた回は fail になる
REPLACE_TIMEOUT_MS = 10_000

# 本文の全ての画像にバージョンが付くのを待つ上限（ミリ秒）
RENDER_TIMEOUT_MS = 15_000

# 本文の全ての画像の URL にバージョンが付いたか
VERSIONED_JS = """count => {
  const images = [...document.querySelectorAll("[data-body-view] .md img")];
  return images.length === count && images.every(image => image.getAttribute("src")?.includes("?v=") === true);
}"""

# 幅 8px の SVG の画像（上書きする時は、末尾の空白の数で中身と大きさを変える）
IMAGE = b'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><rect width="8" height="8" fill="#336699"/></svg>'

# 上書きする画像（1 枚目）の URL
SOURCE_JS = "document.querySelector('[data-body-view] .md img').getAttribute('src')"


def test_file_recheck_time(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """100 件のファイルを指す本文で、上書きしたファイルの反映が 2 秒以内（正常系）。"""
    # 準備
    body = "\n\n".join(f"![画像 {number}](../files/{number}.svg)" for number in range(1, FILES + 1))
    root = make_workspace(make_item("A-1"), make_item("D-9"), bodies={"A-1.mark.md": f"{body}\n"})
    files = root / "files"
    files.mkdir()
    for number in range(1, FILES + 1):
        (files / f"{number}.svg").write_bytes(IMAGE)
    served = call_tool("preview_url", workspace=str(root))
    assert served.is_error is False, served.text
    assert served.data is not None
    parts = urlsplit(str(served.data["url"]))
    page.goto(parts._replace(query="tab=docs&id=A-1").geturl())
    page.wait_for_function(VERSIONED_JS, arg=FILES, timeout=RENDER_TIMEOUT_MS)
    elapsed: list[float] = []
    # 実行（1 件の画像を上書きしてから記録を書き換え、書き換える直前から URL が替わるまでを計測する）
    for count in range(1, TIMES + 1):
        before = cast("str", page.evaluate(SOURCE_JS))
        (files / "1.svg").write_bytes(IMAGE + b" " * count)
        started = time.monotonic()
        write_items(call_tool, str(root), update={"D-9": {"title": f"{count} 回目の題"}})
        page.wait_for_function(f"before => {SOURCE_JS} !== before", arg=before, timeout=REPLACE_TIMEOUT_MS)
        elapsed.append(time.monotonic() - started)
    # 検証
    assert max(elapsed) <= LIMIT_SEC, f"10 回の時間（秒）: {[round(value, 3) for value in elapsed]}"
