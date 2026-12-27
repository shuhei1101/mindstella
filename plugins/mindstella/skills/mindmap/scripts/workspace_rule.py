"""ワークスペースの直下の 2 つのルール（CLAUDE.local.md・CLAUDE.md）の本文と状態を参照し、取り込みの行の追加と、原本へのリンクの配置をする。"""

from __future__ import annotations

import logging
import os
import re
import secrets
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from errors import RuleUnreadableError

logger = logging.getLogger("mindstella.workspace_rule")

# 1 つのワークスペースのみの決まりを持つ、直下のファイル名（記録のフォルダの下ではない）
LOCAL_RULE_FILE = "CLAUDE.local.md"
# 全てのワークスペースに共通の原本を指すリンクの、直下のファイル名
WORKSPACE_RULE_FILE = "CLAUDE.md"

# コメント・下書き・スレッド・保存待ちの編集の向け先（WORKSPACE_RULE_TARGET は、保存待ちの編集には使用しない）
LOCAL_RULE_TARGET = "local-rule"
WORKSPACE_RULE_TARGET = "workspace-rule"

# 向け先の値 → 直下のファイル名
RULE_FILES = {LOCAL_RULE_TARGET: LOCAL_RULE_FILE, WORKSPACE_RULE_TARGET: WORKSPACE_RULE_FILE}

# URL の rule の値 → 向け先の値
RULE_TARGETS = {"local": LOCAL_RULE_TARGET, "workspace": WORKSPACE_RULE_TARGET}

# target が LOCAL_RULE_TARGET の編集の key（本文全体）
LOCAL_RULE_KEY = "body"

# mindstella のリポジトリの作業ツリーからの、原本のパス。リンクに記録された向き先の末尾で、原本を指すかを判定する
WORKSPACE_RULE_SOURCE = "/plugins/mindstella/content/workspace-rules.md"

# ファイルの状態: ファイル（原本以外を指すリンクを含む）・原本へのリンク・無い・向き先が無いリンク
RuleState = Literal["file", "linked", "missing", "broken"]

# 取り込みの行に使用できるパス（`/` か `~/` で始まり、空白文字と `\` を含まない）
_IMPORT_PATH = re.compile(r"(?:/|~/)[^\s\\]*")


@dataclass(frozen=True, slots=True, kw_only=True)
class RuleView:
    """ルールのファイルの本文と状態。"""

    # 本文。state が missing・broken なら None
    content: str | None
    # 直下のルールのファイルの絶対パス（リンクを解決しない）
    path: str
    state: RuleState
    # リンクに記録された向き先の絶対パス。リンクでなければ None
    link_to: str | None


def rule_path(root: Path, target: str) -> Path:
    """直下のルールのファイルのパスを返却する。ファイルは作らない。"""
    return root / RULE_FILES[target]


def read_rule(root: Path, target: str) -> str | None:
    """ルールの本文を改行も変えずに返却する（リンクは向き先の本文）。ファイルか向き先が無ければ None。"""
    path = rule_path(root, target)
    if not path.exists():
        return None
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        msg = f"{RULE_FILES[target]} を参照できません: {path}（{error}）"
        raise RuleUnreadableError(msg) from error


def view_rule(root: Path, target: str) -> RuleView:
    """ルールの本文・パス・状態・リンクの向き先を返却する。"""
    path = rule_path(root, target)
    link_to = _link_target(path) if path.is_symlink() else None
    content = read_rule(root, target)
    state: RuleState
    # 本文が無い: ファイルもリンクも無いか、リンクの向き先が無い
    if content is None:
        state = "missing" if link_to is None else "broken"
    # ワークスペースルールが、原本を指すリンク
    elif target == WORKSPACE_RULE_TARGET and link_to is not None and link_to.endswith(WORKSPACE_RULE_SOURCE):
        state = "linked"
    else:
        state = "file"
    return RuleView(content=content, path=str(path), state=state, link_to=link_to)


