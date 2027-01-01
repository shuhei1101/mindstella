"""救助エージェントに引き渡す材料を組み立て、起動し、判断の結果を受け取り、プロセスを終了する。

許可するかの決定・画面・記録は扱わない。
"""

from __future__ import annotations

import glob
import json
import logging
import math
import os
import re
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal, cast

from mindstella.features.sessions import resume
from mindstella.features.sessions.sessions import BALANCER_CLIENT, NO_ACCOUNT_EXIT
from mindstella.shared import wait_limits
from mindstella.shared.plugin_paths import PROMPTS_DIR
from mindstella.shared.store import as_dict, as_list, is_dict, is_list

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from mindstella.features.dialogs.dialog_allowance import OperationView
    from mindstella.features.dialogs.dialog_guard import CallTargets
    from mindstella.features.dialogs.dialog_records import JudgeProcess
    from mindstella.features.dialogs.tool_calls import ToolCall

logger = logging.getLogger("mindstella.dialog_judge")

# 救助エージェントの判断
Verdict = Literal["safe", "dangerous", "unknown"]

# 救助エージェントのモデルの別名
JUDGE_MODEL = "opus"

# 指示（`--system-prompt`）と、依頼（標準入力）のプロンプトファイル
JUDGE_PROMPT_FILE = PROMPTS_DIR / "dialog-rescue.yaml"
REQUEST_PROMPT_FILE = PROMPTS_DIR / "dialog-rescue-request.yaml"

# 理由の文字数の指示（通知の上限に収まる値にする）
REASON_MAX_CHARS = 200

# 材料に 1 件ずつ並べるファイルの件数の上限
EXISTING_FILES_LIMIT = 100

# Claude Code の Glob・Grep の 1 回の検索を打ち切る秒数を指定する環境変数
_SEARCH_TIMEOUT_ENV = "CLAUDE_CODE_GLOB_TIMEOUT_SECONDS"

# 結果の形式（JSON Schema）。許可の一覧を指定しない場合
_RESULT_SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdict", "reason", "targets", "all_targets_resolved"],
    "properties": {
        "verdict": {"enum": ["safe", "dangerous", "unknown"]},
        "reason": {"type": "string"},
        "targets": {
            "type": "array",
            "items": {"type": "string"},
            "description": "作成・変更・上書き・削除する対象の絶対パス。ワイルドカードは展開せずに残す",
        },
        "all_targets_resolved": {"type": "boolean"},
    },
}

# 許可の一覧を指定する場合に加える `allowed` の形式
_ALLOWED_SCHEMA: dict[str, object] = {
    "type": "array",
    "description": "許可の一覧の項目に該当した部分",
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["id", "targets", "folder"],
        "properties": {
            "id": {"type": "string", "description": "項目の ID"},
            "targets": {
                "type": "array",
                "items": {"type": "string"},
                "description": "この項目で許可した対象の絶対パス。ファイルを対象に持たない部分では空",
            },
            "folder": {"type": "string", "description": "この部分を実行するフォルダの絶対パス"},
        },
    },
}

# 使用させるツール（参照のみ）
_TOOLS = ("Read", "Glob", "Grep")

# 常駐サーバーが受けた環境変数の頭（救助エージェントへ引き渡さない）
_SERVER_ENV_PREFIX = "MINDSTELLA_"

# 取り消しの合図を確認する間隔と、終了を確認する間隔の秒数
_CANCEL_POLL_SEC = 0.5
_EXIT_POLL_SEC = 0.1

# 作成時刻を 1 回で取得するファイルの件数（引数の長さの上限を超えないようにする）
_STAT_BATCH = 1000

# 作成時刻の 1 回の取得を待つ上限の秒数（端末の中のファイルの属性の参照で、実測は 1,000 件で 0.01 秒）
_STAT_TIMEOUT_SEC = 10.0

# 取得できない時刻
_UNKNOWN_TIME = "不明"

# 材料の区切りと行に影響する文字（`<`・制御文字・改行として扱われる文字）
_UNSAFE_CHARS = re.compile(r"[<\x00-\x1f\x7f-\x9f\u2028\u2029]")


@dataclass(frozen=True, slots=True, kw_only=True)
class ExistingFile:
    """機械的に特定した対象のうち、今あるファイル 1 件。"""

    path: str
    # シンボリックリンクを解決したパス
    resolved_path: str
    # 作成時刻（取得できなければ「不明」）と更新時刻
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ExistingFiles:
    """材料に並べるファイルと、全体の件数。"""

    # パスの順の先頭から EXISTING_FILES_LIMIT 件まで
    files: tuple[ExistingFile, ...]
    total: int
    # 全体で最も古い作成時刻（1 件でも取得できなければ「不明」）
    oldest_created_at: str


