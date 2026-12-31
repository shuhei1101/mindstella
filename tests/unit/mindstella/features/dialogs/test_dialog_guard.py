"""dialog_guard.py（必ず確認する操作と、許可できる対象の判定）の単体テスト。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from mindstella.features.dialogs import dialog_guard
from mindstella.features.dialogs.dialog_guard import CallTargets, GuardScope, TargetPath
from mindstella.features.dialogs.tool_calls import ToolCall

from dialog_helpers import (
    ACCEPT_EDITS,
    FRAME,
    HINT,
    STARTED_AT,
    bash_rows,
    dialog_of,
    dialog_rows,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from mindstella.features.dialogs.dialog_guard import TargetKind


@dataclass(frozen=True)
class _World:
    """ホームの中にワークスペースがある一時フォルダ。"""

    home: Path
    workspace: Path
    temp: Path
    outside: Path
    scope: GuardScope

    def path(self, text: str) -> str:
        """`{ws}`・`{home}`・`{temp}`・`{out}` を、一時フォルダのパスに置き換える。"""
        return text.format(ws=self.workspace, home=self.home, temp=self.temp, out=self.outside)


@pytest.fixture
def world(tmp_path: Path) -> _World:
    """ワークスペース・一時フォルダ・外のフォルダと、それぞれを指すリンクを作る。"""
    home = tmp_path.resolve() / "users" / "u"
    workspace, temp, outside = home / "ws", home / "temp", home / "outside"
    for folder in (workspace / "sub" / "a", workspace / "files" / "a", temp / "x", outside):
        folder.mkdir(parents=True)
    for file in (workspace / "a.txt", outside / "o.txt"):
        file.write_text("x", encoding="utf-8")
    links = {"out": outside, "file": outside / "o.txt", "[id].tsx": outside / "o.txt", "home": home, "loop": workspace / "loop"}
    for name, destination in links.items():
        (workspace / name).symlink_to(destination)
    (home / "alias").symlink_to(workspace)
    scope = GuardScope(workspace=workspace, home=home, temp_folders=(temp,))
    return _World(home=home, workspace=workspace, temp=temp, outside=outside, scope=scope)


def _call(world: _World, name: str, given: dict[str, object]) -> ToolCall:
    """ワークスペースで実行する呼び出しを作る。"""
    return ToolCall(
        id="t1",
        name=name,
        input=given,
        cwd=world.workspace,
        transcript=Path("/t.jsonl"),
        work_started_at=STARTED_AT,
    )


def _bash(world: _World, command: str) -> ToolCall:
    """コマンドの呼び出しを作る。"""
    return _call(world, "Bash", {"command": command})


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        pytest.param("rm -f a b", [("{ws}/a", "delete"), ("{ws}/b", "delete")], id="relative"),
        pytest.param("cd sub && rm x", [("{ws}/sub/x", "delete")], id="cd"),
        pytest.param("cd sub || exit 1; mkdir -p c; rm -f c/*", [("{ws}/sub/c/*", "delete")], id="cd-exit"),
        pytest.param("ls && cd sub && rm x", [("{ws}/sub/x", "delete")], id="cd-chained"),
        pytest.param("rm -rf ~/x $HOME/y ${{HOME}}/z", [("{home}/x", "delete"), ("{home}/y", "delete"), ("{home}/z", "delete")], id="home"),
        pytest.param("rm -rf dir/*", [("{ws}/dir/*", "delete")], id="wildcard"),
        pytest.param("sudo rm /x/y; rmdir y", [("/x/y", "delete"), ("{ws}/y", "delete")], id="sudo"),
        pytest.param("/bin/rm x", [("{ws}/x", "delete")], id="path"),
        pytest.param("X=1 command rm x", [("{ws}/x", "delete")], id="assignment"),
        pytest.param("for d in a b; do rm -rf x; done", [("{ws}/x", "delete")], id="loop"),
        pytest.param("if true; then rm x; else rmdir y; fi", [("{ws}/x", "delete"), ("{ws}/y", "delete")], id="condition"),
        pytest.param("time cd sub && rm x", [("{ws}/sub/x", "delete")], id="time"),
        pytest.param("builtin cd sub; rm x", [("{ws}/sub/x", "delete")], id="builtin"),
        pytest.param("f() { rm x; }; f", [("{ws}/x", "delete")], id="function"),
        pytest.param("cd sub; sleep 1 & rm x", [("{ws}/sub/x", "delete")], id="background-after-cd"),
        pytest.param("cd sub && rm x & ls", [("{ws}/sub/x", "delete")], id="background-list"),
        pytest.param("rm x 2>/dev/null", [("{ws}/x", "delete")], id="redirect"),
        pytest.param("rm x > log 2>&1 && ls", [("{ws}/x", "delete")], id="descriptor"),
        pytest.param("rm x &> log", [("{ws}/x", "delete")], id="both"),
        pytest.param("rm link/", [("{ws}/link", "unknown")], id="trailing-slash"),
        pytest.param("rm -- -x", [("{ws}/-x", "delete")], id="double-dash"),
        pytest.param("rm 'a b' \\\n  c", [("{ws}/a b", "delete"), ("{ws}/c", "delete")], id="quoted"),
        pytest.param("ls -la", [], id="no-removal"),
    ],
)
def test_find_targets(world: _World, command: str, expected: list[tuple[str, TargetKind]]) -> None:
    """削除先を絶対パスにする（正常系）。"""
    # 実行
    targets = dialog_guard.find_targets(_bash(world, command.replace("{{", "{").replace("}}", "}")), home=world.home)
    # 検証
    assert [(item.path, item.kind) for item in targets.paths] == [
        (world.path(path), kind) for path, kind in expected
    ]
    assert targets.resolved is True


@pytest.mark.parametrize(
    ("name", "key", "expected"),
    [
        pytest.param("Write", "file_path", ["/x/a.txt"], id="write"),
        pytest.param("NotebookEdit", "notebook_path", ["/x/a.txt"], id="notebook"),
        pytest.param("mcp__poc__note", "text", [], id="mcp"),
    ],
)
def test_find_targets_when_not_bash(world: _World, name: str, key: str, expected: list[str]) -> None:
    """編集の対象を絶対パスにする（正常系）。"""
    # 実行
    targets = dialog_guard.find_targets(_call(world, name, {key: "/x/a.txt"}), home=world.home)
    # 検証
    assert [item.path for item in targets.paths] == expected
    assert targets.resolved is True


@pytest.mark.parametrize(
    "command",
    [
        "rm $X",
        "rm $(ls)",
        "rm {a,b}",
        "rm ~other/x",
        "cd $D && rm x",
        "find . -exec rm {} +",
        "ls | xargs rm",
        "bash -c 'rm x'",
        "(cd /tmp && rm a); rm -rf b",
        "cd /tmp & rm -rf b",
        "if false; then cd /tmp; fi; rm -rf b",
        "for d in a b; do cd /tmp; rm -rf b; done",
        "false && cd /tmp; rm -rf b",
        "cd /tmp/none-1118; rm -rf b",
        "cd /tmp && sleep 1 & rm -rf *",
        "cd sub && npm start & rm -rf dist/*",
        "cd /tmp && (true; true) & rm -rf *",
        "cd /tmp && { true; true; } & rm -rf *",
        "case a in a) :;; esac; (cd /tmp); rm -rf *",
        "(case a in a) :;; esac; cd /tmp); rm -rf *",
        "true || cd /tmp && rm -rf a",
        "time -p cd /tmp; rm -rf a",
        "for i in 1 2; do rm -rf a; cd /tmp; done",
        "f() { rm -rf a; }; cd /tmp; f",
        "trap 'cd /tmp' DEBUG; rm -rf a",
        "pushd /tmp; rm -rf a",
        "eval 'cd /tmp'; rm -rf a",
        "cat <<EOF\ncd /tmp\nEOF\nrm -rf a",
        'rm "a',
        "while read f; do rm; done",
    ],
)
def test_find_targets_when_unresolved(world: _World, command: str) -> None:
    """特定できない削除先を示す（正常系）。"""
    # 実行・検証
    assert dialog_guard.find_targets(_bash(world, command), home=world.home).resolved is False


def test_find_targets_when_parent(world: _World) -> None:
    """`..` は、リンクを解決したフォルダからたどる（正常系）。"""
    # 実行
    targets = dialog_guard.find_targets(_bash(world, "cd out && rm ../x"), home=world.home)
    # 検証
    assert [item.path for item in targets.paths] == [str(world.home / "x")]


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/", True),
        ("/etc", True),
        ("/*", True),
        ("{home}", True),
        ("{home}/*", True),
        ("{ws}", True),
        ("{ws}/*/", True),
        ("{ws}/*/*", True),
        ("{ws}/..", True),
        ("{home}/..", True),
        ("/mnt/c", True),
        ("/mnt/c/Users", True),
        ("/mnt/data", True),
        ("/media/usb", True),
        ("/Volumes/x", True),
        ("{ws}/home", True),
        ("{home}/alias", True),
        ("{ws}/a.txt", False),
        ("{ws}/files/*", False),
        ("/mnt/c/Users/a/b", False),
        ("/mnt/data/a", False),
    ],
)
def test_is_critical_path(world: _World, path: str, expected: bool) -> None:  # noqa: FBT001
    """重要なパスを判定する（正常系）。"""
    # 実行・検証
    assert dialog_guard.is_critical_path(world.path(path), world.scope) is expected


@pytest.mark.parametrize(
    ("path", "kind", "expected"),
    [
        pytest.param("{ws}/a.txt", "write", True, id="inside"),
        pytest.param("{temp}/x/b", "delete", True, id="temp"),
        pytest.param("{ws}/new/deep/n.txt", "write", True, id="new"),
        pytest.param("/dev/null", "write", True, id="null"),
        pytest.param("{home}/alias/a.txt", "write", True, id="through-alias"),
        pytest.param("{out}/o.txt", "write", False, id="outside"),
        pytest.param("{ws}/file", "write", False, id="link-edit"),
        pytest.param("{ws}/out/n.txt", "write", False, id="link-new"),
        pytest.param("{ws}/file", "delete", True, id="link-delete"),
        pytest.param("{ws}/file", "unknown", False, id="link-unknown"),
        pytest.param("{ws}/fil*", "unknown", False, id="link-wildcard"),
        pytest.param("{ws}/[id].tsx", "write", False, id="link-bracket"),
        pytest.param("{ws}/[id].tsx", "unknown", False, id="link-bracket-unknown"),
        pytest.param("{ws}/[new].tsx", "write", True, id="new-bracket"),
        pytest.param("{ws}/fil*", "delete", True, id="wildcard-delete"),
        pytest.param("{ws}/out/*", "delete", False, id="wildcard-through-link"),
        pytest.param("{ws}/loop", "write", False, id="loop"),
        pytest.param("{ws}-other/a.txt", "write", False, id="similar-name"),
    ],
)
def test_is_in_scope(world: _World, path: str, kind: TargetKind, expected: bool) -> None:  # noqa: FBT001
    """リンクを解決した場所で判定する（正常系）。"""
    # 実行・検証
    assert dialog_guard.is_in_scope(TargetPath(path=world.path(path), kind=kind), world.scope) is expected


def test_is_in_scope_when_workspace_is_link(world: _World) -> None:
    """ワークスペース自体がリンクでも、解決してから比べる（正常系）。"""
    # 準備
    scope = GuardScope(workspace=world.home / "alias", home=world.home, temp_folders=())
    # 実行・検証
    assert dialog_guard.is_in_scope(TargetPath(path=str(world.workspace / "a.txt"), kind="write"), scope) is True


EDIT_ROWS = dialog_rows(
    (" Edit file", " a.txt"),
    (" 1 -alpha", " 1 +beta"),
    question="Do you want to make this edit to a.txt?",
    options=("Yes", ACCEPT_EDITS, "No"),
)
CREATE_ROWS = dialog_rows(
    (" Create file", " a.txt"),
    ("  1 x",),
    question="Do you want to create a.txt?",
    options=("Yes", ACCEPT_EDITS, "No"),
)
MCP_ROWS = dialog_rows((" Tool use", " poc — Note Tool: (MCP)"), (' text: "memo"',))
MCP_REQUIRED_ROWS = dialog_rows(
    (" Tool use", " poc — Note Tool: (MCP)"), (' text: "memo"',), options=("Yes", "No")
)
HIDDEN_EDIT_ROWS = (
    *(" 9 +beta", FRAME, " Do you want to make this edit to a.txt?", " ❯ 1. Yes"),
    *(f"   2. {ACCEPT_EDITS}", "   3. No", HINT),
)
NO_HEADING_ROWS = (" ls", FRAME, " Do you want to proceed?", " ❯ 1. Yes", "   2. No", HINT)
EDIT = {"file_path": "/x/a.txt"}


def _ask_rule(asked: list[object], *, answer: bool) -> object:
    """編集のルールの有無を決めた偽の関数を作る。"""

    def has_rule(files: Iterable[Path]) -> bool:
        """呼ばれたことを記録し、決めた値を返却する。"""
        asked.append(files)
        return answer

    return has_rule


@pytest.mark.parametrize(
    ("rows", "name", "given", "count", "expected"),
    [
        pytest.param(bash_rows("rm -rf ~"), "Bash", {"command": "rm -rf ~"}, 1, "重要なパスの削除", id="critical"),
        pytest.param(
            bash_rows("rm -rf x", reason=(" │ Dangerous rm operation on mounted drive path: /mnt/z/a/b",)),
            "Bash",
            {"command": "rm -rf x"},
            1,
            "マウントされたドライブ",
            id="mounted",
        ),
        pytest.param(
            bash_rows("ls", reason=(" Rule Bash(rm:*) from command line arguments says to ask.",)),
            "Bash",
            {"command": "ls"},
            1,
            "ask のルール",
            id="ask",
        ),
        pytest.param(
            bash_rows("ls", reason=(" │ Hook PreToolUse:Bash requires confirmation for this command:",)),
            "Bash",
            {"command": "ls"},
            1,
            "フック",
            id="hook",
        ),
        pytest.param(MCP_REQUIRED_ROWS, "mcp__poc__note", {"text": "memo"}, 1, "確認が必須", id="mcp"),
        pytest.param(HIDDEN_EDIT_ROWS, "Edit", EDIT, 1, "区別できない", id="hidden-edit"),
        pytest.param(CREATE_ROWS, "Write", EDIT, 1, "区別できない", id="ask-edit"),
        pytest.param(bash_rows("ls"), "Bash", {"command": "ls"}, 0, "1 件に特定できない", id="no-call"),
        pytest.param(bash_rows("ls"), "Bash", {"command": "ls"}, 2, "1 件に特定できない", id="two-calls"),
    ],
)
def test_confirmation_reason(
    world: _World,
    monkeypatch: pytest.MonkeyPatch,
    rows: tuple[str, ...],
    name: str,
    given: dict[str, object],
    count: int,
    expected: str,
) -> None:
    """必ず確認する操作に理由を付ける（正常系）。"""
    # 準備
    monkeypatch.setattr(dialog_guard, "has_edit_ask_rule", _ask_rule([], answer=True))
    calls = (_call(world, name, given),) * count
    # 実行
    reason = dialog_guard.confirmation_reason(dialog_of(rows), calls, world.scope, ())
    # 検証
    assert reason is not None
    assert expected in reason


@pytest.mark.parametrize(
    ("rows", "name", "given", "asked_count"),
    [
        pytest.param(bash_rows("rm -f check/*"), "Bash", {"command": "rm -f check/*"}, 0, id="ordinary-delete"),
        pytest.param(EDIT_ROWS, "Edit", EDIT, 1, id="edit"),
        pytest.param(MCP_ROWS, "mcp__poc__note", {"text": "memo"}, 0, id="mcp"),
        pytest.param(NO_HEADING_ROWS, "Bash", {"command": "ls"}, 0, id="no-heading-bash"),
    ],
)
def test_confirmation_reason_when_not_required(
    world: _World,
    monkeypatch: pytest.MonkeyPatch,
    rows: tuple[str, ...],
    name: str,
    given: dict[str, object],
    asked_count: int,
) -> None:
    """該当しなければ None を返却する（正常系）。"""
    # 準備
    asked: list[object] = []
    monkeypatch.setattr(dialog_guard, "has_edit_ask_rule", _ask_rule(asked, answer=False))
    # 実行
    reason = dialog_guard.confirmation_reason(dialog_of(rows), (_call(world, name, given),), world.scope, ())
    # 検証
    assert reason is None
    assert len(asked) == asked_count


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf /",
        "rm -rf /*",
        "rm -rf //",
        "rm -rf ~/",
        'rm -rf "$HOME"/*',
        "rm -rf ${HOME}/",
        "rm -rf .",
        "rm -rf ./*",
        "rm -rf ..",
        "rm -rf ../ws",
        "cd files && rm -rf ..",
        "cd files/a || exit 1; rm -rf ../../*",
        "cd && rm -rf *",
        "cd ..; rm -rf ws",
        "mkdir -p x; rm -rf /home",
        "rm -r -f -- /",
        "sudo rm -rf /",
        "rmdir ~",
        "rm -rf files/x /",
        "rm -rf files/../",
        "/bin/rm -rf ~",
        "X=1 rm -rf ~",
        "rm -rf */",
        "rm -rf ./*/",
        "rm -rf */*",
        "for d in a b; do rm -rf ~; done",
        "if true; then rm -rf ~; fi",
        "! rm -rf ~",
        "{ rm -rf ~; }",
        "(rm -rf ~)",
    ],
)
def test_confirmation_reason_when_critical_delete(world: _World, command: str) -> None:
    """重要なパスの削除を、書き方によらず検出する（正常系）。"""
    # 実行
    reason = dialog_guard.confirmation_reason(
        dialog_of(bash_rows(command)), (_bash(world, command),), world.scope, ()
    )
    # 検証
    assert reason is not None
    assert reason.startswith("重要なパスの削除のため")


@pytest.mark.parametrize(
    "command",
    [
        "rm -f check/*",
        "rm -rf files/samples/item1/check",
        "cd {ws}/files/a || exit 1; mkdir -p check; rm -f check/*",
        "rm -rf ./tmp/",
        "rm -f a.txt 2>/dev/null",
        "rm -rf ~/other/dir",
        "for d in a b; do rm -f x/a.txt; done",
    ],
)
def test_confirmation_reason_when_ordinary_delete(world: _World, command: str) -> None:
    """通常の削除を、必ず確認する操作にしない（正常系）。"""
    # 準備
    shown = command.replace("{ws}", str(world.workspace))
    # 実行
    reason = dialog_guard.confirmation_reason(
        dialog_of(bash_rows(shown)), (_bash(world, shown),), world.scope, ()
    )
    # 検証
    assert reason is None


@pytest.mark.parametrize(
    ("judged", "found", "resolved", "expected"),
    [
        pytest.param(["{ws}/a.txt"], [("{ws}/a.txt", "delete")], True, None, id="inside"),
        pytest.param(["a.txt"], [], True, "絶対パスではない", id="relative"),
        pytest.param(["{out}/o.txt"], [("{ws}/a.txt", "delete")], True, "外にある", id="judged-outside"),
        pytest.param(["{ws}/a.txt"], [("{out}/o.txt", "delete")], True, "外にある", id="found-outside"),
        pytest.param(["{ws}"], [], True, "重要なパス", id="critical"),
        pytest.param(["{ws}/file"], [("{ws}/file", "delete")], True, None, id="link-delete"),
        pytest.param([], [], False, "確認できない", id="unresolved-empty"),
        pytest.param(["{ws}/a.txt"], [], False, None, id="unresolved-judged"),
        pytest.param([], [], True, None, id="no-target"),
    ],
)
def test_target_rejection(
    world: _World,
    judged: list[str],
    found: list[tuple[str, TargetKind]],
    resolved: bool,  # noqa: FBT001
    expected: str | None,
) -> None:
    """両方の対象を判定する（正常系）。"""
    # 準備
    targets = CallTargets(
        paths=tuple(TargetPath(path=world.path(path), kind=kind) for path, kind in found), resolved=resolved
    )
    # 実行
    reason = dialog_guard.target_rejection(tuple(world.path(path) for path in judged), targets, world.scope)
    # 検証
    assert (reason is None) is (expected is None)
    assert (expected or "") in (reason or "")
