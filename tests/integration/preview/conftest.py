"""プレビューの結合テストの共通 fixture。

MCP サーバーが `preview_url` で配る URL を開き、search で画面を指す。
描画のライブラリは、配信元（jsDelivr）から読み込む。書体は配信元へ通信せず、端末の代わりの書体で描く（web_font_helpers.py）。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from preview_body_layout_helpers import (
    build_body_layout_workspace,
    build_html_body_layout_workspace,
)
from preview_comment_helpers import free_comment
from preview_fixture_types import (
    BODY_WITH_DIAGRAM,
    StartVoicePreview,
    WriteExternalPreview,
    WritePreview,
    WriteReviewPreview,
    WriteSamplePreview,
)
from preview_history_helpers import build_history_workspace
from preview_minimap_helpers import build_minimap_workspace
from preview_removed_helpers import build_removed_workspace

from integration.browser_tab_helpers import link_target
from integration.server.transcriber_helpers import FakeMode, FakeTranscriber, bind_closed_port
from integration.web_font_helpers import drop_web_fonts
from mdmark_cdn_fixtures import BROWSER_MDMARK_PATTERN, FakeMdmarkCdn

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from playwright.sync_api import Page, Playwright

    from external_source_fixtures import ExternalWorld, MakeExternalWorld
    from workspace_fixtures import (
        CallTool,
        MakeComment,
        MakeItem,
        MakePost,
        MakeThread,
        MakeWorkspace,
        StartServer,
        WriteComments,
        WriteDrafts,
        WriteEdits,
        WriteThreads,
    )

# ほかのファイルから読み込んだ fixture（読み込んだ名前を pytest が fixture として登録する）
__all__ = ["link_target"]

# 画面が描き終わるまで待つ上限ミリ秒
RENDER_TIMEOUT_MS = 15_000

# React の画面のテストの本文
SPA_BODY = "## 決め方\n\n本文の段落\n\n| ID | 名前 |\n| --- | --- |\n| A-1 | 表の行 |\n"


@pytest.fixture
def write_preview(make_workspace: MakeWorkspace, call_tool: CallTool) -> WritePreview:
    """項目と設定を引き渡してワークスペースを作り、`preview_url` が返却した配信の URL を返却する関数を返却する。"""

    def _write(
        *items: dict[str, object],
        settings: dict[str, object] | None = None,
        bodies: dict[str, str] | None = None,
    ) -> str:
        """ワークスペースを作って配信を起動する。`preview_url` が失敗したらテストを止める。"""
        root = make_workspace(*items, settings=settings, bodies=bodies)
        result = call_tool("preview_url", workspace=str(root))
        assert result.is_error is False, result.text
        assert result.data is not None
        return str(result.data["url"])

    return _write


@pytest.fixture
def write_external_preview(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace) -> WriteExternalPreview:
    """配信元 ext を登録した project-index と常駐サーバーで、項目を持つワークスペースを配る関数を返却する。"""

    def _write(
        *items: dict[str, object],
        bodies: dict[str, str] | None = None,
        start_pi: bool = True,
        converter_error: str | None = None,
    ) -> tuple[str, ExternalWorld]:
        """ワークスペースを作って配信を起動する。start_pi が偽なら project-index を起動せずに配る。converter_error を引き渡すと、配信元の変換がその理由で失敗する。"""
        failing = {} if converter_error is None else {"converter_fails": True, "converter_error": converter_error}
        world = make_external_world(start_pi=start_pi, **failing)
        root = make_workspace(*items, bodies=bodies)
        return world.preview_url(root), world

    return _write


@pytest.fixture
def spa_preview(write_preview: WritePreview, make_item: MakeItem) -> str:
    """React の画面のテストが開く、検討事項・タスクと本文を持つワークスペースの配信の URL を返却する。"""
    return write_preview(
        make_item("D-1", title="記録の形", status="未決定", options=[{"key": "A", "content": "案 A"}], body="../docs/D-1.mark.md"),
        make_item("D-2", title="画面の幅", status="保留", related=[{"to": "D-1", "type": "depends_on"}]),
        make_item("T-1", title="画面を作る", status="進行中"),
        bodies={"D-1.mark.md": SPA_BODY},
    )


@pytest.fixture
def write_edit_preview(
    make_workspace: MakeWorkspace, write_edits: WriteEdits, call_tool: CallTool
) -> WriteReviewPreview:
    """項目と保存待ちの編集を持つワークスペースを作り、配信の URL とワークスペースのフォルダを返却する関数を返却する。"""

    def _write(
        *items: dict[str, object],
        edits: tuple[dict[str, object], ...] = (),
        settings: dict[str, object] | None = None,
        bodies: dict[str, str] | None = None,
    ) -> tuple[str, Path]:
        """ワークスペースを作って配信を起動する。`preview_url` が失敗したらテストを止める。"""
        root = make_workspace(*items, settings=settings, bodies=bodies)
        if edits:
            write_edits(root, *edits)
        result = call_tool("preview_url", workspace=str(root))
        assert result.is_error is False, result.text
        assert result.data is not None
        return str(result.data["url"]), root

    return _write


@pytest.fixture
def write_review_preview(
    make_workspace: MakeWorkspace,
    write_comments: WriteComments,
    write_drafts: WriteDrafts,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> WriteReviewPreview:
    """項目・レビュー中のコメント・書き込みかけ・スレッドを持つワークスペースを作り、配信の URL とワークスペースのフォルダを返却する関数を返却する。"""

    def _write(
        *items: dict[str, object],
        comments: tuple[dict[str, object], ...] = (),
        drafts: tuple[dict[str, object], ...] = (),
        threads: tuple[dict[str, object], ...] = (),
        bodies: dict[str, str] | None = None,
        settings: dict[str, object] | None = None,
    ) -> tuple[str, Path]:
        """ワークスペースを作って配信を起動する。`preview_url` が失敗したらテストを止める。"""
        root = make_workspace(*items, settings=settings, bodies=bodies)
        if comments:
            write_comments(root, *comments)
        if drafts:
            write_drafts(root, *drafts)
        if threads:
            write_threads(root, *threads)
        result = call_tool("preview_url", workspace=str(root))
        assert result.is_error is False, result.text
        assert result.data is not None
        return str(result.data["url"]), root

    return _write


@pytest.fixture
def write_panels_preview(
    make_workspace: MakeWorkspace,
    write_edits: WriteEdits,
    write_comments: WriteComments,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> WriteReviewPreview:
    """項目・保存待ちの編集・レビュー中のコメント・スレッドを持つワークスペースを作り、配信の URL とワークスペースのフォルダを返却する関数を返却する。"""

    def _write(
        *items: dict[str, object],
        edits: tuple[dict[str, object], ...] = (),
        comments: tuple[dict[str, object], ...] = (),
        threads: tuple[dict[str, object], ...] = (),
    ) -> tuple[str, Path]:
        """ワークスペースを作って配信を起動する。`preview_url` が失敗したらテストを止める。"""
        root = make_workspace(*items)
        write_edits(root, *edits)
        write_comments(root, *comments)
        write_threads(root, *threads)
        result = call_tool("preview_url", workspace=str(root))
        assert result.is_error is False, result.text
        assert result.data is not None
        return str(result.data["url"]), root

    return _write


@pytest.fixture
def write_history_preview(make_workspace: MakeWorkspace, call_tool: CallTool) -> WriteReviewPreview:
    """変更履歴つきのワークスペース（まとまり V-1・V-2 とまとめていない変更）を作り、配信の URL とフォルダを返却する関数を返却する。"""

    def _write(*, pending: bool = True, history_limit: int | None = None) -> tuple[str, Path]:
        """実際のツールで履歴を追加したワークスペースを作って配信を起動する。"""
        root = build_history_workspace(
            make_workspace, call_tool, pending=pending, history_limit=history_limit
        )
        result = call_tool("preview_url", workspace=str(root))
        assert result.is_error is False, result.text
        assert result.data is not None
        return str(result.data["url"]), root

    return _write


@pytest.fixture
def write_minimap_preview(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool
) -> WriteReviewPreview:
    """本文に段落を 40 個持つ資料 A-1 を書き換えて `commit`（V-1）したワークスペースを作り、配信の URL とフォルダを返却する関数を返却する。"""

    def _write() -> tuple[str, Path]:
        """実際のツールで履歴を追加したワークスペースを作って配信を起動する。"""
        root = build_minimap_workspace(make_workspace, make_item, call_tool)
        result = call_tool("preview_url", workspace=str(root))
        assert result.is_error is False, result.text
        assert result.data is not None
        return str(result.data["url"]), root

    return _write


@pytest.fixture
def write_body_layout_preview(make_workspace: MakeWorkspace, call_tool: CallTool) -> WriteReviewPreview:
    """段落 3 つの Markdown の本文を持つ資料 A-1 と検討事項 D-1 を書き換えて `commit`（V-2）したワークスペースを作り、配信の URL とフォルダを返却する関数を返却する。"""

    def _write() -> tuple[str, Path]:
        """実際のツールで履歴を追加したワークスペースを作って配信を起動する。"""
        root = build_body_layout_workspace(make_workspace, call_tool)
        result = call_tool("preview_url", workspace=str(root))
        assert result.is_error is False, result.text
        assert result.data is not None
        return str(result.data["url"]), root

    return _write


@pytest.fixture
def write_html_body_layout_preview(make_workspace: MakeWorkspace, call_tool: CallTool) -> WriteReviewPreview:
    """段落 3 つの HTML の本文を持つ資料 A-1 を書き換えて `commit`（V-2）したワークスペースを作り、配信の URL とフォルダを返却する関数を返却する。"""

    def _write() -> tuple[str, Path]:
        """実際のツールで履歴を追加したワークスペースを作って配信を起動する。"""
        root = build_html_body_layout_workspace(make_workspace, call_tool)
        result = call_tool("preview_url", workspace=str(root))
        assert result.is_error is False, result.text
        assert result.data is not None
        return str(result.data["url"]), root

    return _write


@pytest.fixture
def write_removed_preview(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool
) -> WriteReviewPreview:
    """削除した項目と取り下げた項目を持つワークスペース（まとまり V-1・V-2 とまだまとめていない削除した項目）を作り、配信の URL とフォルダを返却する関数を返却する。"""

    def _write() -> tuple[str, Path]:
        """実際のツールで削除した・取り下げた記録を追加したワークスペースを作って配信を起動する。"""
        root = build_removed_workspace(make_workspace, make_item, call_tool)
        result = call_tool("preview_url", workspace=str(root))
        assert result.is_error is False, result.text
        assert result.data is not None
        return str(result.data["url"]), root

    return _write


@pytest.fixture
def sample_settings(valid_settings: dict[str, object]) -> dict[str, object]:
    """サンプルのワークスペースの設定を返却する。"""
    return dict(valid_settings)


@pytest.fixture
def sample_items(make_item: MakeItem) -> list[dict[str, object]]:
    """全ての種類を 1 件以上持ち、状態・前提・案・本文がそろった項目を返却する。"""
    return [
        make_item(
            "D-1",
            status="決定済み",
            answer="種類ごとに分ける",
            options=[
                {"key": "A", "content": "種類ごとに分ける", "adopted": True},
                {"key": "B", "content": "1 つにまとめる"},
            ],
        ),
        make_item(
            "D-2",
            status="未決定",
            related=[{"to": "D-1", "type": "depends_on"}],
            lead="キーをどう持つか",
            options=[
                {"key": "A", "content": "キーを種類ごとに持つ"},
                {"key": "B", "content": "キーを 1 つにまとめる"},
            ],
        ),
        make_item(
            "D-3",
            status="要見直し",
            body="../docs/D-3.mark.md",
            options=[
                {"key": "A", "content": "表で見せる", "pros": "並べやすい", "adopted": True},
                {"key": "B", "content": "カードで見せる", "cons": ["数が多いと長い"]},
            ],
        ),
        make_item("D-4", status="保留", related=[{"to": "D-2", "type": "depends_on"}]),
        make_item("D-5", status="未決定", related=[{"to": "D-1", "type": "depends_on"}]),
        make_item("T-1", status="進行中", related=[{"to": "D-2", "type": "for"}]),
        make_item("T-2", status="未着手"),
        make_item("T-3", status="完了"),
        make_item("R-1", conclusion="結論の文"),
        make_item("A-1", status="完成", doc_type="文書"),
        make_item("A-2", status="下書き", body="../docs/A-2.mark.md"),
        make_item("G-1", meaning="用語の意味"),
        make_item("N-1", content="メモの中身"),
        make_item("L-1", date="2026-10-01"),
    ]


@pytest.fixture
def sample_bodies() -> dict[str, str]:
    """サンプルの項目が指す本文（`docs/` のファイル名 → 本文）。"""
    return {
        "D-3.mark.md": BODY_WITH_DIAGRAM,
        "A-1.mark.md": "# 納品物の本文\n",
        "A-2.mark.md": "下書きの本文\n",
    }


@pytest.fixture
def write_sample_preview(
    write_preview: WritePreview,
    sample_items: list[dict[str, object]],
    sample_settings: dict[str, object],
    sample_bodies: dict[str, str],
) -> WriteSamplePreview:
    """サンプルの記録を配る URL を返却する関数を返却する。"""

    def _write() -> str:
        """サンプルの項目・設定・本文のワークスペースを作って配信を起動する。"""
        return write_preview(*sample_items, settings=sample_settings, bodies=sample_bodies)

    return _write


@pytest.fixture
def write_commented_preview(
    write_review_preview: WriteReviewPreview,
    make_comment: MakeComment,
    sample_items: list[dict[str, object]],
    sample_settings: dict[str, object],
    sample_bodies: dict[str, str],
) -> WriteReviewPreview:
    """サンプルの記録に、項目ごとの件数が違うレビュー中のコメントを追加した配信の URL とフォルダを返却する関数を返却する。

    件数は D-2 が 2、D-3 が 1（箇所を指す）、T-1・A-1・A-2・R-1 が 1 で、D-1・D-4・D-5 は 0。項目を指さないコメントが 1 件ある。
    """

    def _write() -> tuple[str, Path]:
        """サンプルの記録とコメントのワークスペースを作って配信を起動する。"""
        return write_review_preview(
            *sample_items,
            settings=sample_settings,
            bodies=sample_bodies,
            comments=(
                make_comment("C-1", target="D-2"),
                make_comment("C-2", target="D-2"),
                make_comment(
                    "C-3",
                    target="D-3",
                    loc={"kind": "body", "quote": "本文の段落", "prefix": "", "suffix": ""},
                ),
                make_comment("C-4", target="T-1"),
                make_comment("C-5", target="A-1"),
                make_comment("C-6", target="A-2"),
                make_comment("C-7", target="R-1"),
                {key: value for key, value in make_comment("C-8").items() if key != "target"},
            ),
        )

    return _write


@pytest.fixture
def spa_comments_preview(
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_post: MakePost,
    make_thread: MakeThread,
) -> tuple[str, Path]:
    """React のコメントの画面のテストが開く、スレッドとレビュー中の書き込みを持つワークスペースの配信の URL とフォルダを返却する。

    スレッドは TH-1（オープン・D-1・タグ 画面・AI の返信が利用者の未読）・TH-2（オープン・最後が利用者・タグ 調査）・
    TH-5（クローズ・タグ 画面）。レビュー中の書き込みは C-41（D-2 への新規のスレッド）・C-43（TH-1 への返信）。
    """
    return write_review_preview(
        make_item("D-1", title="最初の問い"),
        make_item("D-2", title="二つ目の問い"),
        threads=(
            make_thread(
                "TH-1",
                make_post("TH-1-1", read=True, body="案 A にする", created="2026-10-12T00:30:00+00:00"),
                make_post("TH-1-2", author="ai", body="D-1 は案 A で進めます", created="2026-10-12T01:00:00+00:00", seen=False),
                summary="D-1 の案の相談",
                tags=["画面"],
                target="D-1",
            ),
            make_thread(
                "TH-2",
                make_post("TH-2-1", body="二つ目の質問", created="2026-10-12T02:00:00+00:00"),
                summary="二つ目の要約",
                tags=["調査"],
            ),
            make_thread(
                "TH-5",
                make_post("TH-5-1", body="閉じた質問", created="2026-10-12T03:00:00+00:00"),
                status="closed",
                summary="閉じた話",
                tags=["画面"],
                events=[{"kind": "closed", "author": "user", "reason": None, "created": "2026-10-12T03:10:00+00:00"}],
            ),
        ),
        comments=(
            make_comment("C-41", target="D-2", body="写しは git で取る", created="2026-10-12T04:00:00+00:00"),
            free_comment(make_comment("C-43", body="了解", thread="TH-1", created="2026-10-12T04:10:00+00:00")),
        ),
    )


# 文字起こしのサービスの URL を引き渡す環境変数
TRANSCRIBER_URL_ENV = "MINDSTELLA_TRANSCRIBER_URL"


@pytest.fixture
def start_fake_transcriber() -> Iterator[Callable[[FakeMode], FakeTranscriber]]:
    """偽の文字起こしのサービスを起動する関数を返却し、テストの後で全て止める。"""
    started: list[FakeTranscriber] = []

    def _start(mode: FakeMode) -> FakeTranscriber:
        """振る舞いの種類で偽のサーバーを空きポートに起動する。"""
        fake = FakeTranscriber(mode=mode)
        fake.start()
        started.append(fake)
        return fake

    yield _start
    for fake in started:
        fake.stop()


@pytest.fixture
def start_voice_preview(
    make_workspace: MakeWorkspace,
    write_threads: WriteThreads,
    start_server: StartServer,
) -> StartVoicePreview:
    """文字起こしのサービスの URL を環境変数に入れて常駐サーバーを起動し、ワークスペースを配信する関数を返却する。"""

    def _start(
        transcriber_url: str,
        *items: dict[str, object],
        threads: tuple[dict[str, object], ...] = (),
        settings: dict[str, object] | None = None,
        bodies: dict[str, str] | None = None,
    ) -> tuple[str, Path]:
        """項目・スレッド・設定・本文を書き込んだワークスペースを配信し、配信の URL とフォルダを返却する。"""
        root = make_workspace(*items, settings=settings, bodies=bodies)
        if threads:
            write_threads(root, *threads)
        server = start_server(extra_env={TRANSCRIBER_URL_ENV: transcriber_url})
        result = server.call("preview_url", workspace=str(root))
        assert result.is_error is False, result.text
        assert result.data is not None
        return str(result.data["url"]), root

    return _start

@pytest.fixture
def unreachable_transcriber_url() -> Iterator[str]:
    """誰も待ち受けない文字起こしのサービスの URL を返却し、テストの間はそのポートを押さえておく。"""
    held = bind_closed_port()
    yield f"http://127.0.0.1:{held.getsockname()[1]}"
    held.close()


@pytest.fixture
def webkit_page(playwright: Playwright, fake_mdmark_cdn: FakeMdmarkCdn) -> Iterator[Page]:
    """WebKit を起動して新規のページを返却し、テストの後で閉じる。mdmark と書体の要求は、ほかのテストと同じく差し替える。"""
    browser = playwright.webkit.launch()
    context = browser.new_context()
    context.route(BROWSER_MDMARK_PATTERN, fake_mdmark_cdn.fulfill)
    drop_web_fonts(context)
    yield context.new_page()
    browser.close()
