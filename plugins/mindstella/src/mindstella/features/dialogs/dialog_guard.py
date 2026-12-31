"""確認画面の操作について、必ず利用者に確認する操作かと、変更の対象が許可できる場所にあるかを判定する。

救助エージェントは使用しない。
"""

from __future__ import annotations

import glob
import os
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from mindstella.features.dialogs.ask_rules import has_edit_ask_rule

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from mindstella.features.dialogs.dialog_screen import PermissionDialog
    from mindstella.features.dialogs.tool_calls import ToolCall

# 変更の種類（unknown は、リンク自体の削除かを特定できない対象）
TargetKind = Literal["write", "delete", "unknown"]

# ファイルの作成・編集のツール → 対象のパスを持つ入力のキー
_PATH_KEYS = {
    "Write": "file_path",
    "Edit": "file_path",
    "MultiEdit": "file_path",
    "NotebookEdit": "notebook_path",
}

# 以後の確認を省略する選択肢の始まり
_LASTING_OPTION = "Yes, "

# 確認を求めることが設定された操作の理由
_MOUNTED_REASON = "mounted drive path"
_RULE_REASON = re.compile(r"Rule .+? from .+? says to ask")
_HOOK_REASON = re.compile(r"Hook PreToolUse\S* requires confirmation")

# シェルの区切り（`&&` と `||` を 1 つの区切りとして分ける）
_OPERATOR_CHARS = ";&|()\n"
_OPERATOR = re.compile(r"&&|\|\||[;&|()\n]")

# 前の区間と同じ並びが続く区切り
_LIST_OPERATORS = frozenset({"&&", "||", "|", "(", ")"})

# 区間の先頭で、コマンドの前に置かれる単語
_LEADING_WORDS = frozenset(
    {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "sudo", "command", "builtin", "time"}
)
_ASSIGNMENT = re.compile(r"^\w+=")

# ループ・条件分岐・`{ }` の始まりと終わり
_BLOCK_STARTS = frozenset({"if", "for", "while", "until", "case", "select", "{"})
_BLOCK_ENDS = frozenset({"fi", "done", "esac", "}"})

# 作業フォルダを変える場合があり、変更先を求めないコマンド
_UNTRACKED_MOVES = frozenset({"pushd", "popd", "eval", "trap", "source", "."})

# 先頭以外にあっても、作業フォルダを変える場合がある単語（`time -p cd` など）
_MOVE_WORDS = frozenset({"cd", "pushd", "popd", "eval"})

_REMOVE_COMMANDS = frozenset({"rm", "rmdir"})
_REMOVE_WORD = re.compile(r"\brm(?:dir)?\b")
_REDIRECT = re.compile(r"^(?:\d*|&)[<>]")
_HERE_DOCUMENT = "<<"

# 展開の結果を特定できない文字（変数・コマンド置換・ブレース展開）と、ワイルドカード
_UNRESOLVED = re.compile(r"[$`{]")
_WILDCARD = re.compile(r"[*?\[]")

# 末尾に続く、`*` のみの要素
_TRAILING_STARS = re.compile(r"(?:/+\*+)+/*$")

# マウントされたドライブのパスと、その直下のフォルダ
_MOUNTED_PATH = re.compile(
    r"^(?:/Volumes(?:/[^/]+){1,2}|/System/Volumes(?:/[^/]+){0,2}|/media(?:/[^/]+){1,3}"
    r"|/run/media(?:/[^/]+){0,3}|/mnt/[^/]+|/mnt/[A-Za-z]/[^/]+)$"
)

# 変更しても残らない出力先
_NULL_DEVICE = "/dev/null"


