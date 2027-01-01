"""ワークスペースの配信の起動と、画面の URL の取得。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from mindstella.shared.errors import (
    ArgumentError,
    WriteFailedError,
)
from mindstella.shared.history.history import (
    load_changes,
)
from mindstella.shared.readme import write_readme
from mindstella.shared.store import (
    require_workspace,
)

if TYPE_CHECKING:
    from pathlib import Path

    from mindstella.shared.server_context import PreviewStarter

logger = logging.getLogger("commands")


def run_preview_url(root: Path, previews: PreviewStarter, *, diff: str | None = None) -> dict[str, object]:
    """ワークスペースを確認して配信を起動し（立っていればそのまま）、URL を返却する。起動したときは直下の README にも URL を書き込む。`diff` を引き渡したときは、そのまとまりの差分を開く URL にする。"""
    require_workspace(root)
    # まとまりを指すときは、配信を起動する前に記録にあるかを確認する
    if diff is not None and all(change_set["id"] != diff for change_set in load_changes(root)["sets"]):
        msg = "diff"
        raise ArgumentError(msg, f"記録に無いまとまりです: {diff}")
    url, started = previews.start(root)
    # この呼び出しで起動したときだけ、README のプレビューのセクションを URL にする
    if started:
        try:
            write_readme(root, preview_url=url)
        except WriteFailedError as error:
            # README を書き込めなくても配信は止めず、URL を返却する
            logger.warning("README を書けなかった: %s", error)
    # README には時点を持たない URL を書き込み、返却する URL にだけ search の diff を付ける
    return {"url": url if diff is None else f"{url}?diff={diff}", "workspace": str(root), "started": started}
