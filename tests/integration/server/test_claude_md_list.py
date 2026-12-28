"""適用されている CLAUDE.md の一覧（GET /api/claude-md）の結合テスト。"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from typing import TYPE_CHECKING

import pytest

from rule_file_helpers import LOCAL_RULE_FILE, WORKSPACE_RULE_FILE, link_original

from .applied_claude_md_helpers import (
    CLAUDE_MD_PATH,
    commit_all,
    file_at,
    link_file,
    list_files,
    target_of,
    write_file,
)
from .http_helpers import http_request
from .registration_helpers import override_env
from .transcriber_helpers import wait_overrides

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .applied_claude_md_helpers import HomeServer
    from .fixture_types import LockDirs, MakeWorkspace, SnapshotTree
    from .register_helpers import LockFiles

# ホームの下の 2 階層のフォルダの下に作成するワークスペース
NESTED_WORKSPACE = "home/upper/lower/ws"


def _write_all(folder: Path, *names: str) -> None:
    """フォルダに、名前ごとのファイルを配置する。"""
    for name in names:
        write_file(folder / name)


def _names(files: list[dict[str, object]]) -> list[str]:
    """一覧のファイル名を順に返却する。"""
    return [str(file["path"]).rsplit("/", 1)[-1] for file in files]


@pytest.mark.parametrize("config_name", [pytest.param(".claude-sub", id="recorded"), pytest.param(None, id="no-session")])
def test_normal(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    home_server: HomeServer,
    snapshot_tree: SnapshotTree,
    config_name: str | None,
) -> None:
    """設定フォルダ・上のフォルダ・ワークスペースのファイルを、読み込みの順に返却する（正常系）。"""
    # 準備
    home = home_server.home
    root = make_workspace(name=NESTED_WORKSPACE)
    config_dir = home / (config_name or ".claude")
    user = write_file(config_dir / "CLAUDE.md")
    if config_name is not None:
        home_server.record_config_dir(root, config_dir)
    original = write_file(tmp_path / "originals" / "upper.md")
    upper = link_file(home / "upper" / "CLAUDE.md", original)
    lower = [
        write_file(home / "upper" / "lower" / name) for name in ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md")
    ]
    direct = [write_file(root / name) for name in ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md")]
    url = home_server.serve(root)
    before = snapshot_tree(home)
    # 実行
    files = list_files(url)
    # 検証
    assert [file["path"] for file in files] == [str(path) for path in [user, upper, *lower, *direct]]
    assert [file["scope"] for file in files] == ["user", *["ancestor"] * 4, *["workspace"] * 3]
    assert [file["real_path"] for file in files] == [None, str(original), *[None] * 6]
    assert [(files[at]["id"], files[at]["target"]) for at in (5, 7)] == [
        ("workspace", "workspace-rule"),
        ("local", "local-rule"),
    ]
    others = [(files[at], real) for at, real in enumerate([user, original, *lower])] + [(files[6], direct[1])]
    assert [file["target"] for file, _ in others] == [target_of(real) for _, real in others]
    assert all("/" not in str(file["id"]) for file in files)
    assert snapshot_tree(home) == before


# 取り込む記載。リンクの中・循環・5 階層の記載は、それぞれのファイルが持つ
IMPORTING = """\
@docs/head.md

文の途中の @docs/middle.md を取り込む

**@docs/strong.md を取り込む**

- 項目

    @docs/bullet.md

1. 番号

    @docs/number.md

段落で区切る

@docs/with\\ space.md

@docs/heading.md#見出し

@~/shared.md

@docs/data.json

@docs/link.md

@docs/loop-a.md

@docs/depth-1.md
"""

# 取り込まない記載
IGNORED = """
`@ignored/inline.md`

```
@ignored/fence.md
```

段落

    @ignored/indent.md

- 項目

      @ignored/list-indent.md

<!-- @ignored/comment.md -->

