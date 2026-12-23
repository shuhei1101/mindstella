"""常駐サーバーの再起動の共通処理: 状態の取得・修正を含むプラグインの判定・環境変数の比較・ワークスペースの設定の控えと復元。

プラグインの ensure_server と PyYAML を import するため、各スクリプトは最初に enter_venv() でスキル専用の仮想環境の Python に切り替える。
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True

# 常駐サーバーのポートと状態の URL
PORT = int(os.environ.get("MINDSTELLA_PORT") or 8784)
STATUS_URL = f"http://127.0.0.1:{PORT}/_admin/status"

# 状態の取得 1 回を打ち切る秒数
REQUEST_TIMEOUT_SEC = 5.0

# 状態を再取得する間隔の秒数
RETRY_INTERVAL_SEC = 2.0

# 再起動のコマンドを打ち切る秒数。スクリプトを起動する tester の待ちの上限 300 秒から、
# 前後の処理（状態の取得 5 秒・プラグインの一覧の取得・切り戻しの待ち受けの確認 30 秒と 5 秒）と余裕を引いた値。
# 修復の上限まで再起動した場合の見積もり（約 55 秒）より長い
RESTART_TIMEOUT_SEC = 240

# インストールしたプラグインの ID
PLUGIN_ID = "mindstella@mindstella"

# 常駐サーバーのユニット
UNIT_NAME = "mindstella.service"

# プラグインのフォルダからスクリプトのフォルダへの相対パス
SCRIPTS_DIR = Path("skills") / "mindmap" / "scripts"

# 変更を取り込んだプラグインだけが持つ、文字起こし後の挙動を削除する変換
FIXED_FILE = "skills/mindmap/migrations/v0.14.0/scripts/remove_transcription_action.py"

# スキル専用の仮想環境の Python
VENV_PYTHON = Path(os.environ.get("MINDSTELLA_VENV") or Path.home() / ".mindmap" / "venv") / "bin" / "python"

# 再起動の前のプラグインのフォルダ・環境変数のハッシュ・ワークスペースの設定の値を記録するファイル（切り戻しと確認が参照する）
BACKUP_FILE = (
    Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    / "mindstella"
    / "reflection"
    / "pr1006-常駐サーバーの再起動.json"
)

# ワークスペースの直下からの、設定・保存待ちの編集・記録のバージョンのファイル
CONFIG_FILE = Path(".mindstella") / "config.yaml"
EDITS_FILE = Path(".mindstella") / "edits.yaml"
VERSION_FILE = Path(".mindstella") / "mindstella-version.ini"

# 文字起こしの設定のキーと、削除される挙動のキー
SETTING_KEY = "transcription"
ACTION_KEY = "action"

# 再起動の前後で値を比べない環境変数
IGNORED_NAMES = ("MINDSTELLA_LOG_FILE", "PATH")


def enter_venv() -> None:
    """スキル専用の仮想環境の Python でなければ、その Python で同じスクリプトを起動し直す。無ければ終了コード 1。"""
    if Path(sys.prefix) == VENV_PYTHON.parent.parent:
        return
    if not VENV_PYTHON.is_file():
        sys.exit(fail("前提確認", f"スキル専用の仮想環境の Python がありません: {VENV_PYTHON}"))
    os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), *sys.argv])


def fail(step: str, detail: str) -> int:
    """失敗した手順と理由を出して 1 を返却する。"""
    print(f"{step}: failed")
    print(detail, file=sys.stderr)
    return 1


def read_status() -> dict[str, object] | None:
    """常駐サーバーの状態を返却する。取得できなければ None。"""
    try:
        with urllib.request.urlopen(STATUS_URL, timeout=REQUEST_TIMEOUT_SEC) as response:
            return json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError):
        return None


def wait_status(limit: float) -> dict[str, object] | None:
    """状態を取得できるまで上限の秒数だけ待つ。"""
    deadline = time.monotonic() + limit
    while True:
        status = read_status()
        if status is not None or time.monotonic() >= deadline:
            return status
        time.sleep(RETRY_INTERVAL_SEC)


def installed_root() -> Path | None:
    """インストールしたプラグインのフォルダを返却する。無ければ None。"""
    listed = subprocess.run(["claude", "plugin", "list", "--json"], capture_output=True, text=True, check=False)
    if listed.returncode != 0:
        return None
    for plugin in json.loads(listed.stdout):
        if plugin.get("id") == PLUGIN_ID and Path(str(plugin.get("installPath"))).is_dir():
            return Path(str(plugin["installPath"]))
    return None


def is_fixed(root: Path) -> bool:
    """プラグインのフォルダのコードが修正を含むかを返却する。"""
    return (root / FIXED_FILE).is_file()


def use_plugin(root: Path) -> None:
    """プラグインのスクリプトを import できるようにする。"""
    sys.path.insert(0, str(root / SCRIPTS_DIR))


def unit_plugin_root(unit_file: Path) -> Path | None:
    """ユニットの ExecStart から、起動するプラグインのフォルダを返却する。取得できなければ None。"""
    for line in unit_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("ExecStart="):
            # 最後の引数は {プラグインのフォルダ}/skills/mindmap/scripts/server.py
            server_script = Path(shlex.split(line.partition("=")[2])[-1].replace("%%", "%"))
            return server_script.parents[3] if server_script.name == "server.py" else None
    return None


def env_hashes(env: dict[str, str]) -> dict[str, str]:
    """比べる環境変数の名前と、値の SHA-256 を返却する（値は記録しない）。"""
    return {
        name: hashlib.sha256(value.encode("utf-8")).hexdigest()
        for name, value in sorted(env.items())
        if name not in IGNORED_NAMES
    }


def changed_names(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """環境変数のハッシュを比べ、値が異なるか片方にしか無い名前を返却する。"""
    return sorted(name for name in {*before, *after} if before.get(name) != after.get(name))


def served_workspaces(status: dict[str, object]) -> list[Path]:
    """常駐サーバーの状態から、配信中のワークスペースのフォルダを返却する。"""
    return [Path(str(preview["workspace"])) for preview in status.get("previews") or []]


def _load_yaml(path: Path) -> dict:
    """YAML のファイルを読み込む。無ければ空の辞書を返却する。"""
    import yaml

    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.is_file() else {}


def _write(path: Path, text: str) -> None:
    """一時ファイルに書き込んでから置き換える。"""
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(text)
    os.replace(temp, path)


def _write_yaml(path: Path, data: dict) -> None:
    """キーの並びを保って YAML のファイルを置き換える。"""
    import yaml

    _write(path, yaml.safe_dump(data, allow_unicode=True, sort_keys=False))


def _has_action(value: object) -> bool:
    """値が挙動のキーを持つオブジェクトか。"""
    return isinstance(value, dict) and ACTION_KEY in value


def _stripped(value: object) -> object:
    """挙動のキーを除いた値を返却する。空になったら None。"""
    return ({key: one for key, one in value.items() if key != ACTION_KEY} or None) if _has_action(value) else value


def action_of(workspace: Path) -> object:
    """ワークスペースの設定の挙動の値を返却する。無ければ None。"""
    setting = _load_yaml(workspace / CONFIG_FILE).get(SETTING_KEY)
    return setting[ACTION_KEY] if _has_action(setting) else None


def edits_with_action(workspace: Path) -> list[dict]:
    """保存待ちの編集のうち、挙動の値を持つ文字起こしの設定の編集を返却する。"""
    items = _load_yaml(workspace / EDITS_FILE).get("items") or []
    return [
        item
        for item in items
        if item.get("op") == "setting" and item.get("key") == SETTING_KEY and (_has_action(item.get("value")) or _has_action(item.get("before")))
    ]


def snapshot(workspace: Path) -> dict[str, object]:
    """切り戻しで書き戻す値（挙動・挙動を持つ保存待ちの編集・記録のバージョンの中身）を返却する。"""
    version = workspace / VERSION_FILE
    return {
        "action": action_of(workspace),
        "edits": edits_with_action(workspace),
        "version": version.read_text(encoding="utf-8") if version.is_file() else None,
    }


def restore(workspace: Path, kept: dict[str, object]) -> list[str]:
    """控えた値を書き戻し、変えたファイルの名前を返却する。再起動の後にほかの操作で変わった値は残す。"""
    changed: list[str] = []
    # 1. 設定: 挙動が無いときだけ、控えた値を先頭に加える
    config = _load_yaml(workspace / CONFIG_FILE)
    if kept["action"] is not None and not _has_action(config.get(SETTING_KEY)):
        config[SETTING_KEY] = {ACTION_KEY: kept["action"], **(config.get(SETTING_KEY) or {})}
        _write_yaml(workspace / CONFIG_FILE, config)
        changed.append(CONFIG_FILE.name)
    # 2. 保存待ちの編集: 移し替えた後の値のままの編集だけを戻し、同じ値になって削除された編集を加え直す
    edits = _load_yaml(workspace / EDITS_FILE)
    items = list(edits.get("items") or [])
    before = list(items)
    for original in kept["edits"]:
        value, old = _stripped(original.get("value")), _stripped(original.get("before"))
        index = next((at for at, item in enumerate(items) if item.get("id") == original.get("id")), None)
        if index is None and value == old:
            items.append(original)
        elif index is not None and items[index].get("value") == value and items[index].get("before") == old:
            items[index] = original
    if items != before:
        _write_yaml(workspace / EDITS_FILE, {**edits, "items": items})
        changed.append(EDITS_FILE.name)
    # 3. 記録のバージョン: 適用した手順の数を戻し、次に更新したときに同じ手順を当て直せるようにする
    version = workspace / VERSION_FILE
    if kept["version"] is not None and version.is_file() and version.read_text(encoding="utf-8") != kept["version"]:
        _write(version, str(kept["version"]))
        changed.append(VERSION_FILE.name)
    return changed
