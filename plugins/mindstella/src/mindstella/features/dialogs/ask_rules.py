"""Claude Code の設定ファイルに、ファイルの作成と編集を確認の対象にする `ask` のルールがあるかを判定する。"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import TYPE_CHECKING, cast

from mindstella.shared.store import as_dict, as_list, as_str, is_dict, is_list

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence

logger = logging.getLogger("mindstella.ask_rules")

# 組織の管理設定のファイルを配置するフォルダ（Linux・macOS・WSL から参照する Windows）
MANAGED_SETTINGS_DIRS = (
    Path("/etc/claude-code"),
    Path("/Library/Application Support/ClaudeCode"),
    Path("/mnt/c/Program Files/ClaudeCode"),
)

# ファイルの作成と編集のツール
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")

# サーバーから配信された管理設定（構造が公開されていないため、階層によらず探す）
_REMOTE_SETTINGS = "remote-settings.json"

# worktree とサブモジュールの `.git` のファイルが持つ、Git のフォルダの指定
_GITDIR_PREFIX = "gitdir:"


def ask_setting_files(
    config_dir: Path, workspace: Path, managed_dirs: Sequence[Path] = MANAGED_SETTINGS_DIRS
) -> tuple[Path, ...]:
    """`ask` のルールを参照する設定ファイルのパスを返却する。無いファイルも含める。"""
    files = [
        config_dir / "settings.json",
        workspace / ".claude" / "settings.json",
        workspace / ".claude" / "settings.local.json",
        config_dir / _REMOTE_SETTINGS,
    ]
    repository = _main_worktree(workspace)
    if repository is not None:
        files.append(repository / ".claude" / "settings.local.json")
    for folder in managed_dirs:
        files += [folder / "managed-settings.json", *sorted((folder / "managed-settings.d").glob("*.json"))]
    return tuple(files)


def has_edit_ask_rule(files: Iterable[Path]) -> bool:
    """どれかの設定に、ファイルの作成と編集に一致する `ask` のルールがあるか。参照できない設定がある場合も真にする。"""
    for path in files:
        try:
            data = cast("object", json.loads(path.read_text(encoding="utf-8")))
            rules = list(_ask_rules(data, deep=path.name == _REMOTE_SETTINGS))
        except (FileNotFoundError, NotADirectoryError):
            continue
        except (OSError, ValueError, TypeError) as error:
            # ルールの有無を確認できない: 利用者に確認を求める側にする
            logger.warning(
                "mindstella.ask_rules.unreadable",
                extra={"path": str(path), "reason": type(error).__name__},
            )
            return True
        if any(_covers_edit(rule) for rule in rules):
            return True
    return False


def _ask_rules(data: object, *, deep: bool) -> Iterator[str]:
    """設定の `permissions.ask` のルールを返却する。`deep` が真なら、階層によらず探す。構造が違えば TypeError。"""
    if is_dict(data):
        yield from _rules_of(as_dict(data.get("permissions", {})))
        children = list(data.values())
    else:
        # 配信された管理設定の、途中の配列と値
        children = as_list(data) if deep else as_list(as_dict(data))
    for child in children if deep else ():
        if is_dict(child) or is_list(child):
            yield from _ask_rules(child, deep=True)


def _rules_of(permissions: dict[str, object]) -> list[str]:
    """`permissions` の `ask` のルールを返却する。構造が違えば TypeError。"""
    return [as_str(rule) for rule in as_list(permissions.get("ask", []))]


def _covers_edit(rule: str) -> bool:
    """ルールのツール名の部分が、ファイルの作成と編集のツールに一致するか。`*` はワイルドカード。"""
    name = rule.split("(", 1)[0].strip()
    pattern = re.compile(".*".join(re.escape(part) for part in name.split("*")))
    return any(pattern.fullmatch(tool) for tool in EDIT_TOOLS)


def _main_worktree(folder: Path) -> Path | None:
    """フォルダを含むリポジトリの、メインの作業ツリーの直下を返却する。リポジトリの外なら None。"""
    root = next((path for path in (folder, *folder.parents) if (path / ".git").exists()), None)
    if root is None or (root / ".git").is_dir():
        return root
    text = (root / ".git").read_text(encoding="utf-8").strip()
    git_dir = root / text.removeprefix(_GITDIR_PREFIX).strip()
    common = git_dir / "commondir"
    # サブモジュールは、共通のフォルダを持たない
    if not common.is_file():
        return root
    return (git_dir / common.read_text(encoding="utf-8").strip()).resolve().parent