(@ignored/paren.md

"@ignored/quote.md"

user@ignored/mail.md

@ignored/missing.md

@ignored/folder

@ignored/image.png
"""


def test_normal_when_imports(tmp_path: Path, make_workspace: MakeWorkspace, home_server: HomeServer) -> None:
    """取り込む記載のファイルのみを、取り込み元の直後に記載の順で返却する（正常系）。"""
    # 準備
    root = make_workspace(name="home/ws")
    docs = root / "docs"
    _write_all(docs, "head.md", "middle.md", "strong.md", "bullet.md", "number.md", "with space.md", "heading.md", "data.json")
    write_file(home_server.home / "shared.md")
    real = write_file(tmp_path / "other" / "real.md", "@sibling.md\n")
    write_file(tmp_path / "other" / "sibling.md")
    link_file(docs / "link.md", real)
    write_file(docs / "loop-a.md", "@loop-b.md\n")
    write_file(docs / "loop-b.md", "@loop-a.md\n")
    write_file(docs / "depth-1.md", "@depth-2.md\n")
    write_file(docs / "depth-2.md", "@depth-3.md\n")
    write_file(docs / "depth-3.md", "@depth-4.md\n")
    write_file(docs / "depth-4.md", "@depth-5.md\n")
    write_file(docs / "depth-5.md")
    ignored = root / "ignored"
    _write_all(ignored, "inline.md", "fence.md", "indent.md", "list-indent.md", "comment.md", "paren.md", "quote.md", "mail.md")
    (ignored / "folder").mkdir()
    (ignored / "image.png").write_bytes(b"\x89PNG\r\n\x1a\n\xff")
    local = write_file(root / LOCAL_RULE_FILE, IMPORTING + IGNORED)
    url = home_server.serve(root)
    # 実行
    files = list_files(url)
    # 検証
    at = files.index(file_at(files, local))
    imported = files[at + 1 :]
    assert _names(imported) == [
        "head.md",
        "middle.md",
        "strong.md",
        "bullet.md",
        "number.md",
        "with space.md",
        "heading.md",
        "shared.md",
        "data.json",
        "link.md",
        "sibling.md",
        "loop-a.md",
        "loop-b.md",
        "depth-1.md",
        "depth-2.md",
        "depth-3.md",
        "depth-4.md",
    ]
    sources = {str(file["path"]).rsplit("/", 1)[-1]: file["imported_by"] for file in imported}
    ids = {str(file["path"]).rsplit("/", 1)[-1]: file["id"] for file in imported}
    assert sources == {
        **dict.fromkeys(ids, "local"),
        "sibling.md": ids["link.md"],
        "loop-b.md": ids["loop-a.md"],
        "depth-2.md": ids["depth-1.md"],
        "depth-3.md": ids["depth-2.md"],
        "depth-4.md": ids["depth-3.md"],
    }
    assert {file["scope"] for file in imported} == {"workspace"}
    assert file_at(files, tmp_path / "other" / "sibling.md")["imported_by"] == ids["link.md"]


def _config_links_to_home(home: Path, root: Path) -> None:
    """設定フォルダの CLAUDE.md を、ホームの `.claude/CLAUDE.md` を指すリンクにする。"""
    link_file(home / ".claude-sub" / "CLAUDE.md", write_file(home / ".claude" / "CLAUDE.md"))
    write_file(root / WORKSPACE_RULE_FILE)
    write_file(root / LOCAL_RULE_FILE)


def _direct_links_to_ancestor(home: Path, root: Path) -> None:
    """直下の CLAUDE.md を、上のフォルダの CLAUDE.md を指すリンクにする。"""
    link_file(root / WORKSPACE_RULE_FILE, write_file(home / "CLAUDE.md"))
    write_file(root / LOCAL_RULE_FILE)


def _local_links_to_direct(_home: Path, root: Path) -> None:
    """直下の CLAUDE.local.md を、直下の CLAUDE.md を指すリンクにする。"""
    link_file(root / LOCAL_RULE_FILE, write_file(root / WORKSPACE_RULE_FILE))


@pytest.mark.parametrize(
    ("place", "expected"),
    [
        pytest.param(
            _config_links_to_home,
            [
                ("user", ".claude-sub/CLAUDE.md", ".claude/CLAUDE.md"),
                ("workspace", "ws/CLAUDE.md", None),
                ("workspace", "ws/CLAUDE.local.md", None),
            ],
            id="config-to-home",
        ),
        pytest.param(
            _direct_links_to_ancestor,
            [("workspace", "ws/CLAUDE.md", "CLAUDE.md"), ("workspace", "ws/CLAUDE.local.md", None)],
            id="direct-to-ancestor",
        ),
        pytest.param(
            _local_links_to_direct,
            [("workspace", "ws/CLAUDE.md", None), ("workspace", "ws/CLAUDE.local.md", "ws/CLAUDE.md")],
            id="local-to-direct",
        ),
    ],
)
def test_normal_when_same_real_file(
    make_workspace: MakeWorkspace,
    home_server: HomeServer,
    place: Callable[[Path, Path], None],
    expected: list[tuple[str, str, str | None]],
) -> None:
    """同じ実体のファイルを 1 件にまとめ、直下の 2 つは残す（正常系）。"""
    # 準備
    home = home_server.home
    root = make_workspace(name="home/ws")
    home_server.record_config_dir(root, home / ".claude-sub")
    place(home, root)
    url = home_server.serve(root)
    # 実行
    files = list_files(url)
    # 検証
    assert [(file["scope"], file["path"], file["real_path"]) for file in files] == [
        (scope, f"{home}/{path}", real and f"{home}/{real}") for scope, path, real in expected
    ]
    assert [file["id"] for file in files[-2:]] == ["workspace", "local"]


def test_normal_when_workspace_files_missing(make_workspace: MakeWorkspace, home_server: HomeServer) -> None:
    """直下のファイルが無ければ missing の 2 件を返却し、ファイルは作らない（正常系）。"""
    # 準備
    root = make_workspace(name="home/ws")
    url = home_server.serve(root)
    # 実行
    files = list_files(url)
    # 検証
    assert [(file["id"], file["status"], file["path"], file["writable"]) for file in files] == [
        ("workspace", "missing", f"{root}/CLAUDE.md", False),
        ("local", "missing", f"{root}/CLAUDE.local.md", True),
    ]
    assert not (root / WORKSPACE_RULE_FILE).exists()
    assert not (root / LOCAL_RULE_FILE).exists()


def _original_link(root: Path, outside: Path) -> Path:
    """直下の CLAUDE.md を、Git で管理しているワークスペースルールの原本を指すリンクにする。"""
    link_original(root, outside)
    commit_all(outside)
    return root / WORKSPACE_RULE_FILE


def _other_link(root: Path, outside: Path) -> Path:
    """直下の CLAUDE.md を、Git の管理外の、原本ではないファイルを指すリンクにする。"""
    return link_file(root / WORKSPACE_RULE_FILE, write_file(outside / "other.md"))


def _plain_local(root: Path, _outside: Path) -> Path:
    """直下の CLAUDE.local.md を通常のファイルにする。"""
    return write_file(root / LOCAL_RULE_FILE)


def _ancestor(root: Path, _outside: Path) -> Path:
    """上のフォルダに CLAUDE.md を配置する。"""
    return write_file(root.parent / "CLAUDE.md")


def _no_lock(_path: Path, _lock_files: LockFiles, _lock_dirs: LockDirs) -> None:
    """書き込む権限を変更しない。"""


def _lock_file(path: Path, lock_files: LockFiles, _lock_dirs: LockDirs) -> None:
    """ファイルに書き込む権限を無くす。"""
    lock_files(path)


def _lock_folder(path: Path, _lock_files: LockFiles, lock_dirs: LockDirs) -> None:
    """ファイルを持つフォルダに書き込む権限を無くす。"""
    lock_dirs(path.parent)


@pytest.mark.parametrize(
    ("place", "lock", "expected"),
    [
        pytest.param(
            _original_link,
            _no_lock,
            {"shared_original": True, "git_tracked": True, "outside_workspace": True, "writable": True},
            id="original",
        ),
        pytest.param(
            _other_link,
            _no_lock,
            {"shared_original": False, "git_tracked": False, "outside_workspace": True, "writable": True},
            id="other-link",
        ),
        pytest.param(
            _ancestor,
            _lock_file,
            {"shared_original": False, "git_tracked": False, "outside_workspace": True, "writable": False},
            id="locked-file",
        ),
        pytest.param(
            _ancestor,
            _lock_folder,
            {"shared_original": False, "git_tracked": False, "outside_workspace": True, "writable": False},
            id="locked-folder",
        ),
        pytest.param(
            _plain_local,
            _no_lock,
            {"shared_original": False, "git_tracked": False, "outside_workspace": False, "writable": True},
            id="plain-local",
        ),
    ],
)
def test_normal_when_file_attributes(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    home_server: HomeServer,
    lock_files: LockFiles,
    lock_dirs: LockDirs,
    place: Callable[[Path, Path], Path],
    lock: Callable[[Path, LockFiles, LockDirs], None],
    expected: dict[str, bool],
) -> None:
    """編集の可否と、変更の影響の範囲を返却する（正常系）。"""
    # 準備
    root = make_workspace(name="home/upper/ws")
    path = place(root, tmp_path / "outside")
    url = home_server.serve(root)
    lock(path, lock_files, lock_dirs)
    # 実行
    file = file_at(list_files(url), path)
    # 検証
    assert file["status"] == "ok"
    assert {name: file[name] for name in expected} == expected


def _broken_link(path: Path) -> None:
    """リンク先の無いリンクにする。"""
    link_file(path, path.parent / "missing.md")


def _no_read(path: Path) -> None:
    """参照する権限の無いファイルにする。"""
    write_file(path).chmod(0o200)


def _not_utf8(path: Path) -> None:
    """UTF-8 でないバイト列のファイルにする。"""
    path.write_bytes(b"\xff\xfe\x00broken")


def _folder(path: Path) -> None:
    """フォルダにする。"""
    path.mkdir()


@pytest.mark.parametrize(
    ("place", "reason", "real_name"),
    [
        pytest.param(_broken_link, "broken_link", "missing.md", id="broken-link"),
        pytest.param(_no_read, "permission", None, id="permission"),
        pytest.param(_not_utf8, "not_utf8", None, id="not-utf8"),
        pytest.param(_folder, "not_file", None, id="folder"),
    ],
)
def test_error_when_unreadable(
    make_workspace: MakeWorkspace,
    home_server: HomeServer,
    place: Callable[[Path], None],
    reason: str,
    real_name: str | None,
) -> None:
    """参照できないファイルは理由とともに返却し、ほかのファイルは参照できる（異常系）。"""
    # 準備
    root = make_workspace(name="home/upper/ws")
    upper = root.parent / "CLAUDE.md"
    place(upper)
    local = write_file(root / LOCAL_RULE_FILE)
    url = home_server.serve(root)
    # 実行
    files = list_files(url)
    # 検証
    file = file_at(files, upper)
    assert (file["status"], file["writable"], file["reason"]) == ("unreadable", False, reason)
    assert file["real_path"] == (real_name and str(root.parent / real_name))
    assert file_at(files, local)["status"] == "ok"


# `ls-files` のみ終了せず、ほかは本物を呼ぶ git。終了しないプロセスは、テストの後に残っていないかを名前で確認する
HANGING_GIT = """\
#!/bin/sh
for arg in "$@"; do
  if [ "$arg" = "ls-files" ]; then
    exec {sleep} 600
  fi
done
exec {git} "$@"
"""

# 判定の上限（秒）と、応答までに待つ上限（秒）
GIT_TIMEOUT_SEC = 2
RESPONSE_WITHIN_SEC = 5


def test_error_when_git_hangs(tmp_path: Path, make_workspace: MakeWorkspace, home_server: HomeServer) -> None:
    """git が終了しなければ、全体の上限で打ち切り、管理されていないものとして返却する（異常系）。"""
    # 準備
    root = make_workspace(name="home/upper/lower/ws")
    paths = [
        write_file(home_server.home / "upper" / "CLAUDE.md"),
        write_file(home_server.home / "upper" / "lower" / "CLAUDE.md"),
        write_file(root / LOCAL_RULE_FILE),
    ]
    commit_all(home_server.home)
    fake = tmp_path / "bin"
    fake.mkdir()
    # 残ったプロセスを見分けられるよう、テストごとの名前のリンクから sleep を起動する
    sleeper = fake / f"hanging-git-{os.getpid()}"
    sleep, real_git = shutil.which("sleep"), shutil.which("git")
    assert sleep is not None
    assert real_git is not None
    sleeper.symlink_to(sleep)
    (fake / "git").write_text(HANGING_GIT.format(sleep=sleeper, git=real_git), encoding="utf-8")
    (fake / "git").chmod(0o755)
    url = home_server.serve(
        root,
        env={
            "PATH": f"{fake}{os.pathsep}{os.environ['PATH']}",
            **override_env(tmp_path, wait_overrides(claude_md__git=GIT_TIMEOUT_SEC)),
        },
    )
    # 実行
    started = time.monotonic()
    result = http_request(url, CLAUDE_MD_PATH)
    elapsed = time.monotonic() - started
    files = list_files(url)
    remaining = subprocess.run(["pgrep", "-f", str(sleeper)], capture_output=True, text=True, check=False).stdout
    # 検証
    assert result.status == 200
    assert elapsed < RESPONSE_WITHIN_SEC
    assert [(file_at(files, path)["status"], file_at(files, path)["writable"]) for path in paths] == [("ok", True)] * 3
    assert [file["git_tracked"] for file in files] == [False] * len(files)
    assert "mindstella.claude_md.git_failed" in home_server.server.stderr_text()
    assert remaining == ""
