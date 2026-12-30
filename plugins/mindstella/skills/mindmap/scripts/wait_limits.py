"""待ちの上限の既定値・検証・入れ子の計算を持ち、使用する秒数とエラーの文言を返却する。

依存が全て入る前のシステムの `python3` で起動するスクリプトも参照するため、Python 3.8 で読み込める構文と標準ライブラリだけで記載する。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

# ホームの設定のキー（末尾の `.timeout_sec` を除いた名前）→ 既定の秒数
DEFAULT_SEC = {
    # 貼り付け・確定・到達の確認・応答の開始・動いていないと判定するまで
    "claude_input.paste": 10.0,
    "claude_input.enter": 10.0,
    "claude_input.confirm": 10.0,
    "claude_input.response_start": 30.0,
    "claude_input.stall": 90.0,
    # 適用されている CLAUDE.md の Git の管理の判定（1 回の検索の合計）
    "claude_md.git": 10.0,
    "tmux.command": 10.0,
    # ワークスペースの変更の検知と、移し替えの前のバックアップの git 1 回
    "workspace.git": 10.0,
    "workspace.backup": 300.0,
    # MindStella のセッションの準備・応答の終了・Claude Code の終了
    "session.ready": 60.0,
    "session.response": 5400.0,
    "session.exit": 30.0,
    "claude_balancer.query": 60.0,
    "claude_balancer.release": 120.0,
    "claude_config.lock": 15.0,
    # MCP の再接続の前の通知・結果・管理画面
    "mcp_reconnect.notice": 30.0,
    "mcp_reconnect.result": 60.0,
    "mcp_reconnect.panel": 10.0,
    "migration.wait": 300.0,
    "project_index.request": 60.0,
    "transcriber.request": 90.0,
    "transcriber.progress": 120.0,
    "discord.send": 60.0,
    # 許可の確認画面の操作の判断・選択した画面が閉じるまで・救助エージェントの終了
    "permission_dialog.judge": 60.0,
    "permission_dialog.close": 10.0,
    "permission_dialog.terminate": 10.0,
    # 配信のフックと、画面の待ち
    "preview.hook": 30.0,
    "preview.library": 30.0,
    "preview.file_check": 60.0,
    # 30 件・約 1.6 万文字のスレッドで、リンクを押してから書き込みが描かれるまでの実測は最大 215 ミリ秒（CPU を 6 分の 1 に制限した場合は 1,966 ミリ秒）
    "preview.post_reveal": 10.0,
    "preview.recording": 10.0,
    # mdmark の CLI による点検・確認・取得と、バージョンの問い合わせの結果
    "mdmark.text_check": 10.0,
    "mdmark.include_check": 10.0,
    "mdmark.commit_check": 60.0,
    "mdmark.node": 10.0,
    "mdmark.install": 60.0,
    "mdmark.version_wait": 5.0,
    "npm_registry.request": 60.0,
    "jsdelivr.request": 60.0,
    "unread.lock": 10.0,
    # MindStella のセッションのフック
    "hook.post": 10.0,
    "hook.resume": 10.0,
    "hook.prompt": 10.0,
}

# 受け付ける最小と最大の秒数（最大は 1 日）
MIN_SEC = 10.0
MAX_SEC = 86400.0

# MIN_SEC より短い値を受け付ける待ちの上限 → 最小の秒数
MIN_SEC_BY_NAME = {"mdmark.version_wait": 1.0}

# 入れ子の外側の待ちで、内側の合計に加える余裕の割合
MARGIN = 0.5

# フックと Bash から起動する処理の全体の上限の秒数（Claude Code の上限 600 秒から余裕を引いた値）
HOOK_TOTAL_SEC = 400.0

# `preview.hook` の上限に対する、時間切れの起動時のフックを保持する時間の倍率
START_HOOK_HOLD_RATIO = 10

# 環境変数の名前 → 既定の秒数（ホームの設定を参照できないスクリプトが使用する）
ENV_WAITS = {
    "MINDSTELLA_SERVER_STATUS_TIMEOUT": 10.0,
    "MINDSTELLA_SERVER_START_TIMEOUT": 30.0,
    "MINDSTELLA_SERVER_STOP_TIMEOUT": 90.0,
    "MINDSTELLA_GIT_TIMEOUT": 10.0,
    "MINDSTELLA_PYTHON_PROBE_TIMEOUT": 30.0,
    "MINDSTELLA_HOOK_POST_TIMEOUT": 10.0,
    "MINDSTELLA_HOOK_RESUME_TIMEOUT": 10.0,
    "MINDSTELLA_HOOK_PROMPT_TIMEOUT": 10.0,
}

# 範囲と入れ子を検証せずに上書きする環境変数の名前 → 待ちの上限の名前（結合テストが短くする）
OVERRIDE_ENVS = {
    "MINDSTELLA_SESSION_READY_TIMEOUT": "session.ready",
    "MINDSTELLA_STOP_WAIT_TIMEOUT": "session.response",
    "MINDSTELLA_MCP_RECONNECT_TIMEOUT": "mcp_reconnect.result",
    "MINDSTELLA_RESPONSE_START_TIMEOUT": "claude_input.response_start",
    "MINDSTELLA_INPUT_STALL_TIMEOUT": "claude_input.stall",
    "MINDSTELLA_PERMISSION_DIALOG_JUDGE_TIMEOUT": "permission_dialog.judge",
}

# 入れ子の外側の待ち → 内側の待ち
_NESTED = {
    "claude_input.stall": (
        "claude_input.paste",
        "claude_input.enter",
        "claude_input.confirm",
        "claude_input.response_start",
    ),
    "claude_balancer.release": ("session.exit",),
    "mdmark.commit_check": ("mdmark.text_check", "mdmark.include_check"),
}

# 1 回のフックで順に待つもの（出来事の送信は、前回参照した時点の送信と合わせて 2 回）
_HOOK_WAITS = ("hook.post", "hook.post", "hook.resume", "hook.prompt")

# 起動スクリプトが応答を待つ上限 → 内側の待ち（管理画面は Esc を送信する上限の 3 回分）
_REQUEST_WAITS = {
    "create_session_sec": ("claude_config.lock", "session.ready", "tmux.command"),
    "list_sessions_sec": ("tmux.command",),
    "reconnect_mcp_sec": (
        "mcp_reconnect.notice",
        "mcp_reconnect.result",
        "mcp_reconnect.panel",
        "mcp_reconnect.panel",
        "mcp_reconnect.panel",
        "claude_input.paste",
        "claude_input.enter",
    ),
}

# Claude Code が SessionEnd のフックを打ち切るミリ秒数を延長する環境変数と、無いときの値
SESSION_END_LIMIT_ENV = "CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS"
_SESSION_END_DEFAULT_MS = 1500.0


class WaitLimitError(ValueError):
    """待ちの上限の値が、数値でない・範囲の外・内側の合計を下回る。"""


def resolve(specified: Mapping[str, object], environ: Mapping[str, str] | None = None) -> dict[str, float]:
    """指定された値と既定値から、全ての待ちの上限の秒数を確定する。"""
    # 1. 指定された値を検証し、無い名前は既定値にする
    limits = dict(DEFAULT_SEC)
    for name in DEFAULT_SEC:
        if name in specified:
            limits[name] = _checked(_key_of(name), specified[name], MIN_SEC_BY_NAME.get(name, MIN_SEC))
    # 2. 入れ子の外側を内側から計算する
    for outer, inners in _NESTED.items():
        total = sum(limits[inner] for inner in inners)
        # 外側の指定が無い: 内側の合計に余裕を加えた値と既定値の長い方にする
        if outer not in specified:
            limits[outer] = max(total * (1 + MARGIN), limits[outer])
        # 指定が内側の合計を下回る: 内側の待ちの途中で打ち切るため断る
        elif limits[outer] < total:
            msg = f"{_key_of(outer)} は、内側の待ちの合計の {total:g} 秒以上にしてください"
            raise WaitLimitError(msg)
    # 3. フックの待ちが指定されていれば、1 回のフックの合計を Claude Code の上限に収める
    hook_total = sum(limits[name] for name in _HOOK_WAITS)
    if hook_total > HOOK_TOTAL_SEC and any(name in specified for name in _HOOK_WAITS):
        keys = "・".join(_key_of(name) for name in dict.fromkeys(_HOOK_WAITS))
        msg = f"{keys} の合計（hook.post は 2 回分）は {HOOK_TOTAL_SEC:g} 秒までにしてください（今は {hook_total:g} 秒）"
        raise WaitLimitError(msg)
    # 4. 上書きの環境変数は検証せずに置き換える
    for env_name, name in OVERRIDE_ENVS.items():
        value = None if environ is None else environ.get(env_name)
        if value:
            limits[name] = float(value)
    return limits


# このプロセスで使用する秒数（`configure` を呼ぶまでは既定値から計算した値）
_current = resolve({})


def configure(limits: Mapping[str, float]) -> None:
    """確定した秒数を、このプロセスで使用する値にする。"""
    global _current
    _current = dict(limits)


def sec(name: str) -> float:
    """名前の待ちの上限の、このプロセスで使用する秒数を返却する。引数の既定値には使用しない（定義の時点の値で固定される）。"""
    return _current[name]


def describe(name: str) -> str:
    """時間切れの文に入れる、上限の秒数と設定のキーを返却する。"""
    return f"{sec(name):g} 秒（設定のキー: {_key_of(name)}）"


def describe_env(seconds: float, name: str) -> str:
    """時間切れの文に入れる、上限の秒数と、上限を変える環境変数の名前を返却する。"""
    return f"{seconds:g} 秒（環境変数: {name}）"


def failure_reason(error: BaseException, limit: str) -> str:
    """通信の失敗の理由を返却する。時間切れなら、`limit`（`describe` か `describe_env` の値）を添える。"""
    # urllib は、接続の時間切れを URLError の reason に入れ、読み取りの時間切れをそのまま送出する
    reason = getattr(error, "reason", None) or error
    return f"時間切れ: {limit}" if isinstance(reason, TimeoutError) else str(reason)


def request_limits(limits: Mapping[str, float]) -> dict[str, float]:
    """起動スクリプトが常駐サーバーの応答を待つ上限を、内側の待ちの合計に余裕を加えて計算する。"""
    return {
        key: sum(limits[name] for name in names) * (1 + MARGIN) for key, names in _REQUEST_WAITS.items()
    }


def registration_wait_sec() -> float:
    """ワークスペースの確認とフックの鍵を待つ秒数（鍵を持つ処理のフック 2 回分に余裕を加えた値）を返却する。"""
    return sec("preview.hook") * 2 * (1 + MARGIN)


def env_sec(environ: Mapping[str, str], name: str) -> float:
    """環境変数の待ちの上限を検証して返却する。無いか空なら既定値にする。"""
    text = environ.get(name)
    if not text:
        return ENV_WAITS[name]
    try:
        value = float(text)
    except ValueError as error:
        raise _out_of_range(name, MIN_SEC) from error
    return _checked(name, value, MIN_SEC)


def session_end_sec(environ: Mapping[str, str]) -> float:
    """終了の送信の上限を、Claude Code が SessionEnd のフックを打ち切る時刻に収めて返却する。"""
    limit_ms = float(environ.get(SESSION_END_LIMIT_ENV) or _SESSION_END_DEFAULT_MS)
    return min(limit_ms / 1000 / (1 + MARGIN), env_sec(environ, "MINDSTELLA_HOOK_POST_TIMEOUT"))


def _key_of(name: str) -> str:
    """待ちの上限の名前を、ホームの設定のキーにする。"""
    return f"{name}.timeout_sec"


def _checked(label: str, value: object, minimum: float) -> float:
    """範囲の決まった秒数を検証して返却する。"""
    # bool は int の仲間なので除く。NaN はどの範囲にも入らない
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not minimum <= value <= MAX_SEC:
        raise _out_of_range(label, minimum)
    return float(value)


def _out_of_range(label: str, minimum: float) -> WaitLimitError:
    """数値でないか範囲の外の値の例外を作る。"""
    return WaitLimitError(f"{label} は {minimum:g} から {MAX_SEC:g} までの秒数にしてください")