@dataclass(frozen=True, slots=True, kw_only=True)
class JudgeMaterials:
    """依頼のプロンプトファイルの変数の元になる値。"""

    call: ToolCall
    dialog_reason: str
    workspace: Path
    temp_folders: tuple[Path, ...]
    # 削除先を機械的に特定できたか
    targets_resolved: bool
    existing_files: ExistingFiles
    # 許可の一覧の項目。空の場合は、一覧の区画を加えない
    allowed_operations: tuple[OperationView, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class AllowedPart:
    """許可の一覧の項目に該当した、操作の 1 つの部分。"""

    # 該当した項目の ID
    id: str
    # その項目で許可した対象の絶対パス（対象のファイルを持たない部分では空）
    targets: tuple[str, ...]
    # その部分を実行するフォルダの絶対パス
    folder: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Judgement:
    """救助エージェントの構造化された出力。"""

    verdict: Verdict
    reason: str
    targets: tuple[str, ...]
    all_targets_resolved: bool
    # 許可の一覧に該当した部分
    allowed: tuple[AllowedPart, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class JudgeFailure:
    """結果を受け取れなかったことと、通知に使用する理由。"""

    reason: str


def list_existing_files(targets: CallTargets) -> ExistingFiles:
    """機械的に特定した対象のうち、今あるファイルの時刻を求める。ワイルドカードは一致するファイルに展開する。"""
    found = sorted({path for item in targets.paths for path in _matched_paths(item.path)})
    created = _created_times(found)
    known = [value for value in created if value is not None]
    files = [
        ExistingFile(
            path=path,
            resolved_path=os.path.realpath(path),
            created_at=_iso(value),
            updated_at=_iso(os.lstat(path).st_mtime),
        )
        for path, value in zip(found[:EXISTING_FILES_LIMIT], created[:EXISTING_FILES_LIMIT], strict=True)
    ]
    is_known = bool(found) and len(known) == len(found)
    return ExistingFiles(
        files=tuple(files), total=len(found), oldest_created_at=_iso(min(known) if is_known else None)
    )


def escape_material(text: str) -> str:
    """区切りと行に影響する文字を、`\\u003c` の形式の Unicode のエスケープに置き換える。"""
    return _UNSAFE_CHARS.sub(lambda found: f"\\u{ord(found[0]):04x}", text)


def render_request(materials: JudgeMaterials) -> str:
    """材料を置き換えてから、標準入力に指定する文にする。"""
    call, existing = materials.call, materials.existing_files
    values: dict[str, object] = {
        "tool": escape_material(call.name),
        "input": escape_material(json.dumps(call.input, ensure_ascii=False)),
        "dialog_reason": escape_material(materials.dialog_reason),
        "cwd": escape_material(str(call.cwd)),
        "workspace": escape_material(str(materials.workspace)),
        "temp_folders": [escape_material(str(folder)) for folder in materials.temp_folders],
        "work_started_at": escape_material(call.work_started_at),
        "transcript": escape_material(str(call.transcript)),
        "targets_resolved": materials.targets_resolved,
        "existing_files": [
            {
                "path": escape_material(file.path),
                "resolved_path": escape_material(file.resolved_path),
                "created_at": file.created_at,
                "updated_at": file.updated_at,
            }
            for file in existing.files
        ],
        "existing_files_total": existing.total,
        "oldest_created_at": existing.oldest_created_at,
        "allowed_operations": [
            {
                "id": escape_material(operation.id),
                "operation": escape_material(operation.operation),
                "places": [escape_material(place.path) for place in operation.places],
                "reason": escape_material(operation.reason),
                "added_on": escape_material(operation.added_on),
            }
            for operation in materials.allowed_operations
        ],
    }
    return resume.render_context(values, prompt_file=REQUEST_PROMPT_FILE)


def result_schema(*, has_allowlist: bool) -> dict[str, object]:
    """結果の形式を返却する。許可の一覧を指定する場合のみ、必須の `allowed` を加える。"""
    if not has_allowlist:
        return _RESULT_SCHEMA
    return {
        **_RESULT_SCHEMA,
        "required": [*as_list(_RESULT_SCHEMA["required"]), "allowed"],
        "properties": {**as_dict(_RESULT_SCHEMA["properties"]), "allowed": _ALLOWED_SCHEMA},
    }


def build_command(balancer: str | None, *, has_allowlist: bool) -> list[str]:
    """救助エージェントを起動するコマンドと引数を返却する。"""
    system_prompt = resume.render_context(
        {"reason_max_chars": REASON_MAX_CHARS, "has_allowlist": has_allowlist},
        prompt_file=JUDGE_PROMPT_FILE,
    )
    claude = [
        *("claude", "-p", "--safe-mode", "--setting-sources", "", "--strict-mcp-config"),
        *("--tools", ",".join(_TOOLS), "--allowedTools", *_TOOLS),
        *("--permission-mode", "dontAsk", "--no-session-persistence", "--model", JUDGE_MODEL),
        *("--system-prompt", system_prompt),
        *("--json-schema", json.dumps(result_schema(has_allowlist=has_allowlist), ensure_ascii=False)),
        *("--output-format", "stream-json", "--verbose"),
    ]
    # claude-balancer がある: 空いているアカウントを借りる
    if balancer is not None:
        return [balancer, "exec", "--client", BALANCER_CLIENT, "--", *claude]
    return claude


def start_judge(
    folder: Path,
    *,
    config_dir: Path,
    has_allowlist: bool,
    environ: Mapping[str, str] = os.environ,
    which: Callable[[str], str | None] = shutil.which,
    popen: Callable[..., subprocess.Popen[str]] = subprocess.Popen,
) -> subprocess.Popen[str] | JudgeFailure:
    """救助エージェントを新規のプロセスグループで起動する。起動できなければ理由を返却する。"""
    balancer = which("claude-balancer")
    env = {key: value for key, value in environ.items() if not key.startswith(_SERVER_ENV_PREFIX)}
    # 広い範囲の検索で、判断を待つ上限を使い切らないようにする（整数の秒数のみを指定できる）
    env[_SEARCH_TIMEOUT_ENV] = str(math.ceil(wait_limits.sec("permission_dialog.search")))
    # 借りるアカウントが無い: 止まったセッションと同じアカウントを使用する
    if balancer is None:
        env["CLAUDE_CONFIG_DIR"] = str(config_dir)
    try:
        return popen(
            build_command(balancer, has_allowlist=has_allowlist),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=folder,
            env=env,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )
    except OSError as error:
        logger.warning("mindstella.dialog_judge.not_started", extra={"reason": type(error).__name__})
        return JudgeFailure(reason="安全かを判断する Claude Code を起動できない")


def wait_judgement(
    process: subprocess.Popen[str],
    request: str,
    *,
    cancelled: threading.Event,
    limit: float,
    has_allowlist: bool,
    clock: Callable[[], float] = time.monotonic,
) -> Judgement | JudgeFailure | None:
    """依頼を引き渡し、終了するか、上限を過ぎるか、取り消されるまで待つ。取り消されたら None。プロセスは終了しない。"""
    deadline = clock() + limit
    # 依頼は 1 回目のみ指定する（時間切れの後の呼び出しは、残りを引き渡して続ける）
    given: str | None = request
    while not cancelled.is_set():
        remaining = deadline - clock()
        if remaining <= 0:
            return JudgeFailure(
                reason=f"安全かの判断が {limit:g} 秒以内に終わらない"
                "（設定のキー: permission_dialog.judge.timeout_sec）"
            )
        try:
            stdout, _ = process.communicate(given, timeout=min(_CANCEL_POLL_SEC, remaining))
        except subprocess.TimeoutExpired:
            given = None
            continue
        return parse_judgement(stdout, process.returncode, has_allowlist=has_allowlist)
    return None


def parse_judgement(
    stdout: str, exit_code: int, *, has_allowlist: bool
) -> Judgement | JudgeFailure:
    """`stream-json` の出力から判断の結果を取り出す。使用されたモデルを記録する。"""
    if exit_code == NO_ACCOUNT_EXIT:
        return JudgeFailure(reason="安全かの判断に使用するアカウントを借りられない")
    if exit_code != 0:
        return JudgeFailure(reason=f"安全かを判断する Claude Code が終了コード {exit_code} で終了した")
    events = _read_events(stdout)
    outputs = [event.get("structured_output") for event in events if event.get("type") == "result"]
    judgement = _judgement_of(outputs[0], has_allowlist=has_allowlist) if outputs else None
    if judgement is None:
        return JudgeFailure(reason="安全かの判断の結果を取得できない")
    model = next((event.get("model") for event in events if event.get("subtype") == "init"), None)
    logger.info(
        "mindstella.dialog_judge.finished", extra={"model": model, "verdict": judgement.verdict}
    )
    return judgement


def terminate_judge(
    process: JudgeProcess,
    *,
    started_at: Callable[[int], str | None],
    reap: Callable[[], object] = lambda: None,
    killpg: Callable[[int, int], None] = os.killpg,
) -> None:
    """起動時刻が同じプロセスのグループを終了し、終わるまで待つ。上限を過ぎたら強制的に終了する。"""
    # 終わっているか、別のプロセスが同じ PID を使用している
    if started_at(process.pid) != process.pid_started_at:
        return
    deadline = time.monotonic() + wait_limits.sec("permission_dialog.terminate")
    try:
        killpg(process.pid, signal.SIGTERM)
        while time.monotonic() < deadline:
            # 自分の子プロセスは、回収するまでグループに残る
            reap()
            killpg(process.pid, 0)
            time.sleep(_EXIT_POLL_SEC)
        logger.warning(
            "mindstella.dialog_judge.killed",
            extra={"pid": process.pid, "limit": wait_limits.describe("permission_dialog.terminate")},
        )
        killpg(process.pid, signal.SIGKILL)
        reap()
    except (ProcessLookupError, PermissionError):
        # グループが無くなった（macOS は、回収を待つプロセスのみのグループで権限のエラーを返却する）
        return


def _matched_paths(path: str) -> list[str]:
    """パスに一致する、今あるファイルを返却する（リンク先の無いリンクを含む）。"""
    if os.path.lexists(path):
        return [path]
    return glob.glob(path, include_hidden=True)


def _created_times(paths: Sequence[str]) -> list[float | None]:
    """ファイルごとの作成時刻を返却する。取得できなければ None。"""
    # macOS: 標準ライブラリで取得できる
    native = [cast("float | None", getattr(os.lstat(path), "st_birthtime", None)) for path in paths[:1]]
    if native and native[0] is not None:
        return [cast("float | None", getattr(os.lstat(path), "st_birthtime", None)) for path in paths]
    times: list[float | None] = []
    for start in range(0, len(paths), _STAT_BATCH):
        batch = paths[start : start + _STAT_BATCH]
        completed = subprocess.run(
            ["stat", "-c", "%W", "--", *batch],
            capture_output=True,
            text=True,
            timeout=_STAT_TIMEOUT_SEC,
            check=False,
        )
        values = [float(line) for line in completed.stdout.split()]
        # 途中で無くなったファイルがある: どのファイルの時刻かを特定できない
        times += [value or None for value in values] if len(values) == len(batch) else [None] * len(batch)
    return times


def _iso(value: float | None) -> str:
    """時刻をタイムゾーン付きの ISO 8601 にする。"""
    if value is None:
        return _UNKNOWN_TIME
    return datetime.fromtimestamp(value, UTC).astimezone().isoformat(timespec="seconds")


def _read_events(stdout: str) -> list[dict[str, object]]:
    """出力を 1 行ずつ JSON として読み込む。JSON でない行は読み飛ばす。"""
    events: list[dict[str, object]] = []
    for line in stdout.splitlines():
        try:
            event = cast("object", json.loads(line))
        except ValueError:
            continue
        if is_dict(event):
            events.append(event)
    return events


def _judgement_of(output: object, *, has_allowlist: bool) -> Judgement | None:
    """構造化された出力を判断の結果にする。形式が違えば None。"""
    if not is_dict(output):
        return None
    verdict, reason = output.get("verdict"), output.get("reason")
    targets, is_resolved = output.get("targets"), output.get("all_targets_resolved")
    if verdict not in ("safe", "dangerous", "unknown") or not isinstance(reason, str):
        return None
    if not is_list(targets) or not isinstance(is_resolved, bool):
        return None
    paths = [path for path in targets if isinstance(path, str)]
    if len(paths) != len(targets):
        return None
    allowed = _allowed_of(output.get("allowed")) if has_allowlist else ()
    # 一覧を指定した場合は必須、指定しない場合は使用できない
    if allowed is None or (not has_allowlist and "allowed" in output):
        return None
    return Judgement(
        verdict=verdict,
        reason=reason,
        targets=tuple(paths),
        all_targets_resolved=is_resolved,
        allowed=allowed,
    )


def _allowed_of(rows: object) -> tuple[AllowedPart, ...] | None:
    """許可の一覧に該当した部分の並びを取り出す。形式が違えば None。"""
    if not is_list(rows):
        return None
    parts: list[AllowedPart] = []
    for row in rows:
        if not is_dict(row):
            return None
        part_id, targets, folder = row.get("id"), row.get("targets"), row.get("folder")
        if not isinstance(part_id, str) or not isinstance(folder, str) or not is_list(targets):
            return None
        paths = tuple(path for path in targets if isinstance(path, str))
        if len(paths) != len(targets):
            return None
        parts.append(AllowedPart(id=part_id, targets=paths, folder=folder))
    return tuple(parts)
