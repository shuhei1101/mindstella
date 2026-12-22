"""常駐サーバーの再起動の共通処理: 状態の取得・プラグインの読み込み・残す指定（keep）の削除。

記録の読み書きに yaml が要るため、各スクリプトは最初に enter_venv() でスキル専用の仮想環境の Python に切り替える。
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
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

# 再起動のコマンドを打ち切る秒数（ロックを待つ 45 秒・systemd の停止の上限 90 秒・起動を待つ 30 秒の合計に余裕を加えた値）
RESTART_TIMEOUT_SEC = 180

# インストールしたプラグインの ID
PLUGIN_ID = "mindstella@mindstella"

# 常駐サーバーのユニット
UNIT_NAME = "mindstella.service"

# プラグインのフォルダからスクリプトのフォルダへの相対パス
SCRIPTS_DIR = Path("skills") / "mindmap" / "scripts"

# 修正を取り込んだコードだけが持つファイル（プラグインのフォルダからの相対パス）
FIXED_MARKER = SCRIPTS_DIR / "tool_inputs.py"

# スキル専用の仮想環境の Python
VENV_PYTHON = Path(os.environ.get("MINDSTELLA_VENV") or Path.home() / ".mindmap" / "venv") / "bin" / "python"

# 再起動の前のプラグインのフォルダと環境変数のハッシュを記録するファイル（切り戻しと確認が参照する）
BACKUP_FILE = (
    Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    / "mindstella"
    / "reflection"
    / "pr958-常駐サーバーの再起動.json"
)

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


def thread_files() -> list[Path]:
    """登録した全てのワークスペース（クローズ済みを含む）の threads.yaml のうち、あるものを返却する。use_plugin の後に呼ぶ。"""
    import project_index
    import state

    rows = project_index.read_source_rows(project_index.settings_file(os.environ))
    ids = set(state.read_ids(state.state_root(os.environ)))
    folders = [project_index.workspace_folder(row) for row in rows if isinstance(row, dict) and row.get("id") in ids]
    files = [folder / ".mindstella" / "threads.yaml" for folder in folders]
    return [path for path in files if path.is_file()]


def kept_count(path: Path) -> int:
    """threads.yaml の、残す指定（keep）を持つスレッドの件数を返却する。"""
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return sum("keep" in item for item in data.get("items") or [])


def remove_keep(path: Path, stamp: str) -> Path:
    """threads.yaml のバックアップを取り、keep のキーだけを削除して置き換え、バックアップのパスを返却する。"""
    import store
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    expected = [{key: value for key, value in item.items() if key != "keep"} for item in data["items"]]
    text = store.dump_yaml({**data, "items": expected})
    # 書き込む前に、keep のほかの値が変わらないことを確認する
    if yaml.safe_load(text)["items"] != expected:
        raise ValueError(f"keep を削除した記録が元の値と一致しません: {path}")
    backup = path.with_name(f"{path.name}.bak-{stamp}")
    shutil.copy2(path, backup)
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)
    return backup