@dataclass(frozen=True, slots=True, kw_only=True)
class GuardScope:
    """判定の基準にするフォルダ。"""

    workspace: Path
    home: Path
    temp_folders: tuple[Path, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class TargetPath:
    """作成・変更・削除する対象 1 件。"""

    # 絶対パス（ワイルドカードは展開しない）
    path: str
    kind: TargetKind


@dataclass(frozen=True, slots=True, kw_only=True)
class CallTargets:
    """呼び出しの入力から特定した対象。"""

    paths: tuple[TargetPath, ...]
    # 削除先を全て特定できたか（削除を含まない呼び出しでは真）
    resolved: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class _Segment:
    """コマンドを区切りで分けた 1 つの区間。"""

    words: tuple[str, ...]
    # 前と後ろの区切り（先頭と末尾では空文字）
    before: str
    after: str
    # 括弧の中か
    is_nested: bool


@dataclass(slots=True)
class _Walk:
    """区間を前から順に処理する間の状態。"""

    home: str
    # 相対パスの基準（特定できなければ None）
    here: str | None
    # `&&`・`||`・`|` の並びの始まりの基準
    list_here: str | None = None
    # `&&` の並びが続く間だけ有効な基準か
    is_chained: bool = False
    # ヒアドキュメントか case の後か（本文の行とパターンの括弧を、コマンドと区別できない）
    is_untracked: bool = False
    # ループ・条件分岐の深さ
    depth: int = 0
    # 関数の定義の後か（中の処理が、後ろで呼ばれる）
    has_function: bool = False
    # 繰り返して実行される場合がある、相対パスの削除を記録したか
    has_repeated: bool = False
    paths: list[TargetPath] = field(default_factory=list)
    is_resolved: bool = True


def find_targets(call: ToolCall, *, home: Path) -> CallTargets:
    """`rm`・`rmdir` の削除先と、ファイルの作成・編集のツールのパスを絶対パスで返却する。"""
    key = _PATH_KEYS.get(call.name)
    if key is not None:
        path = os.path.join(call.cwd, str(call.input.get(key, "")))
        return CallTargets(paths=(TargetPath(path=path, kind="write"),), resolved=True)
    if call.name != "Bash":
        return CallTargets(paths=(), resolved=True)
    try:
        segments = _split_segments(str(call.input.get("command", "")))
    except ValueError:
        # 引用符が閉じていないなど: 解析できない
        return CallTargets(paths=(), resolved=False)
    walk = _Walk(home=str(home), here=str(call.cwd))
    for segment in segments:
        _visit(walk, segment)
    return CallTargets(paths=tuple(walk.paths), resolved=walk.is_resolved)


def is_critical_path(path: str, scope: GuardScope) -> bool:
    """重要なパスか、その中の全てを対象にする指定かを返却する。シンボリックリンクを解決したパスでも判定する。"""
    folder = _TRAILING_STARS.sub("", path) or "/"
    kept = [str(root) for root in (scope.home, scope.workspace)]
    kept += [os.path.realpath(root) for root in kept]
    for shape in (_normalized(folder), os.path.realpath(folder)):
        # `/` とその直下のフォルダ・マウントされたドライブ
        if shape.count("/") <= 1 or _MOUNTED_PATH.match(shape):
            return True
        # ホームとワークスペース自体と、それらの親のフォルダ
        if any(_is_inside(_normalized(root), shape) for root in kept):
            return True
    return False


def is_in_scope(target: TargetPath, scope: GuardScope) -> bool:
    """対象が、シンボリックリンクを解決してもワークスペースか一時フォルダの中にあるかを返却する。"""
    if target.path == _NULL_DEVICE:
        return True
    roots = [os.path.realpath(root) for root in (scope.workspace, *scope.temp_folders)]
    found = _WILDCARD.search(target.path)
    # 編集のツールはワイルドカードを受けず、`[id].tsx` のような名前のファイルもある
    if found is None or target.kind == "write" or os.path.lexists(target.path):
        return _is_allowed(target.path, target.kind, roots)
    # ワイルドカードより前のフォルダと、今一致するファイルのそれぞれを判定する
    folder = target.path[: target.path.rfind("/", 0, found.start())] or "/"
    matched = glob.glob(target.path, include_hidden=True)
    return _is_allowed(folder, "write", roots) and all(
        _is_allowed(path, target.kind, roots) for path in matched
    )


def confirmation_reason(
    dialog: PermissionDialog, calls: tuple[ToolCall, ...], scope: GuardScope, ask_files: Iterable[Path]
) -> str | None:
    """必ず利用者に確認する操作なら、通知に使用する理由を返却する。該当しなければ None。"""
    call = calls[0] if len(calls) == 1 else None
    targets = find_targets(call, home=scope.home).paths if call is not None else ()
    critical = next(
        (item.path for item in targets if item.kind != "write" and is_critical_path(item.path, scope)), None
    )
    if critical is not None:
        return f"重要なパスの削除のため: {critical}"
    if _MOUNTED_REASON in dialog.text:
        return "マウントされたドライブの削除のため"
    if _RULE_REASON.search(dialog.text):
        return "Claude Code の設定の ask のルールに一致する操作のため"
    if _HOOK_REASON.search(dialog.text):
        return "フックが確認を求めた操作のため"
    return _tool_reason(dialog, call, ask_files)


def target_rejection(judged: tuple[str, ...], targets: CallTargets, scope: GuardScope) -> str | None:
    """救助エージェントが返却した対象と、機械的に特定した対象のどれかを許可できなければ、理由を返却する。"""
    if not targets.resolved and not judged:
        return "削除の対象を確認できない"
    kinds: dict[str, TargetKind] = {_normalized(item.path): item.kind for item in targets.paths}
    # 機械的に特定した対象と同じパスは、その種類で判定する
    items = [TargetPath(path=path, kind=kinds.get(_normalized(path), "unknown")) for path in judged]
    for item in (*items, *targets.paths):
        if not os.path.isabs(item.path):
            return f"対象が絶対パスではない: {item.path}"
        if is_critical_path(item.path, scope):
            return f"対象が重要なパスに該当する: {item.path}"
        if not is_in_scope(item, scope):
            return f"対象がワークスペースと一時フォルダの外にある: {item.path}"
    return None


def _tool_reason(
    dialog: PermissionDialog, call: ToolCall | None, ask_files: Iterable[Path]
) -> str | None:
    """ツールの種類と設定から、必ず利用者に確認する理由を求める。"""
    tool = dialog.tool
    if tool is None and call is not None:
        tool = "Bash" if call.name == "Bash" else "mcp"
    has_lasting = any(option.startswith(_LASTING_OPTION) for option in dialog.options)
    if tool not in (None, "Bash") and not has_lasting:
        return "利用者の確認が必須の操作のため"
    # 見出しが画面外にあると、フックが確認を求めたかを画面から確認できない
    if tool in ("Write", "Edit") and (not dialog.has_heading or has_edit_ask_rule(ask_files)):
        return "設定で確認の対象にしているかを区別できないファイルの編集のため"
    if call is None:
        return "確認画面の操作を、会話の記録から 1 件に特定できないため"
    return None


def _split_segments(command: str) -> list[_Segment]:
    """コマンドを、引用符を考慮して区切りで分ける。解析できなければ ValueError を送出する。"""
    lexer = shlex.shlex(command.replace("\\\n", " "), posix=True, punctuation_chars=_OPERATOR_CHARS)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    segments: list[_Segment] = []
    words: list[str] = []
    before, nesting = "", 0
    for part in _merge_redirects(list(lexer)):
        if part.strip(_OPERATOR_CHARS):
            words.append(part)
            continue
        for operator in (found.group() for found in _OPERATOR.finditer(part)):
            segments.append(
                _Segment(words=tuple(words), before=before, after=operator, is_nested=nesting > 0)
            )
            words, before = [], operator
            # case のパターンの `)` は、対応する `(` を持たない
            nesting = max(nesting + {"(": 1, ")": -1}.get(operator, 0), 0)
    segments.append(_Segment(words=tuple(words), before=before, after="", is_nested=nesting > 0))
    return segments


def _merge_redirects(tokens: Sequence[str]) -> list[str]:
    """区切りとして分かれた `2>&1`・`&>` のリダイレクトを、1 つの単語に戻す。"""
    merged: list[str] = []
    for part in tokens:
        previous = merged[-1] if merged else ""
        if (
            (part == "&" and previous.endswith(("<", ">")))
            or previous.endswith(("<&", ">&"))
            or (previous == "&" and part.startswith(">"))
        ):
            merged[-1] += part
        else:
            merged.append(part)
    return merged


def _visit(walk: _Walk, segment: _Segment) -> None:
    """1 つの区間を処理し、作業フォルダの変更と削除先を記録する。"""
    # `&&` の並びが終わった: 並びの中の cd が実行されたかを特定できない
    if walk.is_chained and segment.before != "&&":
        walk.here, walk.is_chained = None, False
    # 括弧とブロックの中の区切りでは、外側の並びが続く
    if segment.before not in _LIST_OPERATORS and not segment.is_nested and walk.depth == 0:
        walk.list_here = walk.here
    words = list(segment.words)
    first = words[0] if words else ""
    walk.depth += (first in _BLOCK_STARTS) - (first in _BLOCK_ENDS)
    while words and (words[0] in _LEADING_WORDS or _ASSIGNMENT.match(words[0])):
        words.pop(0)
        walk.depth += bool(words) and words[0] in _BLOCK_STARTS
    name = os.path.basename(words[0]) if words else ""
    walk.is_untracked = (
        walk.is_untracked or name == "case" or any(_HERE_DOCUMENT in word for word in words)
    )
    is_other = name != "cd" and name not in _REMOVE_COMMANDS
    is_untracked_move = name in _UNTRACKED_MOVES or (is_other and not _MOVE_WORDS.isdisjoint(words))
    if is_untracked_move or walk.is_untracked:
        walk.here = None
    walk.has_function = walk.has_function or (segment.before, words, segment.after) == ("(", [], ")")
    # 後ろの cd が、繰り返しの 2 回目以降の削除先を変える
    if walk.has_repeated and (name == "cd" or is_untracked_move):
        walk.is_resolved = False
    if name == "cd":
        _change_folder(walk, segment, words[1:])
    elif name in _REMOVE_COMMANDS:
        _collect_removed(walk, words[1:])
    elif any(_REMOVE_WORD.search(word) for word in words):
        walk.is_resolved = False
    # `&` は、並びの全体をサブシェルで実行する: 並びの中の cd は、後ろのコマンドに影響しない
    if segment.after == "&" and walk.here != walk.list_here:
        walk.here, walk.is_chained = None, False


def _change_folder(walk: _Walk, segment: _Segment, arguments: Sequence[str]) -> None:
    """`cd` の変更先を、以後の相対パスの基準にする。実際に変わるかを特定できなければ None にする。"""
    names = [word for word in _without_redirects(arguments) if word == "-" or not word.startswith("-")]
    target = _expanded(names[0], walk.home) if names else walk.home
    # `||` の後の cd は、前のコマンドが成功すると実行されない
    is_conditional = (
        segment.is_nested
        or walk.depth > 0
        or segment.before in ("|", "||", "&")
        or segment.after in ("|", "&")
    )
    if (
        is_conditional
        or walk.is_untracked
        or target == "-"
        or _UNRESOLVED.search(target)
        or _WILDCARD.search(target)
        or (walk.here is None and not os.path.isabs(target))
    ):
        walk.here = None
        return
    folder = os.path.normpath(os.path.join(walk.here or "/", target))
    # 無いフォルダへの cd は失敗し、後ろのコマンドが元のフォルダで実行される
    walk.here = folder if os.path.isdir(folder) else None
    walk.is_chained = segment.before == "&&"


def _collect_removed(walk: _Walk, arguments: Sequence[str]) -> None:
    """`rm`・`rmdir` の引数を絶対パスにして記録する。特定できない引数があれば、特定できないことを記録する。"""
    names = _without_redirects(arguments)
    if "--" in names:
        position = names.index("--")
        names = [name for name in names[:position] if not name.startswith("-")] + names[position + 1 :]
    else:
        names = [name for name in names if not name.startswith("-")]
    if not names:
        walk.is_resolved = False
    for name in names:
        path = _expanded(name, walk.home)
        is_relative = not os.path.isabs(path)
        if _UNRESOLVED.search(path) or path.startswith("~") or (walk.here is None and is_relative):
            walk.is_resolved = False
            continue
        walk.has_repeated |= is_relative and (walk.depth > 0 or walk.has_function)
        joined = _joined(walk.here or "/", path)
        # 末尾の `/` は、リンク先を対象にする
        kind: TargetKind = "unknown" if joined.endswith("/") else "delete"
        walk.paths.append(TargetPath(path=_normalized(joined), kind=kind))


def _joined(folder: str, path: str) -> str:
    """相対パスを絶対パスにする。`..` を含む場合は、コマンドと同じく、リンクを解決したフォルダからたどる。"""
    joined = os.path.join(folder, path)
    if ".." not in Path(path).parts:
        return joined
    parent, name = os.path.split(joined.rstrip("/"))
    return os.path.realpath(joined) if name == ".." else os.path.join(os.path.realpath(parent), name)


def _without_redirects(words: Sequence[str]) -> list[str]:
    """リダイレクトと、その出力先を除く。"""
    kept: list[str] = []
    is_destination = False
    for word in words:
        if is_destination:
            is_destination = False
        elif _REDIRECT.match(word):
            is_destination = word[-1] in "<>"
        else:
            kept.append(word)
    return kept


def _expanded(word: str, home: str) -> str:
    """先頭の `~`・`$HOME`・`${HOME}` をホームのパスにする。"""
    return re.sub(r"^(?:~|\$HOME|\$\{HOME\})(?=/|$)", lambda _found: home, word)


def _normalized(path: str) -> str:
    """重なった `/` と `.`・`..` を除く。"""
    normalized = os.path.normpath(path)
    # POSIX は先頭の `//` を残す
    return normalized[1:] if normalized.startswith("//") else normalized


def _is_inside(path: str, folder: str) -> bool:
    """パスがフォルダ自体か、その中にあるか。"""
    return path == folder or path.startswith(f"{folder.rstrip('/')}/")


def _is_allowed(path: str, kind: TargetKind, roots: Sequence[str]) -> bool:
    """1 つのパスが、種類ごとに解決した場所で、どれかのフォルダの中にあるか。"""
    places: list[str] = []
    try:
        if kind != "delete":
            places.append(_resolved(path))
        if kind != "write":
            places.append(_resolved(os.path.dirname(path.rstrip("/"))))
    except OSError:
        # リンクの循環・権限の不足: 場所を確認できない
        return False
    return all(any(_is_inside(place, root) for root in roots) for place in places)


def _resolved(path: str) -> str:
    """シンボリックリンクを解決する。まだ無いファイルは、存在する最も近い親のフォルダまでを解決する。"""
    try:
        return os.path.realpath(path, strict=True)
    except FileNotFoundError:
        return os.path.realpath(path)
