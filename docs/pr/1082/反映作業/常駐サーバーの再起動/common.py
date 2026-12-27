"""常駐サーバーの再起動の共通処理: 4 つのスクリプトが使用する ReflectionWork を返却する。

プラグインの更新・再起動・確認・切り戻しは、リポジトリの `reflection_restart.py` が行う。
この作業に固有の処理は、切り戻しの際に、前のプラグインのスキーマに無いキー `file` を、保存待ちの編集から削除する処理のみを持つ。
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import cast

sys.dont_write_bytecode = True

# 反映作業を実行するリポジトリの共通処理を読み込む（インストールしたプラグインは、更新するまで共通処理を持たない場合がある）
REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT / "plugins" / "mindstella" / "skills" / "mindmap" / "scripts"))

import reflection_restart

# 保存待ちの編集のファイルと、この変更で追加したキー
EDITS_FILE = Path(".mindstella") / "edits.yaml"
ADDED_KEY = "file"

# スキル専用の仮想環境の Python
VENV_PYTHON = Path(os.environ.get("MINDSTELLA_VENV") or Path.home() / ".mindmap" / "venv") / "bin" / "python"


def enter_venv() -> None:
    """スキル専用の仮想環境の Python でなければ、その Python で同じスクリプトを起動し直す。無ければ終了コード 1。"""
    if Path(sys.prefix) == VENV_PYTHON.parent.parent:
        return
    if not VENV_PYTHON.is_file():
        print("前提確認: failed")
        sys.exit(f"スキル専用の仮想環境の Python がありません: {VENV_PYTHON}")
    os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), *sys.argv])


def load_work() -> reflection_restart.ReflectionWork:
    """この反映作業を返却する。"""
    return reflection_restart.ReflectionWork(pr_number=1082, name="常駐サーバーの再起動", folder=Path(__file__).resolve().parent, snapshot=snapshot, restore=restore, verify=None)


def snapshot(workspace: Path) -> dict[str, object]:
    """再起動の前に、保存待ちの編集のファイルがあったかを返却する。"""
    return {"edits": (workspace / EDITS_FILE).is_file()}


def restore(workspace: Path, kept: object) -> list[str]:
    """前のプラグインが保存待ちの編集を読み込めるように、追加したキーを削除し、変えたファイルの名前を返却する。

    編集の本文と向け先は残す。前のプラグインは、`claude-md:` の向け先の編集を、項目が無い編集として保存せずに残す。
    """
    del kept  # 再起動の後に作られたファイルも対象にするため、今のファイルで判定する
    # スキル専用の仮想環境に切り替えた後に読み込む（PyYAML を使用する）
    import store
    import yaml

    path = workspace / EDITS_FILE
    if not path.is_file():
        return []
    data = cast("dict[str, object]", yaml.load(path.read_text(encoding="utf-8"), Loader=store.YAML_LOADER) or {})  # noqa: S506 - SafeLoader のみを使用する
    items = [item for item in cast("list[dict[str, object]]", data.get("items") or []) if ADDED_KEY in item]
    if not items:
        return []
    for item in items:
        del item[ADDED_KEY]
    _write(path, store.dump_yaml(data))
    return [EDITS_FILE.name]


def _write(path: Path, text: str) -> None:
    """一時ファイルに書き込んでから置き換える。"""
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(text)
    os.replace(temp, path)
