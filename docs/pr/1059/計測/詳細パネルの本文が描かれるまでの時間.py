"""詳細パネルが出てから、本文がスクロールできる高さに描かれるまでの時間を、test_story_plays.py で fail したストーリーで測る。

Usage:
# tests/integration/storybook_react/ へ test_ で始まる名前でコピーし、`npm run build-storybook-react` の後にリポジトリの直下で実行する
# 別のバージョンの配布物で測る場合は、環境変数 MDMARK_COMMIT に mdmark の commit を指定する
pytest tests/integration/storybook_react/{コピーした名前} -s
"""

from __future__ import annotations

import os
import statistics

import mdmark_cdn_fixtures

if commit := os.environ.get("MDMARK_COMMIT"):
    mdmark_cdn_fixtures.UPSTREAM_URL = mdmark_cdn_fixtures.UPSTREAM_URL.replace(mdmark_cdn_fixtures.MDMARK_DIST_COMMIT, commit)

# ページを開いた時点から 10ms ごとに確認し、パネルが出てから本文がスクロールできるまでの時間（ms）を記録する
INIT = """(() => {
  let shown = null;
  const check = () => {
    const body = document.querySelector('.panel-body');
    if (body && shown === null) shown = performance.now();
    if (body && body.scrollHeight > body.clientHeight) { window.__ms = Math.round(performance.now() - shown); return; }
    setTimeout(check, 10);
  };
  check();
})()"""
STORIES = ("header-tabs-when-scrolled", "header-tabs-with-comments", "header-tabs-with-many-comments")


def test_body_draw_time(page, open_story) -> None:
    """ストーリーごとに 16 回ずつ開き、時間の一覧と中央値を出力する。"""
    page.set_viewport_size({"width": 1280, "height": 844})
    page.add_init_script(INIT)
    times = []
    for _ in range(16):
        for story in STORIES:
            open_story(f"features-detail-detailpanelscreen--{story}")
            page.wait_for_function("window.__ms !== undefined", timeout=20000)
            times.append(page.evaluate("window.__ms"))
    print(f"\n回数 {len(times)}・中央値 {statistics.median(times):.0f}ms・最小 {min(times)}ms・最大 {max(times)}ms\n{sorted(times)}")
