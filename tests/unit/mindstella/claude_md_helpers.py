"""適用されている CLAUDE.md の一覧を、検索をせずに作るテストの補助。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Sequence

    from mindstella.features.claude_md.claude_md import ClaudeMdFile

type ClaudeMdStatus = Literal["ok", "missing", "unreadable"]


def claude_md_file(
    path: Path,
    *,
    target: str | None = None,
    status: ClaudeMdStatus = "ok",
    text: str | None = "本文\n",
    writable: bool = True,
) -> ClaudeMdFile:
    """一覧の 1 件を作る。target を省けば、実体のパスを持つ向け先にする。"""
    # claude_md.py が無い（実装の前）間も、ほかのテストの収集を止めないよう、使用するときに読み込む
    from mindstella.features.claude_md.claude_md import ClaudeMdFile

    real = Path(os.path.realpath(path))
    return ClaudeMdFile(
        id={"local-rule": "local", "workspace-rule": "workspace"}.get(target or "", "0123456789ab"),
        target=target or f"claude-md:{real}",
        scope="workspace" if target in ("local-rule", "workspace-rule") else "ancestor",
        path=str(path),
        real_path=str(real) if path.is_symlink() else None,
        imported_by=None,
        status=status,
        reason="permission" if status == "unreadable" else None,
        writable=writable and status != "unreadable",
        outside_workspace=False,
        shared_original=False,
        real=real,
        text=text if status == "ok" else None,
    )


def current_file(path: Path, *, target: str | None = None) -> ClaudeMdFile:
    """今のファイルの本文・有無・書き込む権限から、一覧の 1 件を作る。"""
    exists = path.exists()
    return claude_md_file(
        path,
        target=target,
        status="ok" if exists else "missing",
        text=path.read_bytes().decode() if exists else None,
        writable=not exists or os.access(path, os.W_OK),
    )


class Finder:
    """呼ばれた回数を数えて、引き渡した場所の今の一覧を返却する検索の代わり。"""

    def __init__(self, targets: dict[str, Path], *, missing: Sequence[str] = ()) -> None:
        """向け先 → 見つけた場所と、一覧から無くす向け先を受け取る。"""
        self.targets: dict[str, Path] = targets
        self.missing: Sequence[str] = missing
        self.calls: int = 0

    def __call__(self) -> list[ClaudeMdFile]:
        """今のファイルから一覧を作る。"""
        self.calls += 1
        return [
            current_file(path, target=target) for target, path in self.targets.items() if target not in self.missing
        ]
