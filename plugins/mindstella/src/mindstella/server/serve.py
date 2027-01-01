"""常駐サーバーの待ち受けの `/w/{workspace}` の下で、全てのワークスペースのプレビューを配る。

画面・記録・スレッド・書き換えの通知を返却し、レビュー中のコメント・下書き・まとめて送信する・スレッドの状態の書き換え・設定の既定の書き換え・設定の再読み込みを受け付ける。
まとめて送信した後は Claude Code へ入力する。
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import logging
import os
import re
import shlex
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from dataclasses import replace as dataclasses_replace
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast
from urllib.parse import quote, unquote, urlsplit

from starlette.concurrency import iterate_in_threadpool, run_in_threadpool
from starlette.responses import Response as StarletteResponse
from starlette.responses import StreamingResponse

from mindstella.features import external_docs
from mindstella.features.change_detection.build_gate import BuildGate
from mindstella.features.change_detection.change_detection import (
    ChangeDetector,
    accept_written,
    detector_of,
)
from mindstella.features.comments.comments import (
    ReviewComment,
    SentItem,
    add_comment,
    delete_comment,
    list_review,
    save_draft,
    send_comments,
    update_comment,
)
from mindstella.features.comments.locations import ExternalBodyFn, location_to_dict
from mindstella.features.edits import add_edit, delete_edit, list_edits, save_edits
from mindstella.features.external_docs import (
    ExternalRef,
    ExternalResult,
    ExternalResultCache,
    check_external_commit,
    resolve_external_docs,
)
from mindstella.features.favorites import FAVORITES_FILE, set_favorite_from_preview
from mindstella.features.presets import create_preset_from_preview
from mindstella.features.preview import preview_hooks
from mindstella.features.preview.builder import (
    PREVIEW_DIR,
    add_file_paths,
    is_mdmark_ref_settled,
    prepare_mdmark_ref,
    read_records,
)
from mindstella.features.preview.preview_hooks import HookTarget, PreviewHooks, Registration
from mindstella.features.sessions.claude_input.claude_input import InputTargets, Session
from mindstella.integrations.transcription.transcriber import (
    FAILED_DETAIL,
    UNAVAILABLE_DETAILS,
    Transcriber,
    TranscriberStoppedError,
    TranscriberUnsupportedError,
    TranscriptionFailedError,
    TranscriptionTimeoutError,
    UnavailableReason,
    check_availability,
)
from mindstella.server import wiring
from mindstella.shared import config_defaults, state, wait_limits
from mindstella.shared.claude_md.claude_md import (
    ClaudeMdWatch,
    claude_md_finder,
    claude_md_record,
    with_git_tracked,
)
from mindstella.shared.errors import (
    ApiError,
    ArgumentError,
    CommentConflictError,
    CommentInvalidError,
    CommentNotFoundError,
    ConcurrentWriteError,
    EditConflictError,
    EditInvalidError,
    EditNotFoundError,
    EditsBlockedError,
    ItemNotFoundError,
    MindmapError,
    PresetNameTakenError,
    RuleUnreadableError,
    SchemaMismatchError,
    SettingsInvalidError,
    ThreadKeepRejectedError,
    ThreadNotFoundError,
    WorkspaceIdConflictError,
    WorkspaceNotFoundError,
    WriteFailedError,
)
from mindstella.shared.files_serve import (
    FILE_SECURITY_HEADERS,
    FILE_WRITE_CHUNK,
    FILES_DIR,
    FILES_PATH,
    FilePlan,
    FileRequest,
    etag_matches,
    plan_file,
    resolve_file,
)
from mindstella.shared.kinds import KINDS, SETTINGS_FILE, body_root, records_root
from mindstella.shared.records.settings_update import update_display
from mindstella.shared.single_flight import SingleFlight
from mindstella.shared.store import (
    CHANGES_FILE,
    EDITS_FILE,
    as_dict,
    as_int,
    as_item,
    as_settings,
    as_str,
    as_str_or_none,
    build_mismatch_error,
    check_settings,
    hold_workspace,
    is_dict,
    is_list,
    load_workspace,
    now_utc,
    read_kind_items,
    release_workspace,
    require_workspace,
    workspace_lock,
)
from mindstella.shared.text_serve import TEXT_HEADERS, TEXT_PATH, read_text, resolve_text
from mindstella.shared.threads import (
    THREADS_FILE,
    edit_threads,
    load_threads,
    mark_seen,
    set_thread_status,
    threads_for_preview,
)
from mindstella.shared.workspace_id import workspace_id_of

if TYPE_CHECKING:
    import subprocess
    from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence

    from starlette.requests import Request

    from mindstella.integrations import notify
    from mindstella.shared.claude_md.claude_md import ClaudeMdFile
    from mindstella.shared.record_types import Item, Settings, TranscriptionSettings
    from mindstella.shared.state import SessionState

logger = logging.getLogger("serve")

# 常駐サーバーの待ち受けのアドレス（画面の URL に使用する）
LISTEN_HOST = "127.0.0.1"

# 許可するホスト名・起動時のフック・終了時のフックを読み込む環境変数の名前
ALLOWED_HOSTS_ENV = "MINDSTELLA_ALLOWED_HOSTS"
START_HOOK_ENV = "MINDSTELLA_PREVIEW_START_HOOK"
STOP_HOOK_ENV = "MINDSTELLA_PREVIEW_STOP_HOOK"

# 外の入口の登録を確認するフックを受ける環境変数
CHECK_HOOK_ENV = "MINDSTELLA_PREVIEW_CHECK_HOOK"

# `Origin` で許可するホスト名を受けるスキーム
ORIGIN_SCHEMES = ("https", "http")

# 書き換えのマーカーを作り直す間隔（秒）
POLL_INTERVAL_SEC = 0.25

# 通知が無いままこの秒数が過ぎたら保つための行を送信する
KEEPALIVE_SEC = 15

# 書き換えのマーカーに含める `files/` のファイルの拡張子（小文字で比べる）。
# 取り込み先になるテキストだけを持ち、書き出しの間に大きさが変わり続ける動画・音声・画像を含めない
WATCHED_FILE_SUFFIXES: tuple[str, ...] = (".md", ".markdown", ".txt")

# テキストの配信の 404 の `type`（ファイルが無い・範囲の外 / テキストとして読めない）
_TEXT_NOT_FOUND_TYPE = "urn:mindstella:problem:file-not-found"
_TEXT_NOT_TEXT_TYPE = "urn:mindstella:problem:not-text"

# 書き込む要求の本文を読み込む上限（バイト）。`Content-Length` がこれを超えたら読み込まずに 400 にする
MAX_REQUEST_BYTES = 131072

# POST /api/transcriptions の本文を読み込む上限（非機能要件「録音の大きさの上限」）
MAX_AUDIO_BYTES = 80_000_000

# 受ける音声の Content-Type の頭
_AUDIO_TYPE_PREFIX = "audio/"

# GET で文字起こしの可否を返却するパス
TRANSCRIPTION_PATH = "/api/transcription"

# POST で音声を受けて文字起こしするパス
TRANSCRIPTIONS_PATH = "/api/transcriptions"

# POST で読み込み直しの記録を受け付けるパス（インターフェース定義『読み込み直しの記録の受け付け』）
RELOAD_LOG_PATH = "/api/reload-log"

# 読み込み直しの記録の 1 回の送信の大きさの上限（バイト。非機能要件「読み込み直しの記録の 1 回の送信の大きさの上限」）。超えたら本文を受信せずに 413
RELOAD_LOG_REQUEST_LIMIT = 52428

# 読み込み直しの記録 1 件の大きさの上限（バイト。非機能要件「読み込み直しの記録 1 件の大きさの上限」）
RELOAD_LOG_ENTRY_LIMIT = 1024

# 読み込み直しの記録で受けるメディアタイプ（`sendBeacon` は `text/plain` で送信する）
_RELOAD_LOG_MEDIA_TYPES = frozenset({"application/json", "text/plain"})

# 読み込み直しの記録 1 件が持つキー
_RELOAD_LOG_KEYS = frozenset({"page_id", "seq", "at", "event", "phase", "recording_id", "detail"})

# 読み込み直しの記録の `event` の形
_RELOAD_LOG_EVENT_PATTERN = re.compile(r"^[a-z_]{1,64}$")

# 読み込み直しの記録の `phase` の値
_RELOAD_LOG_PHASES = frozenset({"recording", "paused", "transcribing", None})


# レビュー中のコメント・まとめて送信する・下書きのパス
COMMENTS_PATH = "/api/comments"
SEND_PATH = "/api/comments/send"
DRAFTS_PATH = "/api/drafts"

# スレッドの読み取りと、スレッド 1 件の状態の書き換え（`/api/threads/{id}`）のパス
THREADS_PATH = "/api/threads"

# スレッド 1 件の利用者の既読にするインターフェース（`/api/threads/{id}/seen`）の、`{id}` の後ろ
_SEEN_SUFFIX = "/seen"

# 保存待ちの編集の読み取り・追加と、1 件の取り消し（`/api/edits/{id}`）のパス
EDITS_PATH = "/api/edits"

# 保存待ちの編集をまとめて保存するパス
EDITS_SAVE_PATH = "/api/edits/save"

# 記録の取得と書き換えの通知のパス
_RECORDS_PATH = "/api/records"
_EVENTS_PATH = "/api/events"
# 画面の MindStella のセッションの状態と、画面からの再起動
SESSION_PATH = "/api/session"

# 使用中のアカウントの利用枠のパス
SESSION_USAGE_PATH = "/api/session/usage"
# 適用されている CLAUDE.md の一覧の読み取り（後ろに `/{id}` を続けると本文の読み取り）
CLAUDE_MD_PATH = "/api/claude-md"
# 外部の資料の直コミットの可否の読み取りのパスの、資料の ID の前と後ろ
_EXTERNAL_DOCS_PREFIX = "/api/external-docs/"
_COMMIT_CHECK_SUFFIX = "/commit-check"
SESSION_RESTART_PATH = "/api/session/restart"
# 画面からのワークスペースの再オープン
REOPEN_PATH = "/api/reopen"

# 配信が画面を返却するパス（ワークスペースのパスの頭より後ろ）。画面の URL はこのパスで終わる
PAGE_PATH = "/"

# 前の画面の URL のパス（`/w/{workspace}` より後ろ）。このパスと、`/spa/` で始まるパスは search を残して `PAGE_PATH` へリダイレクトする
OLD_PAGE_PATHS = ("/mindstella.html", "/spa")

# 画面のビルドの出力の資産を返却するパスの頭
ASSETS_PATH = "/assets"

# 全てのワークスペースの画面と、画面が呼ぶ経路の頭（`/w/{workspace}`）
PREVIEW_PREFIX = "/w"

# プレビューのフォルダの中の、画面のビルドの出力のフォルダの名前
SPA_DIR = "spa"

# 設定の既定の書き換えと、設定の再読み込みのパス
_CONFIG_DISPLAY_PATH = "/api/config/display"
PRESETS_PATH = "/api/presets"

# 画面からのお気に入りの登録・解除の受け付け
FAVORITES_PATH = "/api/favorites"
_CONFIG_RELOAD_PATH = "/api/config/reload"

# JSON・HTML・問題の応答の `Content-Type`
_JSON_TYPE = "application/json; charset=utf-8"
_HTML_TYPE = "text/html; charset=utf-8"
PROBLEM_TYPE = "application/problem+json; charset=utf-8"

# SPA の出力のファイルの拡張子ごとの `Content-Type`（表に無い拡張子は `application/octet-stream`）
SPA_TYPES = {
    ".html": _HTML_TYPE,
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
}

# 書き込む要求が持つべきメディアタイプ
_REQUEST_JSON_TYPE = "application/json"

# 書き換えの通知の応答の `Content-Type`
_EVENT_STREAM_TYPE = "text/event-stream"

# 記録の応答の `ETag` に使用する、本文の SHA-256 の先頭の文字数
_ETAG_DIGEST_LENGTH = 32

# 記録の応答を gzip で圧縮する際のレベル（配信先は端末の中か手元の端末で、大きさより圧縮の時間を優先する）
GZIP_LEVEL = 1

# 弱い `ETag` の頭
_WEAK_ETAG_PREFIX = "W/"


@dataclass(frozen=True, slots=True, kw_only=True)
class _CachedRecords:
    """保持した記録の応答。"""

    # 圧縮する前の本文
    body: bytes
    # gzip で圧縮した本文
    gzip_body: bytes
    # 弱い `ETag`（`W/"{SHA-256 の先頭 32 文字}"`）
    etag: str


class RecordsCache:
    """1 つの配信が持つ、組み立てた記録の応答。常駐サーバーの再起動では持ち越さない。"""

    def __init__(self, *, gate: BuildGate | None = None) -> None:
        """空の保持で始める。"""
        # 変更の検知との排他（変更の検知と書き換えの通知が同じものを使用する）
        self.gate = gate or BuildGate()
        self._cached: _CachedRecords | None = None
        # 捨てた回数。組み立てている間に捨てられた応答を保持しないために比べる
        self._generation = 0
        # 要求ごとのスレッドから触るため、触る間だけ取る鍵
        self._guard = threading.Lock()
        # 重なった要求の組み立てを 1 回にまとめる（キーは捨てた回数）
        self._flight = SingleFlight[int, _CachedRecords]()

    def get_or_build(
        self, build: Callable[[], tuple[dict[str, object], bool]], prepare: Callable[[], None] | None = None
    ) -> _CachedRecords:
        """保持した応答があれば返却し、無ければ `build` で記録を読み込んで作り、保持してよければ保持して返却する。重なった呼び出しは 1 回の `build` の結果を分け合う。

        `prepare` は、組み立てる場合のみ、変更の検知との排他を取る前に呼ぶ。
        """
        with self._guard:
            cached = self._cached
            generation = self._generation
        # 保持した応答がある: 読み込まずに返却する
        if cached is not None:
            return cached
        return self._flight.run(generation, lambda: self._build(build, prepare, generation))

    def _build(
        self,
        build: Callable[[], tuple[dict[str, object], bool]],
        prepare: Callable[[], None] | None,
        generation: int,
    ) -> _CachedRecords:
        """直前の実行が保持した応答があれば返却し、無ければ組み立てて、保持してよければ保持する。"""
        with self._guard:
            cached = self._cached
        if cached is not None:
            return cached
        if prepare is not None:
            prepare()
        # 組み立ての間は変更の検知を待たせ、CPU を取り合わないようにする
        with self.gate.building():
            data, cacheable = build()
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            digest = hashlib.sha256(body).hexdigest()[:_ETAG_DIGEST_LENGTH]
            built = _CachedRecords(
                body=body, gzip_body=gzip.compress(body, GZIP_LEVEL), etag=f'{_WEAK_ETAG_PREFIX}"{digest}"'
            )
        # 保持しないと返した応答（配信元につながらなかった外部の資料か、確定していない mdmark の ref を含む）: 次の要求で作り直させる
        if not cacheable:
            return built
        with self._guard:
            # 組み立てている間に捨てられていない: 保持する（捨てられていれば旧中身のため保持しない）
            if self._generation == generation:
                self._cached = built
        return built

    def discard(self) -> None:
        """保持した応答を捨て、次の要求で作り直させる。"""
        with self._guard:
            self._cached = None
            self._generation += 1


class SettingsHolder:
    """1 つの配信が持つ、最後に検査に通った `config.yaml` の中身と、再読み込みの回数。"""

    def __init__(self, settings: Settings) -> None:
        """初めの設定を受け取り、回数を 0 にする。"""
        self._settings: Settings = settings
        # 再読み込みで差し替えた回数。書き換えのマーカーに混ぜ、ファイルが変わらない再読み込みでも通知する
        self._revision = 0
        # 要求ごとのスレッドから触るため、触る間だけ取る鍵
        self._guard = threading.Lock()

    def current(self) -> Settings:
        """最後に検査に通った設定を返却する。"""
        with self._guard:
            return self._settings

    def accept(self, settings: Settings) -> None:
        """記録の取得が検査に通した設定に差し替える（回数は進めない）。"""
        with self._guard:
            self._settings = settings

    def reload(self, settings: Settings) -> None:
        """再読み込みで設定を差し替え、回数を 1 進める。"""
        with self._guard:
            self._settings = settings
            self._revision += 1

    def revision(self) -> int:
        """再読み込みの回数を返却する。"""
        with self._guard:
            return self._revision


class Revision:
    """1 つの配信が持つ変更の回数（画面から開き直した回数・外部の資料のブランチが変わった回数）。書き換えの通知のマーカーに混ぜる。"""

    def __init__(self) -> None:
        """回数を 0 にする。"""
        self._count = 0
        # 要求ごとのスレッドから触るため、触る間だけ取る鍵
        self._guard = threading.Lock()

    def bump(self) -> None:
        """回数を 1 進める。"""
        with self._guard:
            self._count += 1

    def current(self) -> int:
        """今の回数を返却する。"""
        with self._guard:
            return self._count


@dataclass(frozen=True, slots=True, kw_only=True)
class SessionAccess:
    """画面からの MindStella のセッションの操作。配信は『セッションの管理』を import せず、ここにある関数のみを呼ぶ。"""

    # ワークスペースの ID とフォルダから、画面の MindStella のセッションの状態の応答を返却する
    status: Callable[[str, Path], dict[str, object]]
    # ワークスペースの ID・切り替え先のアカウント・会話を引き継ぐかから、契機 api で再起動を依頼してステータスコードと応答を返却する（ApiError を送出する）
    restart: Callable[[str, str | None, bool | None], tuple[int, dict[str, object]]]
    # ワークスペースの ID から、開き直して `{id, reopened, closed}` を返却する（ApiError を送出する）
    reopen: Callable[[str], dict[str, object]]
    # ワークスペースの ID から、使用中のアカウントの利用枠の応答を返却する（ApiError を送出する。None なら利用枠は全て null）
    usage: Callable[[str], dict[str, object]] | None = None
    # セッションの記録とワークスペースのフォルダから、状態のフォルダの書き換えでは分からない変化のマーカーを返却する（None なら通知の契機に加えない）
    mark: Callable[[SessionState | None, Path], str] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ServeContext:
    """要求のエンドポイントが使用する、配っているワークスペースと待ち受けの値。"""

    root: Path
    # 常駐サーバーの待ち受けのポート（`check_host`・`check_origin` と画面の URL に使用する）
    port: int
    # プロセスの中の書き換えの鍵
    write_lock: threading.Lock
    # 最後に検査に通った設定
    settings: SettingsHolder
    # 雛形のフォルダ
    preview_dir: Path = PREVIEW_DIR
    # 許可するホスト名（`check_host`・`check_origin` に引き渡す）
    allowed_hosts: frozenset[str] = frozenset()
    # ワークスペースごとの Claude Code への入力の宛先（None ならまとめて送信した後に入力しない）
    input_targets: InputTargets | None = None
    # 文字起こしのインターフェース（None なら文字起こしの可否は stopped）
    transcriber: Transcriber | None = None
    # ワークスペースの ID（画面のパスに使用する）
    workspace_id: str = ""
    # 組み立てた記録の応答
    records_cache: RecordsCache = field(default_factory=RecordsCache)
    # 常駐サーバーの状態のフォルダ（session.json の書き換えで event: session を送信する。None なら送信しない）
    state_root: Path | None = None
    # 画面からの MindStella のセッションの操作（None なら状態は none、再起動は 404）
    sessions: SessionAccess | None = None
    # 受け取ったフォルダの絶対パス（シンボリックリンクを解決しない。None なら root）
    given_root: Path | None = None
    # 画面からの開き直しの回数（`event: session` のマーカーに混ぜる）
    session_revision: Revision = field(default_factory=Revision)
    # project-index のポート（外部の資料の取得に使用する）
    project_index_port: int = field(default_factory=lambda: config_defaults.defaults().project_index_port)
    # 外部の資料の取得の結果の保持（配信の台帳が持つ 1 つを全ての配信の文脈で共有する）
    external_cache: ExternalResultCache = field(default_factory=ExternalResultCache)
    # 外部の資料のブランチが変わった回数（書き換えの通知のマーカーに混ぜる）
    external_revision: Revision = field(default_factory=Revision)

    def find_claude_md(self) -> Sequence[ClaudeMdFile]:
        """このワークスペースのセッションに適用されている CLAUDE.md を検索する。"""
        return claude_md_finder(root=self.root, state_root=self.state_root, workspace_id=self.workspace_id)()


@dataclass(frozen=True, slots=True, kw_only=True)
class ExternalAccess:
    """環境変数から読み込んだ、許可するホスト名と起動時・終了時・確認用のフック。どれも無ければ今と同じ動きになる。"""

    # 許可するホスト名（小文字）
    allowed_hosts: frozenset[str] = frozenset()
    # 起動時のフックのコマンドと引数（空なら呼ばない）
    start_hook: tuple[str, ...] = ()
    # 終了時のフックのコマンドと引数（空なら呼ばない）
    stop_hook: tuple[str, ...] = ()
    # 外の入口の登録を確認するフックのコマンドと引数（空なら確認しない）
    check_hook: tuple[str, ...] = ()
    # 真なら起動時・終了時のフックを呼ばずに記録し、登録も確認しない（隔てた起動）
    skip_hooks: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class Response:
    """処理の関数が返却する、書き込む前の応答。"""

    status: int
    content_type: str
    body: bytes
    # リダイレクトの宛先（リダイレクトの応答だけが持つ）
    location: str | None = None
    # 既定（`Content-Type`・`Cache-Control: no-store`）に加える・上書きするヘッダー
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True, kw_only=True)
class EventBaseline:
    """書き換えの通知が、最初の比較で前の値にするマーカーの組。"""

    # 書き換えのマーカー
    signature: str
    # MindStella のセッションの状態のマーカー（状態のフォルダが無ければ None）
    session: str | None


class PreviewRegistry:
    """このプロセスが配っているワークスペースを絶対パスごとに 1 つ（配信の文脈）持ち、ワークスペースの ID でも引けるようにする。待ち受けは持たない。"""

    def __init__(
        self,
        write_lock: threading.Lock,
        *,
        port: int,
        external: ExternalAccess | None = None,
        transcriber: Transcriber | None = None,
        input_targets: InputTargets | None = None,
        state_root: Path | None = None,
        public_url: str | None = None,
        sessions: SessionAccess | None = None,
        project_index_port: int | None = None,
    ) -> None:
        """ツールと共有する書き換えの鍵と、常駐サーバーのポートと、外から閲覧する設定（無ければ空）と文字起こしと入力の宛先の台帳と状態のフォルダを受け取り、空の台帳を作る。

        状態のフォルダを引き渡すと、配り始めるたびにそのワークスペースの変更の検知を始める。
        """
        self._servers: dict[Path, ServeContext] = {}
        self._by_id: dict[str, Path] = {}
        self._detectors: dict[Path, ChangeDetector] = {}
        self._state_root = state_root
        self._write_lock = write_lock
        self._port = port
        # 変更の検知が用語集を書き込み、外部の資料を取得する project-index のポート
        self._project_index_port = (
            config_defaults.defaults().project_index_port if project_index_port is None else project_index_port
        )
        # CLAUDE.md の Git の管理の判定の上限の秒数（配り始める配信の文脈へ引き渡す）
        # 外部の資料の取得の結果の保持（配り始める配信の文脈へ引き渡す）
        self._external_cache = ExternalResultCache()
        self._external = ExternalAccess() if external is None else external
        # ワークスペースごとの Claude Code への入力の宛先（配信の文脈へ引き渡す。配る前に受けたセッションも持つ）
        self._input_targets = InputTargets() if input_targets is None else input_targets
        # 文字起こしのインターフェース（配信の文脈へ引き渡す）
        self._transcriber = transcriber
        # 画面の公開 URL の基底（末尾の `/` は除いた値。None なら 127.0.0.1 の URL）
        self._public_url = public_url
        # 画面からの MindStella のセッションの操作（起動する配信の文脈へ引き渡す）
        self._sessions = sessions
        # 台帳を触る間だけ取る鍵（フックの中から同じスレッドで呼び直されても戻れるよう、再入できる鍵）
        self._guard = threading.RLock()
        # 起動時のフックと確認用のフックの呼び出しと、外の入口の登録の管理（隔てた起動ではどちらも呼ばない）
        enabled = not self._external.skip_hooks
        self._hooks = PreviewHooks(
            port=port,
            start_command=self._external.start_hook if enabled else (),
            check_command=self._external.check_hook if enabled else (),
        )
        # 配っていないワークスペースの ID の配信を再開する関数（`set_resumer` で受ける。受けるまでは None）
        self._resumer: Callable[[str], bool] | None = None

    def start(self, root: Path) -> tuple[str, bool]:
        """そのワークスペースを配り始め、画面の URL と今配り始めたかを返却する。配っていればその URL を返却する。

        同じ ID の別のフォルダを配っていて、そのフォルダに同じ ID の記録が無ければ（フォルダを移した）、
        前のフォルダの配信をやめてから root を配る。
        """
        key = root.resolve()
        with self._guard:
            existing = self._servers.get(key)
        # 配っている: その URL を返却する（検査しない・フックを呼ばない）
        if existing is not None:
            return self._url(existing.workspace_id), False
        # 起動時のフックを呼ばない: 前のフックを待たない
        if not self._hooks.has_start_hook:
            return self._start_new(key, root)
        workspace_id = workspace_id_of(key)
        # 前の確認とフックが終わるのを待ってから配り始める（鍵を持つ処理が台帳の鍵を取るため、台帳の鍵の外で待つ）
        self._hooks.acquire(workspace_id)
        started = False
        try:
            url, started = self._start_new(key, root)
        finally:
            # 配り始めなかった: 起動時のフックを呼んでいないので、ここで鍵を放す（呼んだときは終わりを待つスレッドが放す）
            if not started:
                self._hooks.release(workspace_id)
        return url, started

    def _start_new(self, key: Path, root: Path) -> tuple[str, bool]:
        """start の本体。起動時のフックがあれば、確認とフックの鍵を取った状態で呼ぶ。"""
        with self._guard:
            moved = self._take_moved(key)
        # 前のフォルダの変更の検知と終了時のフックは、鍵の外で止める・呼ぶ
        if moved is not None:
            self._release(*moved)
        with self._guard:
            existing = self._servers.get(key)
            # 待っている間にほかの呼び出しが配り始めた: その URL を返却する
            if existing is not None:
                return self._url(existing.workspace_id), False
            workspace_id = workspace_id_of(key)
            served = self._by_id.get(workspace_id)
            # 同じ ID の別のフォルダを配っている: 配らない
            if served is not None:
                msg = f"ワークスペースの ID が配っている別のフォルダと重なります: {workspace_id}（{served}）"
                raise WorkspaceIdConflictError(msg)
            # 配る前に config.yaml を検査する（合わなければ配らない）
            settings, problems = check_settings(key)
            if problems:
                raise build_mismatch_error(problems)
            context = ServeContext(
                root=key,
                port=self._port,
                write_lock=self._write_lock,
                settings=SettingsHolder(settings),
                allowed_hosts=self._external.allowed_hosts,
                input_targets=self._input_targets,
                transcriber=self._transcriber,
                workspace_id=workspace_id,
                state_root=self._state_root,
                sessions=self._sessions,
                given_root=Path(os.path.abspath(root)),
                project_index_port=self._project_index_port,
                external_cache=self._external_cache,
            )
            self._servers[key] = context
            self._by_id[workspace_id] = key
            # 配っている間は、読み込んだ YAML を保持する
            hold_workspace(key)
            url = self._url(workspace_id)
            logger.info("ワークスペースを配り始めた: %s %s", key, url)
            # そのワークスペースの変更の検知を始める
            if self._state_root is not None:
                detector = ChangeDetector(
                    key,
                    self._state_root,
                    self._write_lock,
                    enter_notice=wiring.notice_entry(self._input_targets),
                    has_background_work=wiring.has_background_work,
                    on_changed=context.records_cache.discard,
                    project_index_port=self._project_index_port,
                    gate=context.records_cache.gate,
                )
                detector.start()
                self._detectors[key] = detector
            # 配り始めた直後に起動時のフックを呼び、終了を待たずに裏で見守る
            if self._hook_command("start", key):
                self._hooks.run_start(workspace_id, self._hook_target("start", context))
            return url, True

    def _take_moved(self, key: Path) -> tuple[ServeContext, ChangeDetector | None] | None:
        """key と同じ ID の別のフォルダを配っていて、そのフォルダに同じ ID の記録が無ければ、台帳から除外して返却する（鍵を取って呼ぶ）。"""
        if key in self._servers:
            return None
        workspace_id = workspace_id_of(key)
        served = self._by_id.get(workspace_id)
        # 同じ ID の記録が前のフォルダに残っている（コピー・クローン）か、配っていない: 除外しない
        if served is None or _has_record_of(served, workspace_id):
            return None
        del self._by_id[workspace_id]
        logger.info("移す前のフォルダを配るのをやめる: %s → %s", served, key)
        return self._servers.pop(served), self._detectors.pop(served, None)

    def _release(self, context: ServeContext, detector: ChangeDetector | None) -> None:
        """台帳から除外したワークスペースの変更の検知を止め、読み込みの結果を破棄し、終了時のフックを呼ぶ（鍵の外で呼ぶ）。"""
        if detector is not None:
            detector.stop()
        release_workspace(context.root)
        command = self._hook_command("stop", context.root)
        if command:
            preview_hooks.watch_hook(self._run_stop_hook(command, context), self._hook_target("stop", context))

    def context_of(self, workspace_id: str) -> ServeContext | None:
        """ワークスペースの ID で配信の文脈を引く。配っていなければ None。"""
        with self._guard:
            root = self._by_id.get(workspace_id)
            return None if root is None else self._servers.get(root)

    def set_resumer(self, resumer: Callable[[str], bool]) -> None:
        """配っていない ID の配信を再開する関数を受ける（台帳は常駐サーバーの文脈より先に作るため、文脈を作った後に受ける）。"""
        with self._guard:
            self._resumer = resumer

    def resume(self, workspace_id: str) -> ServeContext | None:
        """配っていないワークスペースの ID の配信を再開する関数で配り始め、配信の文脈を返却する。再開できなければ None。"""
        # 関数の呼び出しは鍵の外で行う（配り始める start が同じ鍵を取るため）
        with self._guard:
            resumer = self._resumer
        # 再開する関数を持たない: 再開しない
        if resumer is None:
            return None
        # 再開できない: 配らない
        if not resumer(workspace_id):
            return None
        return self.context_of(workspace_id)

    def url_of(self, root: Path) -> str | None:
        """そのワークスペースを配っていれば画面の URL を、配っていなければ None を返却する（配り始めない）。"""
        with self._guard:
            context = self._servers.get(root.resolve())
        return None if context is None else self._url(context.workspace_id)

    def url_of_id(self, workspace_id: str) -> str | None:
        """ワークスペースの ID で、配っていれば画面の URL を、配っていなければ None を返却する（配り始めない）。"""
        context = self.context_of(workspace_id)
        return None if context is None else self._url(context.workspace_id)

    def ensure_registered(self, workspace_id: str, *, wait_sec: float | None = None) -> Registration:
        """配っているワークスペースの外の入口の登録を確認し、無ければ起動時のフックを呼び直す。"""

        def target_of() -> HookTarget | None:
            """配っていれば、起動時のフックの対象を返却する。"""
            context = self.context_of(workspace_id)
            return None if context is None else self._hook_target("start", context)

        return self._hooks.ensure_registered(workspace_id, target_of, wait_sec=wait_sec)

    def wait_start_hook(self, workspace_id: str) -> Registration:
        """配り始めたときの起動時のフックの終わりを待ち、結果を返却する。"""
        return self._hooks.wait_start(workspace_id)

    def start_registration_watch(self, stop: threading.Event) -> threading.Thread | None:
        """外の入口の登録の見回りを始める。登録を確認しない設定なら始めずに None を返却する。"""
        if not self._hooks.can_check:
            return None

        def served_ids() -> list[str]:
            """配っているワークスペースの ID を返却する。"""
            with self._guard:
                return list(self._by_id)

        # 鍵を取れないワークスペースは、待たずにその回を飛ばす
        return preview_hooks.start_registration_watch(
            served_ids, lambda workspace_id: self.ensure_registered(workspace_id, wait_sec=0), stop
        )

    def listing(self) -> list[dict[str, object]]:
        """配っているワークスペースと画面の URL を、ワークスペースの絶対パスの昇順で返却する。"""
        with self._guard:
            servers = sorted(self._servers.items())
        return [{"workspace": str(root), "url": self._url(context.workspace_id)} for root, context in servers]

    def discard_records(self, root: Path) -> None:
        """そのワークスペースを配っていれば、保持した記録の応答を捨てる（配っていなければ何もしない）。"""
        with self._guard:
            context = self._servers.get(root.resolve())
        if context is not None:
            context.records_cache.discard()

    def external_targets(self) -> dict[tuple[str, str], list[Path]]:
        """配っているワークスペースの外部の資料を、配信元・ブランチ → それを指す資料を持つワークスペースにまとめて返却する。"""
        with self._guard:
            roots = list(self._servers)
        targets: dict[tuple[str, str], list[Path]] = {}
        for root in roots:
            for item in read_kind_items(root, "docs"):
                ref = ExternalRef.of(as_item(item, "docs"))
                if ref is None:
                    continue
                listed = targets.setdefault((ref.source, ref.ref), [])
                # 同じワークスペースの同じブランチの資料は 1 回だけ並べる
                if root not in listed:
                    listed.append(root)
        return targets

    def external_changed(self, source: str, ref: str) -> None:
        """外部の資料のブランチが変わったとき、その取得の結果と、そのブランチを指す配信の記録の応答を捨てて通知させる。"""
        self._external_cache.discard_branch(source, ref)
        roots = self.external_targets().get((source, ref), [])
        with self._guard:
            contexts = [self._servers[root] for root in roots if root in self._servers]
        for context in contexts:
            context.records_cache.discard()
            context.external_revision.bump()

    def discard_external(self, root: Path, ref: ExternalRef) -> None:
        """外部の資料の登録・登録の解除の後に、そのワークスペースのその文書の取得の結果を捨てる。"""
        self._external_cache.discard(root.resolve(), ref)

    def remember_session(self, root: Path, session: Session) -> None:
        """そのワークスペースの Claude Code への入力の宛先を、ツールを呼んだセッションにする。"""
        self._input_targets.remember(root, session)

    def stop_workspace(self, workspace_id: str) -> None:
        """ワークスペースの ID が一致するワークスペースを配るのをやめ、変更の検知を止める。無ければ何もしない。"""
        # 鍵の中では台帳から除外して手元に取るだけにし、フックと停止は鍵の外で呼ぶ
        with self._guard:
            root = self._by_id.pop(workspace_id, None)
            context = None if root is None else self._servers.pop(root, None)
            detector = None if root is None else self._detectors.pop(root, None)
        # 配っていない: 何もしない
        if context is None:
            return
        self._release(context, detector)

    def stop_all(self, *, deadline: float | None = None) -> None:
        """配っているワークスペースごとに終了時のフックを呼び、台帳を空にする。2 回呼んでも 2 回目は何もしない。

        `deadline`（`time.monotonic` の値）を過ぎたら、フックと通知の送信を待たない。
        """
        # 鍵の中では台帳を空にして手元に取るだけにし、フックと停止は鍵の外で呼ぶ
        with self._guard:
            taken = list(self._servers.values())
            self._servers = {}
            self._by_id = {}
            detectors = list(self._detectors.values())
            self._detectors = {}
        for detector in detectors:
            detector.stop()
        for context in taken:
            release_workspace(context.root)
        # 全てのフックを起動してから、まとめて終了と失敗の通知の送信を待つ
        hooks: list[tuple[subprocess.Popen[bytes] | None, HookTarget]] = []
        for context in taken:
            command = self._hook_command("stop", context.root)
            if command:
                hooks.append((self._run_stop_hook(command, context), self._hook_target("stop", context)))
        if hooks:
            preview_hooks.wait_hooks(hooks, stop_deadline=deadline)

    def _hook_command(self, kind: notify.HookKind, root: Path) -> tuple[str, ...]:
        """種類のフックのコマンドを返却する。隔てた起動ではコマンドがあっても呼ばずに記録し、空を返却する。"""
        command = self._external.start_hook if kind == "start" else self._external.stop_hook
        # 隔てた起動: 本番のゲートウェイへ届かないよう、フックを呼ばずに記録する
        if command and self._external.skip_hooks:
            logger.info("mindstella.preview.hook_skipped kind=%s name=%s", kind, root.name)
            return ()
        return command

    def _run_stop_hook(
        self, command: tuple[str, ...], context: ServeContext
    ) -> subprocess.Popen[bytes] | None:
        """そのワークスペースの終了時のフックを起動する（鍵の外で呼ぶ）。"""
        return preview_hooks.run_hook(command, self._port, context.root.name, page_path(context.workspace_id))

    def _hook_target(self, kind: notify.HookKind, context: ServeContext) -> HookTarget:
        """配信の文脈から、フックの対象と通知に使用する名前と URL を作る。"""
        summary = context.settings.current().get("summary")
        title = str(summary).strip() if summary else ""
        return HookTarget(
            kind=kind,
            name=context.root.name,
            path=page_path(context.workspace_id),
            title=title or context.root.name,
            url=self._url(context.workspace_id),
        )

    def _url(self, workspace_id: str) -> str:
        """ワークスペースの画面の URL を組み立てる。公開 URL の基底があればそれを使用する。"""
        if self._public_url is not None:
            return f"{self._public_url}{page_path(workspace_id)}"
        return f"http://{LISTEN_HOST}:{self._port}{page_path(workspace_id)}"


def _has_record_of(folder: Path, workspace_id: str) -> bool:
    """folder に workspace_id の記録（`.mindstella/config.yaml`）が残っていれば真を返却する。"""
    return (records_root(folder) / SETTINGS_FILE).is_file() and workspace_id_of(folder) == workspace_id


def page_path(workspace_id: str) -> str:
    """ワークスペースの画面のパス（`/w/{パーセントエンコードした ID}/`）を返却する。"""
    return f"{PREVIEW_PREFIX}/{quote(workspace_id, safe='')}{PAGE_PATH}"


class PreviewEndpoint:
    """常駐サーバーの経路 `/w/{workspace}` と `/w/{workspace}/{rest:path}` に登録する Starlette のエンドポイント。

    ワークスペースの ID で配信の文脈を引き、メソッドとパスで処理の関数へ振り分け、返った応答を Starlette の応答にする。
    同期の処理の関数はスレッドで呼ぶ。
    """

    def __init__(self, registry: PreviewRegistry) -> None:
        """配信の台帳を受け取る。"""
        self._registry = registry

    async def __call__(self, request: Request) -> StarletteResponse:
        """配信の文脈を引き、`Host` を確認し、メソッドとパスで処理の関数へ振り分ける。"""
        workspace = cast("str", request.path_params["workspace"])
        context = self._registry.context_of(workspace)
        # 配っていないワークスペース: 配信の再開を試みる
        if context is None:
            context = await run_in_threadpool(self._registry.resume, workspace)
        # 再開できないワークスペース
        if context is None:
            return _to_starlette(problem_response(HTTPStatus.NOT_FOUND, "配っていないワークスペースです"))
        # 接続先が合わない
        if not check_host(request.headers.get("host"), context.port, allowed_hosts=context.allowed_hosts):
            return _to_starlette(problem_response(HTTPStatus.FORBIDDEN, "接続先が合いません"))
        base = f"{PREVIEW_PREFIX}/{quote(workspace, safe='')}"
        rest = request.path_params.get("rest")
        # `/w/{workspace}`: 末尾に `/` を付けてリダイレクトする
        if rest is None:
            return _to_starlette(_redirect_response(_with_search(f"{base}{PAGE_PATH}", request)))
        path = f"/{rest}"
        handlers = {
            "GET": self._get,
            "POST": self._post,
            "PUT": self._put,
            "PATCH": self._patch,
            "DELETE": self._delete,
        }
        # HEAD を受けるのはファイルの配信のみ
        if request.method == "HEAD" and path.startswith(FILES_PATH):
            return await self._send_file(context, path.removeprefix(FILES_PATH), request)
        handler = handlers.get(request.method)
        if handler is None:
            return _to_starlette(problem_response(HTTPStatus.METHOD_NOT_ALLOWED, f"メソッドを受けません: {request.method}"))
        response = await handler(request, context, path, base)
        # 画面の保存・書き込み: 書き込んだファイルを次の記録の取得で再読み込みさせる（読み込み直しの記録はワークスペースを書き換えない）
        if request.method != "GET" and not (request.method == "POST" and path == RELOAD_LOG_PATH):
            context.records_cache.discard()
        return response

    async def _get(self, request: Request, context: ServeContext, path: str, base: str) -> StarletteResponse:
        """画面・資産・ファイル・記録・書き換えの通知・コメント・スレッド・編集・文字起こしの可否へ振り分ける。"""
        origin = request.headers.get("origin")
        if path == PAGE_PATH or path.startswith(f"{ASSETS_PATH}/"):
            return await _call(lambda: spa_response(context.preview_dir / SPA_DIR, path))
        # 前の画面の URL: search を残して画面へリダイレクトする
        if path in OLD_PAGE_PATHS or path.startswith(f"{OLD_PAGE_PATHS[1]}/"):
            return _to_starlette(_redirect_response(_with_search(f"{base}{PAGE_PATH}", request)))
        if path.startswith(FILES_PATH):
            return await self._send_file(context, path.removeprefix(FILES_PATH), request)
        if path.startswith(TEXT_PATH):
            return await self._send_text(context, path.removeprefix(TEXT_PATH))
        if path == _EVENTS_PATH:
            return await self._stream(request, context)
        if path == SESSION_PATH:
            return await _call(lambda: session_response(context))
        if path == SESSION_USAGE_PATH:
            return await _call(lambda: session_usage_response(context))
        if path == CLAUDE_MD_PATH:
            return await _call(lambda: claude_md_list_response(context))
        if path.startswith(f"{CLAUDE_MD_PATH}/"):
            return await _call(lambda: claude_md_response(context, path.removeprefix(f"{CLAUDE_MD_PATH}/")))
        simple = {
            _RECORDS_PATH: lambda: records_response(
                context,
                if_none_match=request.headers.get("if-none-match"),
                accept_encoding=request.headers.get("accept-encoding"),
            ),
            COMMENTS_PATH: lambda: comments_response(context.root),
            THREADS_PATH: lambda: threads_response(context.root),
            EDITS_PATH: lambda: edits_response(context.root),
            TRANSCRIPTION_PATH: lambda: transcription_response(context, origin=origin),
        }
        checked_id = _commit_check_id_of(path)
        if checked_id is not None:
            return await _call(lambda: commit_check_response(context, checked_id))
        call = simple.get(path)
        if call is None:
            return _to_starlette(problem_response(HTTPStatus.NOT_FOUND, f"パスがありません: {path}"))
        return await _call(call)

    async def _post(self, request: Request, context: ServeContext, path: str, base: str) -> StarletteResponse:
        """設定の再読み込み・保存待ちの編集・既読・コメント・まとめて送信する・文字起こしへ振り分ける。"""
        origin = request.headers.get("origin")
        seen_thread_id = _seen_thread_id_of(path)
        if path == _CONFIG_RELOAD_PATH:
            return await _call(lambda: reload_response(context, origin=origin))
        if path == SESSION_RESTART_PATH:
            length = _content_length(request)
            # 上限を超える: 本文を読み込まずに断る
            if length is not None and length > MAX_REQUEST_BYTES:
                return _to_starlette(
                    problem_response(
                        HTTPStatus.BAD_REQUEST, f"本文は {MAX_REQUEST_BYTES} バイトまでです"
                    )
                )
            restart_body = await request.body() if length else b""
            return await _call(
                lambda: session_restart_response(context, origin=origin, body=restart_body)
            )
        if path == REOPEN_PATH:
            return await _call(lambda: reopen_response(context, origin=origin))
        if path == EDITS_SAVE_PATH:
            return await _call(lambda: edits_save_response(context, origin=origin))
        if path == EDITS_PATH:
            # CLAUDE.md の本文全体を受けるため、大きさの上限を設けない
            return await _write(
                request,
                context,
                lambda root, data: _edit_added(add_edit(root, data, find_claude_md=context.find_claude_md)),
                HTTPStatus.CREATED,
                max_bytes=None,
            )
        if seen_thread_id is not None:
            return await _call(lambda: seen_response(context, seen_thread_id, origin=origin))
        if path == COMMENTS_PATH:
            return await _write(
                request,
                context,
                lambda root, data: _added_body(
                    *add_comment(
                        root,
                        data,
                        external_body=_external_body_of(context),
                        find_claude_md=context.find_claude_md,
                    )
                ),
                HTTPStatus.CREATED,
            )
        if path == SEND_PATH:
            # 書き換えの鍵を解除した後に、追加した書き込みを Claude Code へ入力する
            return await _write(
                request,
                context,
                lambda root, data: _sent_body(
                    *send_comments(
                        root,
                        data,
                        on_written=accept_written,
                        external_body=_external_body_of(context),
                        find_claude_md=context.find_claude_md,
                    )
                ),
                HTTPStatus.CREATED,
                after=lambda body: _entered_body(context, body),
            )
        if path == PRESETS_PATH:
            return await _write(request, context, create_preset_from_preview, HTTPStatus.CREATED)
        if path == FAVORITES_PATH:
            return await _write(request, context, set_favorite_from_preview, HTTPStatus.OK)
        if path == TRANSCRIPTIONS_PATH:
            return await self._transcribe(request, context)
        if path == RELOAD_LOG_PATH:
            return await self._reload_log(request, context)
        return _to_starlette(problem_response(HTTPStatus.NOT_FOUND, f"パスがありません: {path}"))

    async def _reload_log(self, request: Request, context: ServeContext) -> StarletteResponse:
        """本文の長さを確認して受信し、読み込み直しの記録の受け付けへ引き渡す。"""
        length = _content_length(request)
        # 長さが無い: 本文を受信せずに断る
        if length is None:
            return _to_starlette(
                problem_response(HTTPStatus.BAD_REQUEST, f"本文の長さが要ります（{RELOAD_LOG_REQUEST_LIMIT} バイトまで）")
            )
        # 上限を超える: 本文を受信せずに断る
        if length > RELOAD_LOG_REQUEST_LIMIT:
            return _to_starlette(
                problem_response(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, f"本文は {RELOAD_LOG_REQUEST_LIMIT} バイトまでです")
            )
        body = await request.body()
        return await _call(
            lambda: reload_log_response(
                context,
                content_type=request.headers.get("content-type"),
                origin=request.headers.get("origin"),
                body=body,
            )
        )

    async def _put(self, request: Request, context: ServeContext, path: str, base: str) -> StarletteResponse:
        """下書き・設定の既定へ振り分ける。"""
        if path == DRAFTS_PATH:
            return await _write(
                request,
                context,
                lambda root, data: save_draft(root, data, find_claude_md=context.find_claude_md),
                HTTPStatus.NO_CONTENT,
            )
        if path == _CONFIG_DISPLAY_PATH:
            return await _write(request, context, update_display, HTTPStatus.OK)
        return _to_starlette(problem_response(HTTPStatus.NOT_FOUND, f"パスがありません: {path}"))

    async def _patch(self, request: Request, context: ServeContext, path: str, base: str) -> StarletteResponse:
        """レビュー中のコメント 1 件の書き換えとスレッド 1 件の状態の書き換えへ振り分ける。"""
        comment_id = _comment_id_of(path)
        thread_id = _thread_id_of(path)
        if comment_id is not None:
            return await _write(
                request,
                context,
                lambda root, data: _updated_body(update_comment(root, comment_id, data)),
                HTTPStatus.OK,
            )
        if thread_id is not None:
            return await _write(
                request, context, lambda root, data: patch_thread_status(root, thread_id, data), HTTPStatus.OK
            )
        return _to_starlette(problem_response(HTTPStatus.NOT_FOUND, f"パスがありません: {path}"))

    async def _delete(self, request: Request, context: ServeContext, path: str, base: str) -> StarletteResponse:
        """レビュー中のコメント 1 件と保存待ちの編集 1 件の削除へ振り分ける。"""
        origin = request.headers.get("origin")
        comment_id = _comment_id_of(path)
        edit_id = _edit_id_of(path)
        if comment_id is not None:
            return await _call(lambda: delete_response(context, origin=origin, comment_id=comment_id))
        if edit_id is not None:
            return await _call(lambda: edit_delete_response(context, origin=origin, edit_id=edit_id))
        return _to_starlette(problem_response(HTTPStatus.NOT_FOUND, f"パスがありません: {path}"))

    async def _send_file(self, context: ServeContext, sub_path: str, request: Request) -> StarletteResponse:
        """ワークスペースのファイルを解決し、200・206・304・416 で本文を分けて返却する（HEAD は本文を付けない）。解決できなければ 404。"""
        path = resolve_file(context.root / FILES_DIR, sub_path)
        # フォルダの外部・無い・フォルダは、パスを含めずに 404 にする
        if path is None:
            return _to_starlette(
                problem_response(HTTPStatus.NOT_FOUND, "ファイルがありません"), FILE_SECURITY_HEADERS
            )
        try:
            plan = plan_file(
                path,
                FileRequest(
                    range=request.headers.get("range"),
                    version=request.query_params.get("v"),
                    if_none_match=request.headers.get("if-none-match"),
                    if_modified_since=request.headers.get("if-modified-since"),
                    if_range=request.headers.get("if-range"),
                ),
            )
        except OSError:
            # 解決した後に削除された
            return _to_starlette(
                problem_response(HTTPStatus.NOT_FOUND, "ファイルがありません"), FILE_SECURITY_HEADERS
            )
        # 304 は本文も Content-Length も持たない
        if plan.status == HTTPStatus.NOT_MODIFIED:
            return StarletteResponse(status_code=plan.status, headers={"Content-Type": plan.content_type, **dict(plan.headers)})
        headers = {"Content-Type": plan.content_type, "Content-Length": str(plan.length)}
        headers.update(dict(plan.headers))
        # HEAD: 同じステータスとヘッダーで、本文を持たない
        if request.method == "HEAD":
            return StarletteResponse(status_code=plan.status, headers=headers)
        return StreamingResponse(iterate_in_threadpool(_file_chunks(plan)), status_code=plan.status, headers=headers)

    async def _send_text(self, context: ServeContext, sub_path: str) -> StarletteResponse:
        """ワークスペースの `docs/`・`files/` のテキストを解決して本文を返却する。解決できない・テキストでないときは 404、大きすぎるときは 413。"""
        not_found = _to_starlette(
            _typed_problem(HTTPStatus.NOT_FOUND, "ファイルがありません", _TEXT_NOT_FOUND_TYPE), FILE_SECURITY_HEADERS
        )
        path = resolve_text(context.root, sub_path)
        # 範囲の外・無い・フォルダは、パスを含めずに 404 にする
        if path is None:
            return not_found
        try:
            result = await run_in_threadpool(read_text, path)
        except OSError:
            # 解決した後に削除された
            return not_found
        # UTF-8 として読めない（画像・動画など）: 無いファイルと別の type の 404
        if result.kind == "not_text":
            return _to_starlette(
                _typed_problem(HTTPStatus.NOT_FOUND, "テキストとして読めないファイルです", _TEXT_NOT_TEXT_TYPE),
                FILE_SECURITY_HEADERS,
            )
        # 大きさの上限を超える: 中身を読まずに 413
        if result.kind == "too_large":
            return _to_starlette(
                problem_response(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "ファイルが大きすぎます"), FILE_SECURITY_HEADERS
            )
        headers = {"Content-Type": "text/plain; charset=utf-8", **dict(TEXT_HEADERS)}
        return StarletteResponse(content=result.text.encode("utf-8"), status_code=HTTPStatus.OK, headers=headers)

    async def _stream(self, request: Request, context: ServeContext) -> StarletteResponse:
        """比較の起点を読み込んでから、`text/event-stream` で画面が閉じるまで書き換えを通知し続ける。起点を読み込めなければ 500。"""
        session_signature = _session_signature(context)
        claude_md_watch = ClaudeMdWatch(context.root, context.state_root, context.workspace_id)

        def _signature(root: Path) -> str:
            """書き換えのマーカー。再読み込みはファイルが変わらなくても通知するため、回数をマーカーに混ぜる。"""
            return (
                f"{workspace_signature(root)}|settings:{context.settings.revision()}"
                f"|external:{context.external_revision.current()}|claude-md:{claude_md_watch.signature()}"
            )

        def _read_baseline() -> EventBaseline:
            """今のマーカーを比較の起点にする。"""
            return EventBaseline(
                signature=_signature(context.root),
                session=None if session_signature is None else session_signature(),
            )

        # 応答を返却した後の書き換えが起点に含まれないよう、読み込み終えるまで応答を返却しない
        try:
            baseline = await run_in_threadpool(_read_baseline)
        except OSError as error:
            # 起点を読み込めない: 見張りを起動せずに 500 を返却する
            logger.exception(
                "mindstella.serve.events_baseline_failed workspace=%s",
                context.workspace_id,
                extra={"workspace": context.workspace_id, "reason": str(error)},
            )
            return _to_starlette(
                problem_response(HTTPStatus.INTERNAL_SERVER_ERROR, f"書き換えの通知を開始できません: {error}")
            )
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[bytes] = asyncio.Queue()
        closed = threading.Event()

        def _write(chunk: bytes) -> None:
            """画面が閉じていれば書き出しをやめさせ、閉じていなければキューへ引き渡す。"""
            if closed.is_set():
                msg = "画面が閉じました"
                raise BrokenPipeError(msg)
            loop.call_soon_threadsafe(queue.put_nowait, chunk)

        def _sleep(seconds: float) -> None:
            """次の見張りまで待つ。待つ間に画面が閉じたら書き出しをやめさせる。"""
            if closed.wait(seconds):
                msg = "画面が閉じました"
                raise BrokenPipeError(msg)

        def _watch() -> None:
            """画面が閉じるまで書き換えを見張る。"""
            try:
                # 接続がある間は、変更の検知が、画面の要求による組み立てを先に始めさせる
                with context.records_cache.gate.connected():
                    stream_events(
                        context.root,
                        _write,
                        baseline,
                        sleep=_sleep,
                        signature=_signature,
                        on_changed=context.records_cache.discard,
                        session_signature=session_signature,
                    )
            except (BrokenPipeError, ConnectionResetError):
                return

        watcher = threading.Thread(target=_watch, name=f"mindstella-events-{context.workspace_id}", daemon=True)
        watcher.start()

        async def _chunks() -> AsyncIterator[bytes]:
            """キューの片を順に返却し、画面が閉じたら見張りを終わらせる。"""
            try:
                while True:
                    try:
                        async with asyncio.timeout(POLL_INTERVAL_SEC):
                            chunk = await queue.get()
                    except TimeoutError:
                        if await request.is_disconnected():
                            return
                        continue
                    yield chunk
            finally:
                closed.set()

        # media_type で引き渡すと charset が付くため、ヘッダーで引き渡す
        return StreamingResponse(
            _chunks(), headers={"Content-Type": _EVENT_STREAM_TYPE, "Cache-Control": "no-store"}
        )

    async def _transcribe(self, request: Request, context: ServeContext) -> StarletteResponse:
        """音声の本文を上限まで数えながら読み込み、文字起こしの受け付けへ引き渡す。上限を超えたら 413。"""
        too_large = problem_response(
            HTTPStatus.REQUEST_ENTITY_TOO_LARGE, f"録音が大きすぎます（{MAX_AUDIO_BYTES} バイトまで）"
        )
        length = _content_length(request)
        # 長さが分かる: 読み込む前に上限と比べる
        if length is not None and length > MAX_AUDIO_BYTES:
            return _to_starlette(too_large)
        chunks: list[bytes] = []
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > MAX_AUDIO_BYTES:
                return _to_starlette(too_large)
            chunks.append(chunk)
        body = b"".join(chunks)
        return await _call(
            lambda: transcribe_response(
                context,
                content_type=request.headers.get("content-type"),
                origin=request.headers.get("origin"),
                body=body,
            )
        )


def _file_chunks(plan: FilePlan) -> Iterator[bytes]:
    """計画の範囲のファイルの中身を、書き出しの単位ごとに読み込んでは返却する（全体を読み込まない。接続が切れたら読み込むのをやめる）。"""
    remaining = plan.length
    if remaining == 0:
        return
    # 先読みのバッファを持たず、書き出しの単位だけを読み込む
    with plan.path.open("rb", buffering=0) as stream:
        stream.seek(plan.start)
        while remaining > 0:
            chunk = stream.read(min(FILE_WRITE_CHUNK, remaining))
            # 書き出す途中でファイルが縮んだ
            if not chunk:
                return
            remaining -= len(chunk)
            yield chunk


def _content_length(request: Request) -> int | None:
    """`Content-Length` を整数で返却する（無い・整数でない・負のときは None）。"""
    text = request.headers.get("content-length")
    if text is None:
        return None
    try:
        length = int(text)
    except ValueError:
        return None
    return length if length >= 0 else None


async def _call(make: Callable[[], Response]) -> StarletteResponse:
    """同期の処理の関数をスレッドで呼び、返った応答を Starlette の応答にする。"""
    return _to_starlette(await run_in_threadpool(make))


async def _write(
    request: Request,
    context: ServeContext,
    handle: Callable[[Path, dict[str, object]], dict[str, object] | tuple[dict[str, object], int] | None],
    status: int,
    *,
    after: Callable[[dict[str, object]], dict[str, object]] | None = None,
    max_bytes: int | None = MAX_REQUEST_BYTES,
) -> StarletteResponse:
    """本文の長さと形式・送信元を確認して読み込み、書き込む受け付けの関数へ引き渡して応答にする。after は鍵を解除した後に呼ぶ処理、max_bytes は本文の上限（None なら設けない）。"""
    length = _content_length(request)
    # 長さが無いか、上限を超える: 本文を読み込まずに断る
    if length is None or (max_bytes is not None and length > max_bytes):
        limit = "" if max_bytes is None else f"（{max_bytes} バイトまで）"
        return _to_starlette(problem_response(HTTPStatus.BAD_REQUEST, f"本文の長さが要ります{limit}"))
    content_type, origin = request.headers.get("content-type"), request.headers.get("origin")
    # 形式か送信元が合わない: 本文を読み込まずに断る
    rejected = _write_rejection(context, content_type=content_type, origin=origin)
    if rejected is not None:
        return _to_starlette(rejected)
    body = await request.body()
    return await _call(
        lambda: write_response(
            context,
            content_type=content_type,
            origin=origin,
            body=body,
            handle=handle,
            status=status,
            after=after,
        )
    )


def _to_starlette(response: Response, extra_headers: tuple[tuple[str, str], ...] = ()) -> StarletteResponse:
    """処理の関数が返却した応答を、記録させない Starlette の応答にする（extra_headers を加える）。"""
    headers = {"Content-Type": response.content_type, "Cache-Control": "no-store"}
    headers.update(response.headers)
    headers.update(dict(extra_headers))
    # リダイレクトの応答は宛先を持つ
    if response.location is not None:
        headers["Location"] = response.location
    # 204・304 は本文を持たない
    body = b"" if response.status in (HTTPStatus.NO_CONTENT, HTTPStatus.NOT_MODIFIED) else response.body
    return StarletteResponse(content=body, status_code=response.status, headers=headers)


def host_part(value: str) -> str:
    """`Host` か `Origin` の `netloc` から、末尾の `:{数字}` を除外して小文字にしたホスト名を返却する。"""
    head, separator, tail = value.rpartition(":")
    # 最後の `:` より後ろが全て数字: ポートを除外する
    if separator and tail.isdigit():
        value = head
    return value.lower()


def check_host(host: str | None, port: int, *, allowed_hosts: frozenset[str]) -> bool:
    """`Host` が `127.0.0.1:{ポート}`・`localhost:{ポート}` か、ポートを除外したホスト名が許可するホスト名かを返却する。"""
    # 無い: 合わない
    if host is None:
        return False
    if host.lower() in {f"{LISTEN_HOST}:{port}", f"localhost:{port}"}:
        return True
    return host_part(host) in allowed_hosts


def check_origin(origin: str | None, port: int, *, allowed_hosts: frozenset[str]) -> bool:
    """`Origin` が無いか、配信の URL と同じか、許可するホスト名の https / http かを返却する。"""
    # 無い（同じ送信元からの要求など）: 通す
    if origin is None:
        return True
    if origin in {f"http://{LISTEN_HOST}:{port}", f"http://localhost:{port}"}:
        return True
    try:
        parts = urlsplit(origin)
    except ValueError:
        # URL として分けられない送信元は合わない
        return False
    return parts.scheme in ORIGIN_SCHEMES and host_part(parts.netloc) in allowed_hosts


def load_external_access(
    environ: Mapping[str, str], *, public_host: str | None = None, skip_hooks: bool = False
) -> ExternalAccess:
    """環境変数から許可するホスト名とフックを読み込み、公開 URL のホスト名も加えた `ExternalAccess` を返却する。"""
    allowed: set[str] = set()
    # 公開 URL のホスト名は、MINDSTELLA_ALLOWED_HOSTS に重ねて記載しなくても受ける
    if public_host is not None:
        allowed.add(public_host.lower())
    for element in environ.get(ALLOWED_HOSTS_ENV, "").split(","):
        name = element.strip().lower()
        # 空の要素は捨てる
        if not name:
            continue
        # スキーム・ポート・パスを含む要素は、ホスト名として使用できない
        if ":" in name or "/" in name:
            logger.warning("許可するホスト名に使えない値を外した: %s", name)
            continue
        allowed.add(name)
    return ExternalAccess(
        allowed_hosts=frozenset(allowed),
        start_hook=_split_hook(environ, START_HOOK_ENV),
        stop_hook=_split_hook(environ, STOP_HOOK_ENV),
        check_hook=_split_hook(environ, CHECK_HOOK_ENV),
        skip_hooks=skip_hooks,
    )


def _split_hook(environ: Mapping[str, str], key: str) -> tuple[str, ...]:
    """環境変数 key のフックのコマンドをシェルの記載方法で分ける。分けられなければ空にする。"""
    try:
        return tuple(shlex.split(environ.get(key, "")))
    except ValueError as error:
        logger.warning("フックのコマンドを分けられない: %s（%s）", key, error)
        return ()


def problem_response(status: int, detail: str) -> Response:
    """RFC 9457 の `application/problem+json` の応答を作る。"""
    problem = {
        "type": "about:blank",
        "title": HTTPStatus(status).phrase,
        "status": int(status),
        "detail": detail,
    }
    return Response(
        status=int(status),
        content_type=PROBLEM_TYPE,
        body=json.dumps(problem, ensure_ascii=False).encode("utf-8"),
    )


def _typed_problem(status: int, detail: str, problem_type: str) -> Response:
    """`type` に problem_type を持つ `application/problem+json` の応答を作る（ほかのキーは problem_response と同じ）。"""
    problem = as_dict(cast("object", json.loads(problem_response(status, detail).body)))
    problem["type"] = problem_type
    return Response(
        status=int(status),
        content_type=PROBLEM_TYPE,
        body=json.dumps(problem, ensure_ascii=False).encode("utf-8"),
    )


def session_response(context: ServeContext) -> Response:
    """画面の MindStella のセッションの状態を返却する。操作が無ければ none を返却する。"""
    # 画面からのセッションの操作を持たない（MCP のツールだけで配っている）
    if context.sessions is None:
        body: dict[str, object] = {
            "status": "none",
            "last_error": None,
            "waiting": 0,
            "warnings": [],
            "account": None,
            "specified_account": None,
            "closed": False,
            "background_tasks": [],
            "session_crons": [],
            "unidentified": False,
            "activity": "stopped",
            "balancer_account": None,
            "context": None,
            "model": None,
            "current_work": None,
            "tmux": None,
        }
    else:
        try:
            body = context.sessions.status(context.workspace_id, context.root)
        except ApiError as error:
            return problem_response(error.status, error.detail)
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        body=json.dumps(body, ensure_ascii=False).encode("utf-8"),
    )


def session_usage_response(context: ServeContext) -> Response:
    """使用中のアカウントの利用枠を返却する。操作が無ければ、どちらも null を返却する。"""
    usage = None if context.sessions is None else context.sessions.usage
    try:
        body = {"five_hour": None, "seven_day": None} if usage is None else usage(context.workspace_id)
    except ApiError as error:
        return problem_response(error.status, error.detail)
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        body=json.dumps(body, ensure_ascii=False).encode("utf-8"),
    )


def claude_md_list_response(context: ServeContext) -> Response:
    """適用されている CLAUDE.md を検索し、本文を除いた一覧を返却する。書き換えの鍵は取らない。"""
    files = with_git_tracked(context.find_claude_md(), timeout=wait_limits.sec("claude_md.git"))
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        body=json.dumps({"files": [claude_md_record(file) for file in files]}, ensure_ascii=False).encode("utf-8"),
    )


def claude_md_response(context: ServeContext, file_id: str) -> Response:
    """適用されている CLAUDE.md の 1 件と本文（参照できなければ null）を返却する。書き換えの鍵は取らない。"""
    # 指定された値からパスを組み立てず、検索し直した一覧から選ぶ
    found = [file for file in context.find_claude_md() if file.id == file_id]
    if not found:
        return problem_response(HTTPStatus.NOT_FOUND, "適用されている CLAUDE.md にありません")
    [file] = with_git_tracked(found, timeout=wait_limits.sec("claude_md.git"))
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        body=json.dumps({"file": claude_md_record(file), "content": file.text}, ensure_ascii=False).encode("utf-8"),
    )


def commit_check_response(context: ServeContext, item_id: str) -> Response:
    """外部の資料を AI が直コミットできない理由（できれば null）を返却する。書き換えの鍵は取らない。"""
    item = next((item for item in read_kind_items(context.root, "docs") if item.get("id") == item_id), None)
    ref = None if item is None else ExternalRef.of(as_item(item, "docs"))
    # 資料が無いか、外部の資料でない
    if ref is None:
        return problem_response(HTTPStatus.NOT_FOUND, f"外部の資料がありません: {item_id}")
    result = check_external_commit(
        ref, port=context.project_index_port, cwd=context.root, cache=context.external_cache
    )
    match result.status:
        case "ok":
            return Response(
                status=HTTPStatus.OK,
                content_type=_JSON_TYPE,
                body=json.dumps({"uncommittable": result.uncommittable}, ensure_ascii=False).encode("utf-8"),
            )
        case "missing" | "no_body":
            return problem_response(HTTPStatus.NOT_FOUND, result.error or "")
        case "unreachable":
            return problem_response(HTTPStatus.BAD_GATEWAY, result.error or "")


def session_restart_response(context: ServeContext, *, origin: str | None, body: bytes) -> Response:
    """送信元を確認し、本文の account・resume を指定して画面からの MindStella のセッションの再起動を受け付ける。"""
    # 別のサイトからの依頼
    if not check_origin(origin, context.port, allowed_hosts=context.allowed_hosts):
        return problem_response(HTTPStatus.FORBIDDEN, "送り元が合いません")
    # 画面からのセッションの操作を持たない
    if context.sessions is None:
        return problem_response(HTTPStatus.NOT_FOUND, "MindStella のセッションがありません")
    request = _restart_request(body)
    # 本文の型が誤り: 再起動を依頼せずに断る
    if request is None:
        return _stage_problem(
            ApiError(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "request",
                "account は空でない文字列か null、resume は真偽か null にしてください",
            )
        )
    account, resume = request
    try:
        status, reply = context.sessions.restart(context.workspace_id, account, resume)
    except ApiError as error:
        return _stage_problem(error)
    return Response(
        status=status,
        content_type=_JSON_TYPE,
        body=json.dumps(
            {"status": reply.get("status"), "warnings": reply.get("warnings", [])},
            ensure_ascii=False,
        ).encode("utf-8"),
    )


def reopen_response(context: ServeContext, *, origin: str | None) -> Response:
    """送信元を確認し、画面からワークスペースを開き直す。開き直したら `event: session` を送信する契機を作る。"""
    # 別のサイトからの依頼
    if not check_origin(origin, context.port, allowed_hosts=context.allowed_hosts):
        return problem_response(HTTPStatus.FORBIDDEN, "送り元が合いません")
    # 画面からのセッションの操作を持たない
    if context.sessions is None:
        return _stage_problem(
            ApiError(HTTPStatus.NOT_FOUND, "workspace", "配っていないワークスペースです")
        )
    try:
        reply = context.sessions.reopen(context.workspace_id)
    except ApiError as error:
        return _stage_problem(error)
    # 開き直した: session.json の有無に依らず画面へ通知する
    if reply.get("reopened"):
        context.session_revision.bump()
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        headers={"Cache-Control": "no-store"},
        body=json.dumps(reply, ensure_ascii=False).encode("utf-8"),
    )


def _restart_request(body: bytes) -> tuple[str | None, bool | None] | None:
    """再起動の本文から account と resume を取り出す。空の本文は両方 None、型が誤りなら None を返却する。"""
    if not body.strip():
        return None, None
    try:
        data = cast("object", json.loads(body))
    except ValueError:
        return None
    if not is_dict(data):
        return None
    account = data.get("account")
    resume = data.get("resume")
    if account is not None and (not isinstance(account, str) or not account):
        return None
    if resume is not None and not isinstance(resume, bool):
        return None
    return account, resume


def _stage_problem(error: ApiError) -> Response:
    """ApiError を、失敗した段階を拡張のメンバー stage に入れた problem+json にする。"""
    problem = as_dict(cast("object", json.loads(problem_response(error.status, error.detail).body)))
    problem["stage"] = error.stage
    return Response(
        status=error.status,
        content_type=PROBLEM_TYPE,
        body=json.dumps(problem, ensure_ascii=False).encode("utf-8"),
    )


def _session_signature(context: ServeContext) -> Callable[[], str] | None:
    """`session.json`・`response.json`・`input-watch.json` の更新日時と大きさに、開き直しの回数とセッションの情報のマーカーをつないだマーカーを返却する関数を作る。状態のフォルダが無ければ None。"""
    if context.state_root is None:
        return None
    folder = state.workspace_dir(context.state_root, context.workspace_id)
    session_mark = None if context.sessions is None else context.sessions.mark
    paths = [folder / name for name in (state.SESSION_FILE, state.RESPONSE_FILE, state.INPUT_WATCH_FILE)]

    state_root = context.state_root
    # 最後に参照できたセッションの記録と、参照した時点の `session.json` のマーカー
    current: SessionState | None = None
    read_mark: str | None = None

    def _read_current(mark: str) -> SessionState | None:
        """セッションの記録を返却する。`session.json` が変わった場合のみ参照し直し、参照できなければ前回の値のままにする。"""
        nonlocal current, read_mark
        if mark == read_mark:
            return current
        read_mark = mark
        try:
            current = state.read_session(state_root, context.workspace_id)
        except (KeyError, OSError, TypeError, ValueError) as error:
            # 記録が壊れているか、参照できない: 送出すると接続中の書き換えの通知が全て止まるため、記録して続ける
            logger.warning(
                "mindstella.serve.session_unreadable workspace=%s reason=%r",
                context.workspace_id,
                error,
                extra={"workspace": context.workspace_id, "reason": repr(error)},
            )
        return current

    def _signature() -> str:
        """状態のバーとセッションの情報が参照する値のマーカー。"""
        file_marks = [_file_mark(path) for path in paths]
        marks = "|".join(file_marks)
        info = "" if session_mark is None else session_mark(_read_current(file_marks[0]), context.root)
        return f"{marks}|reopen:{context.session_revision.current()}|info:{info}"

    return _signature


def _file_mark(path: Path) -> str:
    """ファイルの更新日時と大きさのマーカーを返却する。無ければ `-`。"""
    try:
        stat = path.stat()
    except OSError:
        return "-"
    return f"{stat.st_mtime_ns}:{stat.st_size}"


def _with_search(location: str, request: Request) -> str:
    """要求に search があれば `?{search}` を付けた location を返却する。"""
    query = request.url.query
    return f"{location}?{query}" if query else location


def _redirect_response(location: str) -> Response:
    """本文を持たない 302 で、location へリダイレクトする応答を作る。"""
    return Response(status=HTTPStatus.FOUND, content_type=_HTML_TYPE, body=b"", location=location)


def spa_response(spa_dir: Path, sub_path: str) -> Response:
    """画面のビルドの出力のファイルを返却する。`/` は `index.html`、出力に無いパスと出力の外を指すパスは 404。"""
    base = spa_dir.resolve()
    if sub_path == PAGE_PATH:
        target = base / "index.html"
        if not target.is_file():
            logger.error("画面のビルドの出力がありません: %s", spa_dir)
            return problem_response(HTTPStatus.INTERNAL_SERVER_ERROR, f"画面のビルドの出力がありません（{spa_dir}）")
    else:
        target = (base / unquote(sub_path).lstrip("/")).resolve()
        if not target.is_relative_to(base) or not target.is_file():
            return problem_response(HTTPStatus.NOT_FOUND, f"ファイルがありません: {sub_path}")
    content_type = SPA_TYPES.get(target.suffix, "application/octet-stream")
    return Response(status=HTTPStatus.OK, content_type=content_type, body=target.read_bytes())


def _external_body_of(context: ServeContext) -> ExternalBodyFn:
    """コメントの箇所の確認に指定する、外部の資料の行から配信元の本文を返却する関数を作る。"""

    def _body(item: Item) -> str | None:
        # 外部の資料の行だけが external を持つ
        if "external" not in item:
            return None
        ref = ExternalRef.of(item)
        if ref is None:
            return None
        return external_docs.external_body(
            ref, port=context.project_index_port, cwd=context.root, cache=context.external_cache
        )

    return _body


def records_response(
    context: ServeContext,
    read: Callable[..., dict[str, object]] = read_records,
    *,
    if_none_match: str | None = None,
    accept_encoding: str | None = None,
) -> Response:
    """記録の JSON を返却する。保持した応答があれば読み込まずに使用し、`If-None-Match` が合えば 304、`gzip` を受けるなら圧縮して返却する。"""

    def _fetch(ref: ExternalRef, *, port: int) -> ExternalResult:
        """外部の資料を問い合わせる間のみ、変更の検知との排他を解除する。"""
        with context.records_cache.gate.released():
            return external_docs.fetch_external_body(ref, port=port)

    def _build() -> tuple[dict[str, object], bool]:
        """ワークスペースを読み込み、config.yaml が検査に通れば最後に通った設定を差し替え、外部の資料の本文と状態を追加する。"""
        data = read(
            context.root, sources=wiring.PREVIEW_SOURCES, last_settings=context.settings.current()
        )
        # config.yaml が検査に通った: 最後に通った設定として記録する
        if data.get("settings_problem") is None:
            context.settings.accept(as_settings(data["settings"]))
        add_file_paths(data, context.given_root or context.root)
        # 外部の資料: 保持した結果か取得した結果を追加し、つながらなかった資料を含む応答は保持させない
        docs = data.get(KINDS["docs"].file.removesuffix(".yaml"))
        data["external_docs"], cacheable = resolve_external_docs(
            [as_item(doc, "docs") for doc in docs if is_dict(doc)] if is_list(docs) else [],
            port=context.project_index_port,
            cwd=context.root,
            cache=context.external_cache,
            fetch=_fetch,
        )
        # mdmark の問い合わせの終了を待たずに返却した ref を含む応答も保持させず、次の取得で新しいバージョンにする
        return data, cacheable and is_mdmark_ref_settled(data)

    try:
        cached = context.records_cache.get_or_build(
            _build, lambda: prepare_mdmark_ref(context.settings.current())
        )
    except SchemaMismatchError as error:
        # 読み込めない・スキーマに合わない: 合わない箇所の行を detail にする
        return problem_response(HTTPStatus.UNPROCESSABLE_ENTITY, "\n".join(error.lines))
    except WorkspaceNotFoundError as error:
        # 配っている間に config.yaml が無くなった
        return problem_response(HTTPStatus.UNPROCESSABLE_ENTITY, str(error))
    headers = {"ETag": cached.etag, "Cache-Control": "no-cache", "Vary": "Accept-Encoding"}
    # 画面が持つ応答と同じ: 本文の無い 304
    if if_none_match is not None and etag_matches(if_none_match, cached.etag):
        return Response(status=HTTPStatus.NOT_MODIFIED, content_type=_JSON_TYPE, body=b"", headers=headers)
    # gzip を受ける: 圧縮した本文を返却する
    if _accepts_gzip(accept_encoding):
        return Response(
            status=HTTPStatus.OK,
            content_type=_JSON_TYPE,
            body=cached.gzip_body,
            headers={**headers, "Content-Encoding": "gzip"},
        )
    return Response(status=HTTPStatus.OK, content_type=_JSON_TYPE, body=cached.body, headers=headers)


def _accepts_gzip(accept_encoding: str | None) -> bool:
    """`Accept-Encoding` が `q=0` でない `gzip` を含むかを返却する。"""
    if accept_encoding is None:
        return False
    for part in accept_encoding.split(","):
        coding, _, params = part.strip().partition(";")
        # q=0 は受けない意味
        if coding.strip().lower() == "gzip" and params.replace(" ", "") not in ("q=0", "q=0.0"):
            return True
    return False


def seen_response(context: ServeContext, thread_id: str, *, origin: str | None) -> Response:
    """送信元を確認し、そのスレッドの利用者の未読の書き込みを全て既読にして、既読にした ID を返却する。"""
    # 別のサイトからの書き込み
    if not check_origin(origin, context.port, allowed_hosts=context.allowed_hosts):
        return problem_response(HTTPStatus.FORBIDDEN, "送り元が合いません")
    try:
        require_workspace(context.root)
        thread = next((item for item in load_threads(context.root) if item.id == thread_id), None)
        # 無いスレッド
        if thread is None:
            msg = f"スレッドがありません: {thread_id}"
            raise ThreadNotFoundError(msg)
        # 未読が無い: 鍵を取らず、書き込まずに空を返却する
        if all(post.seen for post in thread.posts):
            seen: list[str] = []
        else:
            # 鍵を取るまでに追加された書き込みも既読にする（画面は書き換えの通知でその書き込みを描く）
            with workspace_lock(context.root, context.write_lock):
                seen = mark_seen(context.root, thread_id)
    except MindmapError as error:
        return error_response(error)
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        body=json.dumps({"id": thread_id, "seen": seen}, ensure_ascii=False).encode("utf-8"),
    )


def reload_response(context: ServeContext, *, origin: str | None) -> Response:
    """config.yaml を検査し、通れば最後に検査に通った設定を差し替えて通知し、通らなければ違う箇所を返却する。"""
    # 別のサイトからの要求
    if not check_origin(origin, context.port, allowed_hosts=context.allowed_hosts):
        return problem_response(HTTPStatus.FORBIDDEN, "送り元が合いません")
    try:
        settings, problems = check_settings(context.root)
    except WorkspaceNotFoundError as error:
        return error_response(error)
    # 検査に通らない: 最後に通った設定のまま、合わない箇所を返却する
    if problems:
        lines = [f"{problem.file}: {problem.key}: {problem.detail}" for problem in problems]
        return problem_response(HTTPStatus.UNPROCESSABLE_ENTITY, "\n".join(lines))
    # 通った: 差し替えて回数を進める（書き換えのマーカーが変わり、開いている画面へ通知が届く）
    context.settings.reload(settings)
    context.records_cache.discard()
    context.external_cache.clear()
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        body=json.dumps({"settings": settings}, ensure_ascii=False).encode("utf-8"),
    )


def reload_log_response(
    context: ServeContext, *, content_type: str | None, origin: str | None, body: bytes
) -> Response:
    """読み込み直しの記録の値を 1 件ずつ確認し、合う記録を状態のフォルダの記録のファイルに追記して件数を返却する。

    ワークスペースの書き換えの鍵は取らない。
    """
    # 別のサイトからの要求
    if not check_origin(origin, context.port, allowed_hosts=context.allowed_hosts):
        return problem_response(HTTPStatus.FORBIDDEN, "送り元が合いません")
    if not _reload_log_type_ok(content_type):
        return problem_response(
            HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "application/json か text/plain（UTF-8）で送ってください"
        )
    try:
        data = cast("object", json.loads(body.decode("utf-8")))
    except ValueError:
        return problem_response(HTTPStatus.BAD_REQUEST, "本文は JSON で送ってください")
    if not is_dict(data):
        return problem_response(HTTPStatus.BAD_REQUEST, "本文は JSON のオブジェクトで送ってください")
    raw_entries = data.get("entries")
    if not is_list(raw_entries) or not raw_entries:
        return problem_response(HTTPStatus.BAD_REQUEST, "entries は 1 件以上の配列で送ってください")
    entries: list[state.ReloadLogEntry] = []
    rejected = 0
    truncated = 0
    for index, raw in enumerate(raw_entries):
        reason = _reload_log_entry_problem(raw)
        # 合わない記録: 除いて数える（値は出さない）
        if reason is not None:
            rejected += 1
            keys = sorted(raw) if is_dict(raw) else []
            logger.warning(
                "mindstella.serve.reload_log_rejected index=%d keys=%s reason=%s",
                index,
                keys,
                reason,
                extra={"index": index, "keys": keys, "reason": reason},
            )
            continue
        fields = as_dict(raw)
        entry = state.ReloadLogEntry(
            page_id=as_str(fields["page_id"]),
            seq=as_int(fields["seq"]),
            at=as_str(fields["at"]),
            event=as_str(fields["event"]),
            phase=cast('Literal["recording", "paused", "transcribing"] | None', fields["phase"]),
            recording_id=as_str_or_none(fields["recording_id"]),
            detail=as_dict(fields["detail"]),
        )
        size = len(json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        # 1 件の上限を超える: detail を置き換える
        if size > RELOAD_LOG_ENTRY_LIMIT:
            entry = dataclasses_replace(entry, detail={"truncated": True})
            truncated += 1
        entries.append(entry)
    appended = 0
    duplicates = 0
    if entries:
        if context.state_root is None:
            return problem_response(HTTPStatus.INTERNAL_SERVER_ERROR, "記録のファイルの場所がありません")
        try:
            result = state.append_reload_log(
                context.state_root,
                context.workspace_id,
                entries,
                received_at=datetime.now(UTC).isoformat(timespec="seconds"),
            )
        except OSError as error:
            path = state.workspace_dir(context.state_root, context.workspace_id) / state.RELOAD_LOG_FILE
            logger.exception(
                "mindstella.serve.reload_log_failed path=%s",
                path,
                extra={"path": str(path), "reason": str(error)},
            )
            return problem_response(HTTPStatus.INTERNAL_SERVER_ERROR, f"記録を書き込めません: {path}: {error}")
        appended = result.appended
        duplicates = result.duplicates
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        body=json.dumps(
            {"appended": appended, "duplicates": duplicates, "truncated": truncated, "rejected": rejected}
        ).encode("utf-8"),
    )


def _reload_log_type_ok(content_type: str | None) -> bool:
    """`Content-Type` が `application/json` か `text/plain` で、`charset` が無いか UTF-8 かを返却する。"""
    media_type, *params = (content_type or "").split(";")
    if media_type.strip().lower() not in _RELOAD_LOG_MEDIA_TYPES:
        return False
    for param in params:
        name, _, value = param.partition("=")
        if name.strip().lower() == "charset" and value.strip().strip('"').lower() not in {"utf-8", "utf8"}:
            return False
    return True


def _reload_log_entry_problem(raw: object) -> str | None:
    """読み込み直しの記録 1 件の値が合わない理由を返却する。合えば None。"""
    if not is_dict(raw):
        return "オブジェクトでない"
    if frozenset(raw) != _RELOAD_LOG_KEYS:
        return "キーが合わない"
    page_id = raw["page_id"]
    if not isinstance(page_id, str):
        return "page_id が UUID でない"
    try:
        uuid.UUID(page_id)
    except (TypeError, ValueError, AttributeError):
        return "page_id が UUID でない"
    seq = raw["seq"]
    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 1:
        return "seq が 1 以上の整数でない"
    at = raw["at"]
    if not isinstance(at, str):
        return "at が文字列でない"
    try:
        datetime.fromisoformat(at[:-1] + "+00:00" if at.endswith("Z") else at)
    except ValueError:
        return "at が日時でない"
    event = raw["event"]
    if not isinstance(event, str) or _RELOAD_LOG_EVENT_PATTERN.fullmatch(event) is None:
        return "event の形が合わない"
    if raw["phase"] not in _RELOAD_LOG_PHASES:
        return "phase の値が合わない"
    recording_id = raw["recording_id"]
    if recording_id is not None and not isinstance(recording_id, str):
        return "recording_id が文字列でない"
    if not is_dict(raw["detail"]):
        return "detail がオブジェクトでない"
    return None


def workspace_signature(root: Path) -> str:
    """確認しているファイルの名前・更新日時（ナノ秒）・大きさをつないだ、書き換えのマーカーを返却する。"""
    names = [
        SETTINGS_FILE,
        *(spec.file for spec in KINDS.values()),
        THREADS_FILE,
        CHANGES_FILE,
        EDITS_FILE,
        FAVORITES_FILE,
    ]
    # 本文と取り込み先（直下の `docs/` の下の全てのファイルと、`files/` の下のテキスト）も、記録のフォルダからの名前で確認する
    records = records_root(root)
    body_dir = body_root(root)
    if body_dir.is_dir():
        names.extend(
            f"../{path.relative_to(root).as_posix()}" for path in body_dir.rglob("*") if path.is_file()
        )
    files_dir = root / FILES_DIR
    if files_dir.is_dir():
        names.extend(
            f"../{path.relative_to(root).as_posix()}"
            for path in files_dir.rglob("*")
            if path.suffix.lower() in WATCHED_FILE_SUFFIXES and path.is_file()
        )
    # 無いファイルも名前を入れる（追加される・削除されるとマーカーが変わる）
    return "|".join(f"{name}:{_file_mark(records / name)}" for name in sorted(names))


def stream_events(
    root: Path,
    write: Callable[[bytes], None],
    baseline: EventBaseline,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    signature: Callable[[Path], str] = workspace_signature,
    duplicates: Callable[[Path], tuple[str, ...] | None] | None = None,
    on_changed: Callable[[], None] | None = None,
    session_signature: Callable[[], str] | None = None,
) -> None:
    """書き換えのマーカーが変わったら（通知する前に on_changed を呼び） `changed` を、重なった ID の集まりは接続ごとの 1 回と変わった場合に `duplicate_ids` を、通知が無いまま一定時間過ぎたら保つ行を書き込み続ける。"""
    last_signature = baseline.signature
    last_written = clock()
    # まだ書き込んでいない（重なりが無いことも、接続ごとに 1 回は通知する）
    last_duplicates: tuple[str, ...] | None = None
    last_session = baseline.session
    read_duplicates = duplicates or _detected_duplicates
    while True:
        sleep(POLL_INTERVAL_SEC)
        current = signature(root)
        found = read_duplicates(root)
        try:
            # 重なった ID を求めていて、集まりが前に書き込んだものと違う: その集まりを通知する
            if found is not None and found != last_duplicates:
                write(f"event: duplicate_ids\ndata: {json.dumps(list(found))}\n\n".encode())
                last_duplicates = found
                last_written = clock()
            if current != last_signature:
                # マーカーが変わった: 保持した記録の応答を捨ててから、変わったことだけを通知する（画面が記録を再読み込みする）
                if on_changed is not None:
                    on_changed()
                write(f"event: changed\ndata: {current}\n\n".encode())
                last_signature = current
                last_written = clock()
            # MindStella のセッションの状態が変わった: 画面に再取得させる
            session_current = None if session_signature is None else session_signature()
            if session_current != last_session:
                write(b"event: session\ndata: {}\n\n")
                last_session = session_current
                last_written = clock()
            elif clock() - last_written >= KEEPALIVE_SEC:
                # 変わらないまま長く経った: つながりを保つ
                write(b": keepalive\n\n")
                last_written = clock()
        except (BrokenPipeError, ConnectionResetError):
            # 画面が閉じた
            return


def _detected_duplicates(root: Path) -> tuple[str, ...] | None:
    """そのワークスペースの変更の検知が最後に求めた重なった ID を返却する（検知が動いていないか、まだ求めていなければ None）。"""
    detector = detector_of(root)
    return None if detector is None else detector.duplicate_ids()


def comments_response(root: Path) -> Response:
    """レビュー中のコメントと下書きをその場で読み込んだ JSON を返却する。"""
    try:
        data = list_review(load_workspace(root))
    except (SchemaMismatchError, WorkspaceNotFoundError) as error:
        return error_response(error)
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        body=json.dumps(data, ensure_ascii=False).encode("utf-8"),
    )


def threads_response(root: Path) -> Response:
    """全てのスレッドをその場で読み込んだ JSON を返却する。"""
    try:
        data = threads_for_preview(load_workspace(root))
    except (SchemaMismatchError, WorkspaceNotFoundError) as error:
        return error_response(error)
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        body=json.dumps(data, ensure_ascii=False).encode("utf-8"),
    )


def edits_response(root: Path) -> Response:
    """保存待ちの編集をその場で読み込んだ JSON を返却する。"""
    try:
        data = list_edits(root)
    except MindmapError as error:
        return error_response(error)
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        body=json.dumps(data, ensure_ascii=False).encode("utf-8"),
    )


def edit_delete_response(context: ServeContext, *, origin: str | None, edit_id: str) -> Response:
    """送信元を確認し、書き換えの鍵を取って保存待ちの編集 1 件を取り消す。"""
    # 別のサイトからの書き込み
    if not check_origin(origin, context.port, allowed_hosts=context.allowed_hosts):
        return problem_response(HTTPStatus.FORBIDDEN, "送り元が合いません")
    try:
        with workspace_lock(context.root, context.write_lock):
            body = delete_edit(context.root, edit_id)
    except MindmapError as error:
        return error_response(error)
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        body=json.dumps(body, ensure_ascii=False).encode("utf-8"),
    )


def edits_save_response(context: ServeContext, *, origin: str | None) -> Response:
    """送信元を確認し、書き換えの鍵を取って保存待ちの編集をまとめて保存する。"""
    # 別のサイトからの書き込み
    if not check_origin(origin, context.port, allowed_hosts=context.allowed_hosts):
        return problem_response(HTTPStatus.FORBIDDEN, "送り元が合いません")
    try:
        with workspace_lock(context.root, context.write_lock):
            body = save_edits(
                context.root,
                on_written=accept_written,
                find_referrers=wiring.find_referrers,
                find_claude_md=context.find_claude_md,
            )
    except MindmapError as error:
        return error_response(error)
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        body=json.dumps(body, ensure_ascii=False).encode("utf-8"),
    )


def patch_thread_status(root: Path, thread_id: str, data: dict[str, object]) -> dict[str, object]:
    """画面からのクローズ・オープンへの戻し・残す指定の付与と解除を、作成者を利用者にして書き込む。"""
    require_workspace(root)
    status = data.get("status")
    reason = data.get("reason")
    if reason is not None and not isinstance(reason, str):
        msg = "reason"
        raise ArgumentError(msg, "文字列を渡してください")
    at = now_utc()
    result = edit_threads(
        root,
        [
            (
                thread_id,
                lambda thread: set_thread_status(
                    thread, status=cast("str", status), reason=reason, author="user", at=at
                ),
            )
        ],
    )[0]
    # 1 件だけの書き換え: 適用できなければ、その理由の応答にする
    if isinstance(result, MindmapError):
        raise result
    return {
        "id": thread_id,
        "status": "open" if status == "keep" else status,
        "kept": result.kept,
        "changed": result.changed,
    }


def _write_rejection(context: ServeContext, *, content_type: str | None, origin: str | None) -> Response | None:
    """書き込む要求の形式と送信元を確認し、受け付けない場合の応答を返却する。受け付ける場合は None。"""
    media_type = (content_type or "").split(";")[0].strip().lower()
    # JSON でない
    if media_type != _REQUEST_JSON_TYPE:
        return problem_response(
            HTTPStatus.UNSUPPORTED_MEDIA_TYPE, f"{_REQUEST_JSON_TYPE} で送ってください"
        )
    # 別のサイトからの書き込み
    if not check_origin(origin, context.port, allowed_hosts=context.allowed_hosts):
        return problem_response(HTTPStatus.FORBIDDEN, "送り元が合いません")
    return None


def write_response(
    context: ServeContext,
    *,
    content_type: str | None,
    origin: str | None,
    body: bytes,
    handle: Callable[[Path, dict[str, object]], dict[str, object] | tuple[dict[str, object], int] | None],
    status: int,
    after: Callable[[dict[str, object]], dict[str, object]] | None = None,
) -> Response:
    """本文の構造と送信元を確認し、書き換えの鍵を取って引き渡した処理を呼び、結果の応答を返却する。after があれば、鍵を解除した後に結果を引き渡して呼び、返った値を応答の本文にする。"""
    rejected = _write_rejection(context, content_type=content_type, origin=origin)
    if rejected is not None:
        return rejected
    try:
        data = cast("object", json.loads(body.decode("utf-8")))
    except ValueError:
        data = None
    # JSON として読み込めないか、オブジェクトでない
    if not is_dict(data):
        return problem_response(
            HTTPStatus.BAD_REQUEST, "本文は JSON のオブジェクトで送ってください"
        )
    try:
        with workspace_lock(context.root, context.write_lock):
            result = handle(context.root, data)
    except MindmapError as error:
        return error_response(error)
    # 結果で成功のステータスコードが変わる処理は、本文とステータスコードの組を返却する
    if isinstance(result, tuple):
        result, status = result
    # 鍵を解除した後の処理がある: 結果を引き渡して、返った値を応答の本文にする
    if after is not None and result is not None:
        result = after(result)
    return Response(
        status=status,
        content_type=_JSON_TYPE,
        body=b""
        if status == HTTPStatus.NO_CONTENT
        else json.dumps(result, ensure_ascii=False).encode("utf-8"),
    )


def delete_response(context: ServeContext, *, origin: str | None, comment_id: str) -> Response:
    """送信元を確認し、書き換えの鍵を取ってコメントを削除し、削除した中身を返却する。"""
    # 別のサイトからの書き込み
    if not check_origin(origin, context.port, allowed_hosts=context.allowed_hosts):
        return problem_response(HTTPStatus.FORBIDDEN, "送り元が合いません")
    try:
        with workspace_lock(context.root, context.write_lock):
            deleted, count = delete_comment(context.root, comment_id)
    except MindmapError as error:
        return error_response(error)
    body = {
        "id": deleted.id,
        "target": deleted.target,
        "loc": None if deleted.loc is None else location_to_dict(deleted.loc),
        "thread": deleted.thread,
        "body": deleted.body,
        "choice": None if deleted.choice is None else {"key": deleted.choice},
        "created": deleted.created,
        "count": count,
    }
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        body=json.dumps(body, ensure_ascii=False).encode("utf-8"),
    )


def error_response(error: MindmapError) -> Response:
    """ツールのエラーの種類からステータスコードを決めて問題の応答にする。"""
    detail = str(error)
    if isinstance(
        error, (CommentInvalidError, SettingsInvalidError, ArgumentError, EditInvalidError)
    ):
        return problem_response(HTTPStatus.BAD_REQUEST, detail)
    if isinstance(
        error, (ItemNotFoundError, CommentNotFoundError, ThreadNotFoundError, EditNotFoundError)
    ):
        return problem_response(HTTPStatus.NOT_FOUND, detail)
    if isinstance(error, CommentConflictError):
        response = problem_response(HTTPStatus.CONFLICT, detail)
        # まとめて送信するでは、合わないコメントを全て返却する
        if error.stale:
            problem = as_dict(cast("object", json.loads(response.body)))
            problem["stale"] = [{"id": item, "reason": reason} for item, reason in error.stale]
            return Response(
                status=response.status,
                content_type=PROBLEM_TYPE,
                body=json.dumps(problem, ensure_ascii=False).encode("utf-8"),
            )
        return response
    if isinstance(
        error,
        (EditConflictError, ConcurrentWriteError, PresetNameTakenError, ThreadKeepRejectedError),
    ):
        return problem_response(HTTPStatus.CONFLICT, detail)
    # 書き込めない編集は、全てを返却する
    if isinstance(error, EditsBlockedError):
        problem = as_dict(cast("object", json.loads(problem_response(HTTPStatus.CONFLICT, detail).body)))
        problem["blocked"] = [
            {"id": entry.id, "reason": entry.reason, "detail": entry.detail, "refs": entry.refs}
            for entry in error.blocked
        ]
        return Response(
            status=HTTPStatus.CONFLICT,
            content_type=PROBLEM_TYPE,
            body=json.dumps(problem, ensure_ascii=False).encode("utf-8"),
        )
    if isinstance(error, (WorkspaceNotFoundError, SchemaMismatchError)):
        return problem_response(HTTPStatus.UNPROCESSABLE_ENTITY, "\n".join([detail, *error.lines]))
    # 書き込めなかった・引き渡された種類のないエラー
    if not isinstance(error, (WriteFailedError, RuleUnreadableError)):
        logger.error("渡された種類のないエラー: %s %s", type(error).__name__, detail)
    return problem_response(HTTPStatus.INTERNAL_SERVER_ERROR, detail)


def _edit_added(added: tuple[dict[str, object], bool]) -> tuple[dict[str, object], HTTPStatus]:
    """保存待ちの編集の追加の本文と、新規に溜めたとき 201・同じ編集の書き換えと除外したとき 200 のステータスコードの組を返却する。"""
    body, created = added
    return body, HTTPStatus.CREATED if created else HTTPStatus.OK


def _added_body(comment: ReviewComment, count: int) -> dict[str, object]:
    """溜めたコメントの応答の本文を作る。"""
    return {"id": comment.id, "created": comment.created, "count": count}


def _sent_body(sent: str, items: list[SentItem]) -> dict[str, object]:
    """まとめて送信した応答の本文を作る。"""
    return {"sent": sent, "items": [asdict(item) for item in items]}


def _entered_body(context: ServeContext, body: dict[str, object]) -> dict[str, object]:
    """まとめて送信した応答の本文に、Claude Code へ入力したか（`entered`）と再起動したか（`restarted`）を追加する。"""
    targets = context.input_targets
    # スレッドへ送信した件数と案の選択の件数
    rows = body.get("items")
    sent = [row for row in rows if is_dict(row)] if is_list(rows) else []
    count = sum(1 for row in sent if row.get("thread") is not None)
    choices = sum(1 for row in sent if row.get("decision") is not None)
    # 宛先の台帳が無い: 入力しない
    if targets is None:
        return {**body, "entered": False, "restarted": False}
    entered, restarted = targets.enter_or_restart(context.root, count, choices=choices)
    return {**body, "entered": entered, "restarted": restarted}


def _updated_body(comment: ReviewComment) -> dict[str, object]:
    """書き換えたコメントの応答の本文を作る。"""
    return {
        "id": comment.id,
        "body": comment.body,
        "loc": None if comment.loc is None else location_to_dict(comment.loc),
        "choice": None if comment.choice is None else {"key": comment.choice},
    }


def _comment_id_of(path: str | None) -> str | None:
    """`/api/comments/{id}` のパスからコメントの ID を取り出す（送信するインターフェースの `send` は ID でない）。"""
    prefix = f"{COMMENTS_PATH}/"
    # 別のパス
    if path is None or not path.startswith(prefix) or path == SEND_PATH:
        return None
    return unquote(path.removeprefix(prefix))


def _thread_id_of(path: str | None) -> str | None:
    """`/api/threads/{id}` のパスからスレッドの ID を取り出す（`id` は `/` を含まない）。"""
    prefix = f"{THREADS_PATH}/"
    # 別のパス
    if path is None or not path.startswith(prefix):
        return None
    thread_id = unquote(path.removeprefix(prefix))
    return thread_id if thread_id and "/" not in thread_id else None


def _edit_id_of(path: str | None) -> str | None:
    """`/api/edits/{id}` のパスから編集の ID を取り出す（`id` は `/` を含まない）。"""
    prefix = f"{EDITS_PATH}/"
    # 別のパス
    if path is None or not path.startswith(prefix):
        return None
    edit_id = unquote(path.removeprefix(prefix))
    return edit_id if edit_id and "/" not in edit_id else None


def _commit_check_id_of(path: str) -> str | None:
    """`/api/external-docs/{id}/commit-check` のパスから資料の ID を取り出す（`id` は `/` を含まない）。"""
    # 別のパス
    if not path.startswith(_EXTERNAL_DOCS_PREFIX) or not path.endswith(_COMMIT_CHECK_SUFFIX):
        return None
    item_id = unquote(path.removeprefix(_EXTERNAL_DOCS_PREFIX).removesuffix(_COMMIT_CHECK_SUFFIX))
    return item_id if item_id and "/" not in item_id else None


def _seen_thread_id_of(path: str | None) -> str | None:
    """`/api/threads/{id}/seen` のパスからスレッドの ID を取り出す（`id` は `/` を含まない）。"""
    prefix = f"{THREADS_PATH}/"
    # 別のパス
    if path is None or not path.startswith(prefix) or not path.endswith(_SEEN_SUFFIX):
        return None
    thread_id = unquote(path.removeprefix(prefix).removesuffix(_SEEN_SUFFIX))
    return thread_id if thread_id and "/" not in thread_id else None


def transcription_response(context: ServeContext, *, origin: str | None) -> Response:
    """文字起こしを使用できるかと理由・プリセットの候補・ワークスペースの文字起こしの設定を返却する。"""
    # 別のサイトからの読み取り
    if not check_origin(origin, context.port, allowed_hosts=context.allowed_hosts):
        return problem_response(HTTPStatus.FORBIDDEN, "送り元が合いません")
    settings_or_error = _transcription_settings(context.root)
    if isinstance(settings_or_error, Response):
        return settings_or_error
    availability = check_availability(context.transcriber)
    payload = {
        "available": availability.available,
        "reason": availability.reason,
        "detail": availability.detail,
        "presets": availability.presets,
        "preset": settings_or_error.get("preset"),
    }
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    )


def transcribe_response(
    context: ServeContext, *, content_type: str | None, origin: str | None, body: bytes
) -> Response:
    """受けた音声を文字起こしのインターフェースへ引き渡し、作成した文字を返却する（ワークスペースを書き換えないので鍵を取らない）。"""
    media_type = (content_type or "").split(";")[0].strip().lower()
    # 音声でない（別のサイトのフォームから送信できる形式を受けない）
    if not media_type.startswith(_AUDIO_TYPE_PREFIX):
        return problem_response(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "録音した音声で送ってください")
    # 別のサイトからの送信
    if not check_origin(origin, context.port, allowed_hosts=context.allowed_hosts):
        return problem_response(HTTPStatus.FORBIDDEN, "送り元が合いません")
    if not body:
        return problem_response(HTTPStatus.BAD_REQUEST, "録音が空です")
    settings_or_error = _transcription_settings(context.root)
    if isinstance(settings_or_error, Response):
        return settings_or_error
    # 配信が文字起こしを持たない: 届かないと同じに扱う
    if context.transcriber is None:
        return _unavailable_response("stopped")
    try:
        text = context.transcriber.transcribe(
            body, content_type or media_type, preset=settings_or_error.get("preset")
        )
    except TranscriberStoppedError as error:
        logger.warning("文字起こしできなかった: %s %s", type(error).__name__, error)
        return _unavailable_response("stopped")
    except TranscriberUnsupportedError as error:
        logger.warning("文字起こしできなかった: %s %s", type(error).__name__, error)
        return _unavailable_response("unsupported")
    except TranscriptionFailedError as error:
        logger.warning("文字起こしできなかった: %s %s", type(error).__name__, error)
        return problem_response(HTTPStatus.BAD_GATEWAY, FAILED_DETAIL)
    except TranscriptionTimeoutError as error:
        logger.warning("文字起こしできなかった: %s %s", type(error).__name__, error)
        return problem_response(HTTPStatus.GATEWAY_TIMEOUT, FAILED_DETAIL)
    return Response(
        status=HTTPStatus.OK,
        content_type=_JSON_TYPE,
        body=json.dumps({"text": text}, ensure_ascii=False).encode("utf-8"),
    )


def _transcription_settings(root: Path) -> TranscriptionSettings | Response:
    """config.yaml を検査して transcription を返却する。読み込めない・スキーマに合わなければ 422 の応答を返却する。"""
    try:
        settings, problems = check_settings(root)
    except WorkspaceNotFoundError as error:
        return problem_response(HTTPStatus.UNPROCESSABLE_ENTITY, str(error))
    if problems:
        return error_response(build_mismatch_error(problems))
    return settings.get("transcription") or {}


def _unavailable_response(reason: UnavailableReason) -> Response:
    """使用できない理由を本文の reason に追加した 503 の応答を作る。"""
    problem = as_dict(cast("object", json.loads(
        problem_response(HTTPStatus.SERVICE_UNAVAILABLE, UNAVAILABLE_DETAILS[reason]).body
    )))
    problem["reason"] = reason
    return Response(
        status=HTTPStatus.SERVICE_UNAVAILABLE,
        content_type=PROBLEM_TYPE,
        body=json.dumps(problem, ensure_ascii=False).encode("utf-8"),
    )