def rule_write_path(root: Path, target: str) -> Path:
    """書き込み先のパスを返却する。リンクを通常のファイルに置き換えないよう、リンクは最後の向き先にする。"""
    path = rule_path(root, target)
    return Path(os.path.realpath(path)) if path.is_symlink() else path


def update_local_rule_imports(root: Path, paths: list[str]) -> list[str]:
    """CLAUDE.local.md の先頭へ、まだ無い `@{パス}` の行を指定の順に追加し、追加したパスを返却する。無ければ作る。"""
    # 指定の中の同じパスは最初の 1 つだけ残す
    unique = list(dict.fromkeys(paths))
    current = read_rule(root, LOCAL_RULE_TARGET) or ""
    # 前後の空白を除いて `@{パス}` と一致する行が既にあるパスを除く
    present = {line.strip() for line in current.splitlines()}
    missing = [path for path in unique if f"@{path}" not in present]
    if not missing:
        return []
    # 追加する行の改行は、本文の最初の改行に合わせる（本文が無い・改行を持たないときは \n）
    first_newline = current.find("\n")
    newline = "\r\n" if first_newline > 0 and current[first_newline - 1] == "\r" else "\n"
    updated = "".join(f"@{path}{newline}" for path in missing) + current
    destination = rule_write_path(root, LOCAL_RULE_TARGET)
    # 同じフォルダの一時ファイルへ記載してから差し替え、途中で止まっても元のファイルを壊さない
    fd, temp_name = tempfile.mkstemp(dir=destination.parent, prefix=f".{destination.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as file:
            file.write(updated)
        os.replace(temp_name, destination)
    except OSError:
        Path(temp_name).unlink(missing_ok=True)
        raise
    return missing


def is_import_path(path: str) -> bool:
    """取り込みの行に使用できるパス（`/` か `~/` で始まり、空白文字と `\\` を含まない）かを返却する。"""
    return _IMPORT_PATH.fullmatch(path) is not None


def link_workspace_rule(root: Path, *, workspace_id: str, repository: str | None) -> None:
    """直下の CLAUDE.md を、ワークスペースルールの原本へのシンボリックリンクにする。配置できなければ、変えずに理由を記録する。"""
    # リポジトリの場所の設定が無い: 配置しない
    if repository is None:
        return
    original = os.path.normpath(f"{os.path.expanduser(repository)}{WORKSPACE_RULE_SOURCE}")
    reason, detail = _place_link(rule_path(root, WORKSPACE_RULE_TARGET), original)
    if reason is None:
        return
    logger.warning(
        "mindstella.workspace.workspace_rule_link_skipped workspace=%s original=%s reason=%s%s",
        workspace_id,
        original,
        reason,
        f" detail={detail}" if detail else "",
        extra={"workspace": workspace_id, "original": original, "reason": reason, "detail": detail},
    )


def _place_link(path: Path, original: str) -> tuple[str | None, str | None]:
    """原本へのリンクを配置する。配置しなかった場合は、理由と例外のメッセージを返却する。"""
    if not os.path.isfile(original):
        return "original_missing", None
    temp: Path | None = None
    try:
        if path.is_symlink():
            current = _link_target(path)
            # 同じ原本を指している: 変えない
            if current == original:
                return None, None
            # 利用者がほかのファイルを指した: 変えない
            if not current.endswith(WORKSPACE_RULE_SOURCE):
                return "other_link", None
            # 変更前の場所の原本を指している: 一時の名前で作って差し替える
            temp = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
            os.symlink(original, temp)
            os.replace(temp, path)
            return None, None
        # 利用者のファイルかフォルダ: 変えない
        if path.exists():
            return "user_file", None
        # 作る間に別のファイルができた場合は、FileExistsError になり上書きしない
        os.symlink(original, path)
    except OSError as error:
        if temp is not None:
            temp.unlink(missing_ok=True)
        return "link_failed", str(error)
    return None, None


def _link_target(path: Path) -> str:
    """リンクに記録された向き先を、リンクのあるフォルダから求めた絶対パスにする。向き先のリンクはたどらない。"""
    return os.path.normpath(path.parent / os.readlink(path))
