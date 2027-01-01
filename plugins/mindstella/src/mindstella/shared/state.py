"""常駐サーバーの状態のフォルダ（ワークスペースの ID の一覧・MindStella のセッション・追加の MCP とプラグイン）を読み書きする。"""

from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import json
import logging
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

import yaml

from mindstella.shared.store import (
    as_dict,
    as_int,
    as_list,
    as_str,
    as_str_or_none,
    is_dict,
    is_list,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence

logger = logging.getLogger("mindstella.state")

# `XDG_STATE_HOME` の下に配置するフォルダの名前
STATE_DIR_NAME = "mindstella"

# ワークスペースの ID の一覧
IDS_FILE = "workspaces.yaml"

# `workspaces/{ID}/` の下の MindStella のセッション
SESSION_FILE = "session.json"

# `workspaces/{ID}/` の下の、取り込んでいない送信の入力の状況
INPUT_WATCH_FILE = "input-watch.json"

# `workspaces/{ID}/` の下の、起動メッセージが届いたかの記録
FIRST_MESSAGE_FILE = "first-message.json"

# `workspaces/{ID}/` の下の、許可の確認画面についての判断の記録
PERMISSION_DIALOG_FILE = "permission-dialog.json"

# 許可の一覧の前回の内容と、通知待ちの変更
ALLOWLIST_RECORD_FILE = "allowed-operations.json"

# `workspaces/{ID}/` の下の、最後の応答の終わりと待っている作業
RESPONSE_FILE = "response.json"

# `workspaces/{ID}/` の下の、途切れた応答の再開の状況
RESPONSE_FAILURE_FILE = "response-failure.json"

# `workspaces/{ID}/` の下の追加の MCP・プラグイン・追加のシステムプロンプト
LAUNCH_FILE = "launch.json"

# `workspaces/{ID}/` の下の重ねたシステムプロンプト（起動のたびに上書きする）
SYSTEM_PROMPT_FILE = "system-prompt.md"

# `workspaces/{ID}/` の下の、ペインのコマンドを包んだシェルが書き出す終了コード
PANE_EXIT_FILE = "pane-exit"

# `workspaces/{ID}/` の下のアカウントの指定
ACCOUNT_FILE = "account.json"

# ワークスペースごとのフォルダを配置するフォルダ
WORKSPACES_DIR = "workspaces"

# 鍵のファイルの名前の後ろに付ける文字列
_LOCK_SUFFIX = ".lock"

# `workspaces/{ID}/` の下の読み込み直しの記録（1 行 1 件の JSON）
RELOAD_LOG_FILE = "reload-log.jsonl"

# `reload-log.jsonl` の大きさの上限（バイト。非機能要件「読み込み直しの記録のファイルの大きさの上限」）
RELOAD_LOG_SIZE_LIMIT = 5242880


@dataclass(frozen=True)
class SessionState:
    """`session.json` の MindStella のセッション。"""

    session: str
    # running・restarting・stopping・stopped・crashed
    status: str
    started_at: str
    # SessionStart のフックが入れる Claude Code の session_id（入るまで None）
    claude_session_id: str | None = None
    pane: str | None = None
    # ペインの tmux のサーバーのソケット（SessionStart のフックが `TMUX` から入れる）
    socket: str | None = None
    pid: int | None = None
    pid_started_at: str | None = None
    # UserPromptSubmit から Stop・StopFailure までの応答の途中か
    responding: bool = False
    # 停止を待つ上限を過ぎ、最後の書き込みを待っているか
    pending_write: bool = False
    # API で停止かクローズを受けた後か（コメントをペインへ貼らない）
    close_pending: bool = False
    # 最後の停止に失敗した段階と理由
    last_error: str | None = None
    # Claude Code が使用する設定のフォルダの絶対パス（SessionStart のフックが入れる）
    claude_config_dir: str | None = None
    # restarting の間の契機（api・rate_limit・compact・comment・usage_threshold）。再起動が終わったら None
    restart_reason: str | None = None
    # claude-balancer が貸したアカウント名（SessionStart のフックが入れる。claude-balancer を通さなければ None）
    balancer_account: str | None = None
    # 作成の依頼で指定したアカウントの設定のフォルダ。再起動で --account に引き渡し、解除したら None
    specified_account: str | None = None
    # 準備ができた起動で指定した重ねたシステムプロンプトの SHA-256 の 16 進。起動に失敗したときは変えない
    system_prompt_hash: str | None = None

    def replace(self, **changes: object) -> SessionState:
        """引き渡したキーだけを変えた値を返却する。"""
        return dataclasses.replace(self, **changes)


@dataclass(frozen=True)
class LaunchOptions:
    """`launch.json` の追加の MCP・プラグイン・追加のシステムプロンプト。"""

    mcp_config: dict[str, object] | None
    plugin_dirs: list[str] = field(default_factory=list)
    # 土台の後ろへ並び順に重ねる追加のシステムプロンプトのファイルの絶対パス
    system_prompt_files: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ReloadLogEntry:
    """常駐サーバーが受け付けて値を確認した読み込み直しの記録 1 件。"""

    # 開いた回の ID（UUID）
    page_id: str
    # 開いた回の中の連番（1 以上）
    seq: int
    # ブラウザーの時計で起きた日時（受けた文字列のまま）
    at: str
    # 出来事の名前
    event: str
    # 出来事が起きたときの録音の段階
    phase: Literal["recording", "paused", "transcribing"] | None
    # 出来事が起きたときの録音の ID
    recording_id: str | None
    # 出来事ごとの値（大きすぎた記録は `{"truncated": True}`）
    detail: dict[str, object]


@dataclass(frozen=True)
class ReloadLogAppend:
    """`append_reload_log` が返却する件数。"""

    # 追記した件数
    appended: int
    # ファイルか同じ呼び出しの中に同じ `page_id` と `seq` の記録があり、追記しなかった件数
    duplicates: int


def state_root(environ: Mapping[str, str]) -> Path:
    """`${XDG_STATE_HOME:-~/.local/state}/mindstella` を返却する（作らない）。"""
    base = environ.get("XDG_STATE_HOME")
    return (Path(base) if base else Path.home() / ".local" / "state") / STATE_DIR_NAME


def workspace_dir(root: Path, workspace_id: str) -> Path:
    """ワークスペースの状態を配置するフォルダを返却する。"""
    return root / WORKSPACES_DIR / workspace_id


def read_ids(root: Path) -> list[str]:
    """`workspaces.yaml` の `ids` を返却する。ファイルが無ければ空の並び。"""
    path = root / IDS_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    try:
        data = cast("object", yaml.safe_load(text))
    except yaml.YAMLError as error:
        # 一覧を読む呼び出しのたびに記録され、ファイルの中身の誤りに呼び出しの経路は要らないため、traceback を付けない
        logger.error(  # noqa: TRY400
            "mindstella.state.read_failed", extra={"path": str(path), "reason": str(error)}
        )
        raise
    # 空のファイル: ID が 1 つも無い
    if data is None:
        return []
    ids = data.get("ids") if is_dict(data) else None
    # ids が並びでない: 壊れたファイルとして止める
    if not is_list(ids):
        error = ValueError(f"ids が並びではありません: {path}")
        logger.error(
            "mindstella.state.read_failed", extra={"path": str(path), "reason": str(error)}
        )
        raise error
    return [str(value) for value in as_list(ids)]


def ids_exist(root: Path) -> bool:
    """`workspaces.yaml` があるかを返却する（中身は読み込まない）。"""
    return (root / IDS_FILE).exists()


def create_ids_if_missing(root: Path, ids: list[str]) -> bool:
    """全体で 1 つの鍵を取り、`workspaces.yaml` が無いときだけ `ids` を書き込んで、書き込んだかを返却する。"""
    with _file_lock(root / IDS_FILE):
        # 鍵を取るまでの間に作られた: 書き換えない
        if ids_exist(root):
            return False
        _write_ids(root, ids)
        return True


def add_id(root: Path, workspace_id: str) -> None:
    """全体で 1 つの鍵を取り、`ids` に無ければ追加して置き換える。"""
    with _file_lock(root / IDS_FILE):
        ids = read_ids(root)
        # 既にある: 書き換えない
        if workspace_id in ids:
            return
        _write_ids(root, [*ids, workspace_id])


def remove_id(root: Path, workspace_id: str) -> None:
    """全体の鍵を取り、`ids` から除外する（作成の巻き戻しに使用する）。"""
    with _file_lock(root / IDS_FILE):
        ids = read_ids(root)
        # 無い: 書き換えない
        if workspace_id not in ids:
            return
        _write_ids(root, [value for value in ids if value != workspace_id])


def read_session(root: Path, workspace_id: str) -> SessionState | None:
    """`session.json` を読み込む。無ければ `None`。"""
    data = _read_json(workspace_dir(root, workspace_id) / SESSION_FILE)
    if data is None:
        return None
    return _session_of(data)


def is_responding(root: Path, workspace_id: str, session_id: str) -> bool:
    """今の `session.json` に、指定した MindStella のセッションの応答の途中の記録があるかを返却する。"""
    current = read_session(root, workspace_id)
    return current is not None and current.session == session_id and current.responding


def _session_of(data: dict[str, object]) -> SessionState:
    """`session.json` の値から状態を作る。持たないキーか値の型の違うキーがあれば TypeError を送出する。"""
    unknown = sorted(set(data) - {item.name for item in dataclasses.fields(SessionState)})
    if unknown:
        msg = f"session.json に知らないキーがあります: {unknown}"
        raise TypeError(msg)
    pid = data.get("pid")
    return SessionState(
        session=as_str(data["session"]),
        status=as_str(data["status"]),
        started_at=as_str(data["started_at"]),
        claude_session_id=as_str_or_none(data.get("claude_session_id")),
        pane=as_str_or_none(data.get("pane")),
        socket=as_str_or_none(data.get("socket")),
        pid=None if pid is None else as_int(pid),
        pid_started_at=as_str_or_none(data.get("pid_started_at")),
        responding=_as_bool(data.get("responding", False)),
        pending_write=_as_bool(data.get("pending_write", False)),
        close_pending=_as_bool(data.get("close_pending", False)),
        last_error=as_str_or_none(data.get("last_error")),
        claude_config_dir=as_str_or_none(data.get("claude_config_dir")),
        restart_reason=as_str_or_none(data.get("restart_reason")),
        balancer_account=as_str_or_none(data.get("balancer_account")),
        specified_account=as_str_or_none(data.get("specified_account")),
        system_prompt_hash=as_str_or_none(data.get("system_prompt_hash")),
    )


def _as_bool(value: object) -> bool:
    """真偽値として参照する。真偽値でなければ TypeError を送出する。"""
    if not isinstance(value, bool):
        msg = f"真偽値ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return value


def update_session(
    root: Path, workspace_id: str, change: Callable[[SessionState | None], SessionState | None]
) -> SessionState | None:
    """`session.json` ごとの鍵を取り、今の値を引き渡した関数で書き換えて置き換える。`None` が返ればファイルを削除する。"""
    path = workspace_dir(root, workspace_id) / SESSION_FILE
    with _file_lock(path):
        updated = change(read_session(root, workspace_id))
        # 関数が None を返却した: MindStella のセッションを作る前に戻す
        if updated is None:
            path.unlink(missing_ok=True)
            return None
        # 止まった: 終わったプロセスを待っていた作業は残らない
        if updated.status in ("stopped", "crashed"):
            write_response(root, workspace_id, None)
            write_response_failure(root, workspace_id, None)
        _replace_text(path, json.dumps(dataclasses.asdict(updated), ensure_ascii=False, indent=2))
        return updated


def read_response(root: Path, workspace_id: str) -> dict[str, object] | None:
    """`response.json` を読み込む。無ければ `None`。"""
    return _read_json(workspace_dir(root, workspace_id) / RESPONSE_FILE)


def write_response(root: Path, workspace_id: str, data: dict[str, object] | None) -> None:
    """`response.json` を一時ファイルから置き換える。`None` ならファイルを削除する。

    鍵は取らず、`update_session` に指定する関数の中から呼ぶ（同じ鍵を重ねて取ると、待ち続けるため）。
    """
    _write_or_remove(workspace_dir(root, workspace_id) / RESPONSE_FILE, data)


def read_response_failure(root: Path, workspace_id: str) -> dict[str, object] | None:
    """`response-failure.json` を読み込む。無ければ `None`。"""
    return _read_json(workspace_dir(root, workspace_id) / RESPONSE_FAILURE_FILE)


def write_response_failure(root: Path, workspace_id: str, data: dict[str, object] | None) -> None:
    """`response-failure.json` を一時ファイルから置き換える。`None` ならファイルを削除する。

    鍵は取らず、`update_session` に指定する関数の中から呼ぶ（同じ鍵を重ねて取ると、待ち続けるため）。
    """
    _write_or_remove(workspace_dir(root, workspace_id) / RESPONSE_FAILURE_FILE, data)


def update_response_failure(
    root: Path,
    workspace_id: str,
    change: Callable[[dict[str, object] | None], dict[str, object] | None],
) -> dict[str, object] | None:
    """`session.json` の鍵を取り、`response-failure.json` を引き渡した関数で書き換える。`None` が返ればファイルを削除する。"""
    return _update_file(workspace_dir(root, workspace_id), RESPONSE_FAILURE_FILE, change)


def read_input_watch(root: Path, workspace_id: str) -> dict[str, object] | None:
    """`input-watch.json` を読み込む。無ければ `None`。"""
    return _read_json(workspace_dir(root, workspace_id) / INPUT_WATCH_FILE)


def update_input_watch(
    root: Path,
    workspace_id: str,
    change: Callable[[dict[str, object] | None], dict[str, object] | None],
) -> dict[str, object] | None:
    """`session.json` の鍵を取り、`input-watch.json` を引き渡した関数で書き換える。`None` が返ればファイルを削除する。"""
    return _update_file(workspace_dir(root, workspace_id), INPUT_WATCH_FILE, change)


def read_first_message(root: Path, workspace_id: str) -> dict[str, object] | None:
    """`first-message.json` を読み込む。無ければ `None`。"""
    return _read_json(workspace_dir(root, workspace_id) / FIRST_MESSAGE_FILE)


def update_first_message(
    root: Path,
    workspace_id: str,
    change: Callable[[dict[str, object] | None], dict[str, object] | None],
) -> dict[str, object] | None:
    """`session.json` の鍵を取り、`first-message.json` を引き渡した関数で書き換える。`None` が返ればファイルを削除する。"""
    return _update_file(workspace_dir(root, workspace_id), FIRST_MESSAGE_FILE, change)


def read_permission_dialog(root: Path, workspace_id: str) -> dict[str, object] | None:
    """`permission-dialog.json` を読み込む。無ければ `None`。"""
    return _read_json(workspace_dir(root, workspace_id) / PERMISSION_DIALOG_FILE)


def update_permission_dialog(
    root: Path,
    workspace_id: str,
    change: Callable[[dict[str, object] | None], dict[str, object] | None],
) -> dict[str, object] | None:
    """`session.json` の鍵を取り、`permission-dialog.json` を引き渡した関数で書き換える。`None` が返ればファイルを削除する。"""
    return _update_file(workspace_dir(root, workspace_id), PERMISSION_DIALOG_FILE, change)


def _write_or_remove(path: Path, data: dict[str, object] | None) -> None:
    """鍵を取らずにファイルを置き換えるか、`None` なら削除する。"""
    if data is None:
        path.unlink(missing_ok=True)
        return
    _replace_text(path, json.dumps(data, ensure_ascii=False, indent=2))


def _update_file(
    folder: Path, name: str, change: Callable[[dict[str, object] | None], dict[str, object] | None]
) -> dict[str, object] | None:
    """`session.json` の鍵の中で、ワークスペースごとのフォルダのファイルを書き換えるか、`None` なら削除する。"""
    path = folder / name
    with _file_lock(folder / SESSION_FILE):
        updated = change(_read_json(path))
        if updated is None:
            path.unlink(missing_ok=True)
            return None
        _replace_text(path, json.dumps(updated, ensure_ascii=False, indent=2))
        return updated


@contextlib.contextmanager
def allowlist_lock(root: Path) -> Generator[None]:
    """許可の一覧と変更の記録を書き換える間の排他ロックを取り、抜けるときに放す。"""
    with _file_lock(root / ALLOWLIST_RECORD_FILE):
        yield


def read_allowlist_record(root: Path) -> dict[str, object] | None:
    """`allowed-operations.json` を読み込む。無ければ `None`。"""
    return _read_json(root / ALLOWLIST_RECORD_FILE)


def write_allowlist_record(root: Path, data: dict[str, object]) -> None:
    """`allowed-operations.json` を置き換える。"""
    _replace_text(root / ALLOWLIST_RECORD_FILE, json.dumps(data, ensure_ascii=False, indent=2))


def read_specified_account(root: Path, workspace_id: str) -> str | None:
    """`account.json` の `specified_account` を返却する。無ければ `None`。

    一時ファイルからの置き換えで書かれるため、鍵を取らずに書き込みの前か後の中身を読む。
    """
    data = _read_json(workspace_dir(root, workspace_id) / ACCOUNT_FILE)
    if data is None:
        return None
    return as_str_or_none(data.get("specified_account"))


def set_specified_account(
    root: Path, workspace_id: str, account: str | None
) -> SessionState | None:
    """`session.json` の鍵を取り、`account.json` と `session.json` の `specified_account` を同じ値に書き換える。

    `session.json` が無ければ作らず、`account.json` だけを書く。書いた後の `session.json`（無ければ `None`）を返却する。
    """
    folder = workspace_dir(root, workspace_id)
    path = folder / SESSION_FILE
    with _file_lock(path):
        _replace_text(
            folder / ACCOUNT_FILE,
            json.dumps(
                {"specified_account": account, "updated_at": datetime.now(UTC).isoformat()},
                ensure_ascii=False,
                indent=2,
            ),
        )
        current = read_session(root, workspace_id)
        if current is None:
            return None
        updated = current.replace(specified_account=account)
        _replace_text(path, json.dumps(dataclasses.asdict(updated), ensure_ascii=False, indent=2))
        return updated


def read_launch(root: Path, workspace_id: str) -> LaunchOptions | None:
    """`launch.json` を読み込む。無ければ `None`（記録が無いことと空の指定を区別する）。"""
    data = _read_json(workspace_dir(root, workspace_id) / LAUNCH_FILE)
    if data is None:
        return None
    mcp_config = data.get("mcp_config")
    plugin_dirs = data.get("plugin_dirs")
    system_prompt_files = data.get("system_prompt_files")
    return LaunchOptions(
        mcp_config=None if mcp_config is None else as_dict(mcp_config),
        plugin_dirs=[as_str(entry) for entry in as_list(plugin_dirs or [])],
        system_prompt_files=[as_str(entry) for entry in as_list(system_prompt_files or [])],
    )


def write_launch(root: Path, workspace_id: str, options: LaunchOptions) -> None:
    """`launch.json` を一時ファイルから置き換えて書き込む。"""
    _replace_text(
        workspace_dir(root, workspace_id) / LAUNCH_FILE,
        json.dumps(dataclasses.asdict(options), ensure_ascii=False, indent=2),
    )


def write_system_prompt(root: Path, workspace_id: str, text: str) -> Path:
    """重ねたシステムプロンプトを `system-prompt.md` に一時ファイルから置き換えて保存し、その絶対パスを返却する。"""
    path = workspace_dir(root, workspace_id) / SYSTEM_PROMPT_FILE
    _replace_text(path, text)
    return path.absolute()


def delete_launch(root: Path, workspace_id: str) -> None:
    """`launch.json` を削除する（作成の巻き戻しに使用する）。"""
    (workspace_dir(root, workspace_id) / LAUNCH_FILE).unlink(missing_ok=True)


def delete_workspace_state(root: Path, workspace_id: str) -> None:
    """`workspaces/{ID}/` を中身ごと削除する。無ければ何もしない（`ids` は変えない）。"""
    try:
        shutil.rmtree(workspace_dir(root, workspace_id))
    except FileNotFoundError:
        # 既に無い: 前の削除で消えたものとして続ける
        return


def append_reload_log(
    root: Path,
    workspace_id: str,
    entries: Sequence[ReloadLogEntry],
    *,
    received_at: str,
    limit: int = RELOAD_LOG_SIZE_LIMIT,
) -> ReloadLogAppend:
    """`reload-log.jsonl` に重複を除いて追記し、`limit` を超えたら先頭の行から削除する。

    Raises:
        OSError: 書き込めなかった（ファイルは前の中身のまま）
    """
    path = workspace_dir(root, workspace_id) / RELOAD_LOG_FILE
    with _file_lock(path):
        seen = _reload_log_keys(path)
        lines: list[str] = []
        duplicates = 0
        for entry in entries:
            key = (entry.page_id, entry.seq)
            # ファイルか同じ呼び出しの前の記録にある: 追記しない
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            record = {**dataclasses.asdict(entry), "received_at": received_at}
            lines.append(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
        if lines:
            with path.open("a", encoding="utf-8") as stream:
                stream.write("".join(lines))
            _trim_reload_log(path, limit)
    return ReloadLogAppend(appended=len(lines), duplicates=duplicates)


def _reload_log_keys(path: Path) -> set[tuple[str, int]]:
    """`reload-log.jsonl` の全行の `page_id` と `seq` の組を集める。無ければ空。"""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return set()
    keys: set[tuple[str, int]] = set()
    for number, line in enumerate(text.splitlines(), start=1):
        if not line:
            continue
        try:
            record = cast("object", json.loads(line))
        except ValueError:
            record = None
        # 壊れた行: 組に入れずに続ける（以降の記録を止めない）
        if not is_dict(record) or not isinstance(record.get("page_id"), str) or not isinstance(record.get("seq"), int):
            logger.warning(
                "mindstella.state.reload_log_broken_line path=%s line=%d",
                path,
                number,
                extra={"path": str(path), "line": number},
            )
            continue
        keys.add((as_str(record["page_id"]), as_int(record["seq"])))
    return keys


def _trim_reload_log(path: Path, limit: int) -> None:
    """`reload-log.jsonl` が `limit` を超えていれば、超えなくなるまで先頭の行を除いて置き換える。"""
    data = path.read_bytes()
    if len(data) <= limit:
        return
    lines = data.splitlines(keepends=True)
    size = len(data)
    start = 0
    while start < len(lines) and size > limit:
        size -= len(lines[start])
        start += 1
    _replace_text(path, b"".join(lines[start:]).decode("utf-8"))


def _write_ids(root: Path, ids: list[str]) -> None:
    """`workspaces.yaml` を置き換える。"""
    _replace_text(root / IDS_FILE, yaml.safe_dump({"ids": ids}, allow_unicode=True))


def _read_json(path: Path) -> dict[str, object] | None:
    """JSON のオブジェクトを読み込む。無ければ `None`。"""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        data = cast("object", json.loads(text))
    except ValueError:
        logger.exception("mindstella.state.read_failed", extra={"path": str(path)})
        raise
    # オブジェクトでない: 壊れたファイルとして止める
    if not is_dict(data):
        error = ValueError(f"JSON のオブジェクトではありません: {path}")
        logger.error(
            "mindstella.state.read_failed", extra={"path": str(path), "reason": str(error)}
        )
        raise error
    return data


@contextlib.contextmanager
def _file_lock(target: Path) -> Generator[None]:
    """`{target}.lock` の排他ロックを取り、抜けるときに放す。

    開くたびに別の鍵になるため、同じプロセスのスレッドの間でも待つ。
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.with_name(target.name + _LOCK_SUFFIX).open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def _replace_text(path: Path, text: str) -> None:
    """同じフォルダの一時ファイルに書き込んでから置き換える。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(temp, path)
    except BaseException:
        # 置き換えられなかった: 一時ファイルを残さない
        Path(temp).unlink(missing_ok=True)
        raise

# 停止・再起動のスレッドが結果を記録するまでの状態
IN_PROGRESS_STATUSES = ("stopping", "restarting")
