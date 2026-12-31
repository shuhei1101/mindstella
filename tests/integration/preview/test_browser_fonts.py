"""結合テストの Chromium が、差し替えから漏れた書体の要求を Google Fonts へ届かせないことを確認する結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from json_values import as_strs

if TYPE_CHECKING:
    from playwright.sync_api import BrowserType


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("https://fonts.googleapis.com/css2?family=Inter", id="css"),
        pytest.param("https://fonts.gstatic.com/s/inter.woff2", id="file"),
    ],
)
def test_font_request_when_not_replaced(browser_type: BrowserType, browser_type_launch_args: dict[str, object], url: str) -> None:
    """差し替えていない context の要求は、配信元の名前を解決できずに失敗する（正常系）。"""
    # 準備
    args = [*as_strs(browser_type_launch_args["args"])]
    with browser_type.launch(args=args) as browser:
        page = browser.new_page()
        # 実行
        with page.expect_event("requestfailed") as failed:
            page.set_content(f'<link rel="stylesheet" href="{url}">')
        # 検証
        assert failed.value.url == url
        assert failed.value.failure == "net::ERR_NAME_NOT_RESOLVED"
