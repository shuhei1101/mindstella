"""常駐サーバーの再起動の共通処理: 4 つのスクリプトが使用する ReflectionWork を返却する。

プラグインの更新・再起動・確認・切り戻しは、リポジトリの `reflection_restart.py` が行う。
この作業に固有の処理は、移し替えの手順 19〜24 と、新しいキーを書き込んだ記録の、書き戻しと確認のみを持つ。
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, cast

sys.dont_write_bytecode = True

# 反映作業を実行するリポジトリの共通処理を読み込む（インストールしたプラグインは、更新するまで共通処理を持たない場合がある）
REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT / "plugins" / "mindstella" / "skills" / "mindmap" / "scripts"))

if TYPE_CHECKING:
    from reflection_restart import ReflectionWork

# 記録のフォルダと、記録のバージョンのファイル
RECORD_DIR = Path(".mindstella")
VERSION_FILE = RECORD_DIR / "mindstella-version.ini"

# 移し替えの手順 20〜23 が向け先の値を書き換える記録のファイル
TARGET_FILES = tuple(RECORD_DIR / name for name in ("comments.yaml", "drafts.yaml", "edits.yaml", "threads.yaml"))

# 向け先の値（移し替えの前と後）
BEFORE = "workspace-rule"
AFTER = "local-rule"

# 指摘の登録の指定を持つ記録と、確認の設定を持つファイル
THREADS_FILE = RECORD_DIR / "threads.yaml"
CONFIG_FILE = RECORD_DIR / "config.yaml"

# 直下のルールのファイルと、原本を指すリンクの向き先の末尾
RULE_FILE = "CLAUDE.md"
LOCAL_FILE = "CLAUDE.local.md"
ORIGINAL_SUFFIX = "/plugins/mindstella/content/workspace-rules.md"

# 移し替えの後の、バージョンのフォルダの手順の数
STEP_COUNT = 24

# スキル専用の仮想環境の Python（PyYAML を持つ）
VENV_PYTHON = Path(os.environ.get("MINDSTELLA_VENV") or Path.home() / ".mindmap" / "venv") / "bin" / "python"


def enter_venv() -> None:
    """スキル専用の仮想環境の Python でなければ、その Python で同じスクリプトを起動し直す。無ければ終了コード 1。"""
    if Path(sys.prefix) == VENV_PYTHON.parent.parent:
        return
    if not VENV_PYTHON.is_file():
        print("前提確認: failed")
        sys.exit(f"スキル専用の仮想環境の Python がありません: {VENV_PYTHON}")
    os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), *sys.argv])


def load_work() -> ReflectionWork:
    """この反映作業を返却する。"""
    from reflection_restart import ReflectionWork

    return ReflectionWork(pr_number=1076, name="常駐サーバーの再起動", folder=Path(__file__).resolve().parent, snapshot=snapshot, restore=restore, verify=verify)


def snapshot(workspace: Path) -> dict[str, object]:
    """切り戻しで使用する、記録のバージョンのファイルの中身と、直下の 2 つのルールのファイルの有無を返却する。"""
    version = workspace / VERSION_FILE
    return {
        "version": version.read_text(encoding="utf-8") if version.is_file() else None,
        # 通常のファイルのみ。リンクは移し替えの対象にならない
        "rule": (workspace / RULE_FILE).is_file() and not (workspace / RULE_FILE).is_symlink(),
        "local": os.path.lexists(workspace / LOCAL_FILE),
    }


def restore(workspace: Path, kept: object) -> list[str]:
    """記録と直下のルールのファイルを、前のプラグインが扱える構造へ戻し、変えたファイルの名前を返却する。"""
    before = cast("dict[str, object]", kept)
    changed: list[str] = []
    # 1. 前のプラグインのスキーマに無いキーを削除する
    if _drop_feedback(workspace / THREADS_FILE):
        changed.append(THREADS_FILE.name)
    if _drop_feedback_check(workspace / CONFIG_FILE):
        changed.append(CONFIG_FILE.name)
    # 2. 向け先: 前のプラグインはローカルルールの値を扱わないため、全ての記録の値を戻す
    for name in TARGET_FILES:
        if _restore_targets(workspace / name) and name.name not in changed:
            changed.append(name.name)
    # 3. 直下のルールのファイル: 配置したリンクを削除し、改名したファイルを、改名の後の追記を含めて元の名前に戻す
    changed += _restore_rule_files(workspace, renamed=before["rule"] is True and before["local"] is False)
    # 4. 記録のバージョン: 適用した手順の数を、前のプラグインの数へ戻す
    path = workspace / VERSION_FILE
    version = before["version"]
    if isinstance(version, str) and (not path.is_file() or path.read_text(encoding="utf-8") != version):
        _write(path, version)
        changed.append(path.name)
    return changed


def verify(workspace: Path) -> str | None:
    """記録に、この変更の手順までを適用したことを確認する。"""
    path = workspace / VERSION_FILE
    if not path.is_file():
        return None
    applied = path.read_text(encoding="utf-8").split()
    if len(applied) == 2 and int(applied[1]) >= STEP_COUNT:
        return None
    return f"適用した手順が {STEP_COUNT} に届いていません: {' '.join(applied)}"


def _load_items(path: Path) -> list[dict[str, object]]:
    """記録のファイルの items を返却する。ファイルが無ければ空。"""
    if not path.is_file():
        return []
    return cast("list[dict[str, object]]", (_load(path) or {}).get("items") or [])


def _load(path: Path) -> dict[str, object] | None:
    """YAML を読み込む。"""
    import yaml

    return cast("dict[str, object] | None", yaml.load(path.read_text(encoding="utf-8"), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)))  # noqa: S506 - SafeLoader のみを使用する


def _restore_targets(path: Path) -> bool:
    """向け先の値を前の値へ戻す。変えたかを返却する。"""
    count = sum(item.get("target") == AFTER for item in _load_items(path))
    if count == 0:
        return False
    text, replaced = re.subn(rf"^((?:- |  )target: ){AFTER}$", rf"\g<1>{BEFORE}", path.read_text(encoding="utf-8"), flags=re.MULTILINE)
    # 本文の中の同じ文字列を書き換えないよう、項目の数と一致することを確認する
    if replaced != count:
        msg = f"{path} の target の行 {replaced} 行が、項目 {count} 件と一致しません"
        raise ValueError(msg)
    _write(path, text)
    return True


def _drop_feedback(path: Path) -> bool:
    """スレッドの書き込みから、指摘の登録の指定を削除する。変えたかを返却する。"""
    import store

    items = _load_items(path)
    posts = [post for item in items for post in cast("list[dict[str, object]]", item.get("posts") or []) if "feedback" in post]
    if not posts:
        return False
    for post in posts:
        del post["feedback"]
    data = _load(path) or {}
    _write(path, store.dump_yaml({**data, "items": items}))
    return True


def _drop_feedback_check(path: Path) -> bool:
    """設定から、指摘の登録漏れの確認を削除する。変えたかを返却する。"""
    import store

    data = _load(path) if path.is_file() else None
    if data is None or "feedback_check" not in data:
        return False
    del data["feedback_check"]
    _write(path, store.dump_yaml(data))
    return True


def _restore_rule_files(workspace: Path, *, renamed: bool) -> list[str]:
    """原本を指すリンクを削除し、改名したファイルを元の名前へ戻す。"""
    rule = workspace / RULE_FILE
    local = workspace / LOCAL_FILE
    changed: list[str] = []
    if rule.is_symlink() and os.readlink(rule).endswith(ORIGINAL_SUFFIX):
        rule.unlink()
        changed.append(RULE_FILE)
    if renamed and local.is_file() and not os.path.lexists(rule):
        os.rename(local, rule)
        changed.append(f"{LOCAL_FILE} → {RULE_FILE}")
    return changed


def _write(path: Path, text: str) -> None:
    """一時ファイルに書き込んでから置き換える。"""
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(text)
    os.replace(temp, path)
