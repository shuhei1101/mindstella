"""『ルール索引の切り替え』のスクリプトが共有する、対象の固定値と索引の編集・照合の処理。"""

from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

# 端末の rule-inject の develop の worktree。索引の照合に、フックと同じ処理を使用する
sys.path.insert(0, "/home/shuhei2441/repo/rule-inject/.claude/worktrees/develop/src")
try:
    from rule_inject.features.index import (
        exclude_project,
        match_path,
        match_tool,
        read_index_text,
    )
    from rule_inject.features.index.types import IndexEntry, MatchedRule
except ImportError as error:
    print("前提確認: failed")
    print(f"rule_inject を import できない: {error}")
    sys.exit(1)

# 端末の rule-inject が参照する knowledge の develop の worktree
KNOWLEDGE = Path("/home/shuhei2441/repo/knowledge/.claude/worktrees/develop")
INDEX_NAME = "rules.yaml"
BRANCH = "develop"
OLD_REF = "design-schemas/v16.0.2"
PROJECT = "mindstella"
# 変更後の文書を案内するエントリを既に持つプロジェクト。このプロジェクトの条件の隣に PROJECT を追加する
MIGRATED_PROJECT = "rule-inject"
# 案内が変わらないことを確認する、ほかの監視対象
OTHER_PROJECTS = (MIGRATED_PROJECT, "ai-monitor", "claude-balancer")
type Refs = frozenset[str | None]
OLD_REFS: Refs = frozenset({OLD_REF})
NEW_REFS: Refs = frozenset({None})
NO_REFS: Refs = frozenset()
EXCLUDE_GLOB = f'"**/{PROJECT}/**"'
PATH_PREFIX = f'"**/{PROJECT}/**/'
MIGRATED_PATH_PREFIX = f'"**/{MIGRATED_PROJECT}/**/'
V_MODEL_RULE = "docs/rule/dev-v-model.yaml"
# モジュール構成の設計書を持たないため、変更後のスキーマも案内しない
MODULE_RULE = "schemas/design/module.schema.yaml"
# パスの glob の波括弧の中の、モジュール構成のフォルダ
MODULE_FOLDER_ITEM = re.compile(r",module(?=[,}])")
# モジュール構成を対象にする操作（パス・種類・文書 ID）。種類と文書 ID の条件はほかのプロジェクトと共通の
# ため、mindstella のみを除外できない。変更前の文書が案内されないことのみを確認する
MODULE_OPERATION = re.compile(r"docs/module/|\"module\"|\"MOD-")
# 実装ファイルのエントリに追加する glob。Python の `scripts/` と、TypeScript・CSS の `frontend/src/` の両方に該当する
CODE_GLOB = f'{PATH_PREFIX}{{src,hooks,scripts}}/**/*.{{py,ts,tsx,css}}"'
CODE_PATHS = (
    "plugins/sample/skills/sample/scripts/sample.py",
    "plugins/sample/hooks/sample.py",
    "frontend/src/sample/sample.ts",
    "frontend/src/sample/sample.tsx",
    "frontend/src/sample/sample.css",
)
# 1 行のリストの値 1 つ。引用符の中のカンマ（glob の波括弧）では区切らない
INLINE_ITEM = re.compile(r""""[^"]*"|'[^']*'|[^,\s]+""")
# 1 行のリストに追加した、PROJECT の名前とパスの値
INLINE_ADDED = re.compile(rf', (?:{PROJECT}(?=[,\]])|"\*\*/{PROJECT}/\*\*[^"]*")')
WRITE_TOOL = "mcp__plugin_project-index_project-index__write_docs"
# git の 1 回の実行の上限（秒）。rule-inject の非機能要件「更新のコマンドの打ち切り」の git と同じ値
GIT_TIMEOUT_SECONDS = 60
# origin との通信の試行回数の上限。最も長い `publish` は、fetch 3 回・push 3 回・push の前の再判定の fetch 2 回で
# 8 × 60 秒 + 間隔 12 秒 = 492 秒になり、コマンドの待ちの上限（600 秒）に収まる。4 回にすると 600 秒を超える
NETWORK_ATTEMPTS = 3
# 再試行の間隔の基準（秒）。試行ごとに 2 倍にし、ジッターで 50〜100% にする
RETRY_BASE_SECONDS = 2
# 一時的な通信エラーの stderr。認証の失敗と push の拒否は含めない
TRANSIENT_ERROR = re.compile(
    r"Could not resolve host|Temporary failure in name resolution|Failed to connect"
    r"|Couldn't connect|Connection (?:timed out|reset|refused|closed)|Operation timed out"
    r"|requested URL returned error: 5\d\d|RPC failed|early EOF|unexpected disconnect"
    r"|SSL_ERROR_SYSCALL|SSL_read|GnuTLS recv error",
    re.IGNORECASE,
)
APPLY_SUBJECT = (
    f"ルール索引の設計書のスキーマの案内を、{PROJECT} も design-schemas/v17.0.0 以降へ切り替える"
)
REVERT_SUBJECT = f"ルール索引の設計書のスキーマの案内の、{PROJECT} の切り替えを取り消す"
COMMIT_BODY = "https://github.com/shuhei1101/mindstella/issues/1116 の対応。"


class StepError(Exception):
    """手順の失敗。`step` は結果の行の手順の名前。"""

    def __init__(self, *, step: str, reason: str) -> None:
        super().__init__(reason)
        self.step = step


class TransientError(StepError):
    """再試行で解消する見込みがある、origin との通信の失敗。"""


@dataclass(frozen=True, slots=True, kw_only=True)
class Case:
    """照合を確認する操作 1 つ。"""

    # 失敗した操作を示す表示名
    name: str
    # 案内されるルール（索引の `rule` の値）
    rule: str
    # 操作を実行するセッションを起動したプロジェクトの直下。None は起動したプロジェクトで除外しない
    project_dir: str | None
    # 索引のエントリとの照合
    match: Callable[[Sequence[IndexEntry]], list[MatchedRule]]
    # 切り替えの前と後に案内される文書の `ref`。`ref` を指定しない案内は None。
    # ほかのプロジェクトの操作は、PROJECT の条件を取り除いた索引の案内と比べるため、値を持たない
    expected: tuple[Refs, Refs] | None


def run_git(step: str, *args: str, cwd: Path = KNOWLEDGE) -> str:
    """git を 1 回実行して標準出力を返却する。失敗は StepError にする。"""
    command = ["git", *args]
    try:
        done = subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
            # stderr を英語にして分類し、認証の入力待ちで止まらないようにする
            env={**os.environ, "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0"},
        )
    except subprocess.TimeoutExpired as error:
        raise TransientError(
            step=step, reason=f"{' '.join(command)}\n{GIT_TIMEOUT_SECONDS} 秒を過ぎた"
        ) from error
    if done.returncode != 0:
        kind = TransientError if TRANSIENT_ERROR.search(done.stderr) else StepError
        raise kind(step=step, reason=f"{' '.join(command)}\n{done.stderr.strip()}")
    return done.stdout


def wait_before_retry(attempt: int) -> None:
    """`attempt` 回目（1 始まり）の失敗の後、再試行の間隔だけ待つ。"""
    limit = RETRY_BASE_SECONDS * (1 << (attempt - 1))
    time.sleep(random.SystemRandom().uniform(limit / 2, limit))


def run_git_network(step: str, *args: str) -> str:
    """origin と通信する冪等な git を、一時的な通信エラーの場合のみ上限まで再試行する。"""
    for attempt in range(1, NETWORK_ATTEMPTS):
        try:
            return run_git(step, *args)
        except TransientError:
            wait_before_retry(attempt)
    return run_git(step, *args)


def contains(step: str, descendant: str, commit: str) -> bool:
    """`descendant` の履歴が `commit` を含むかを返却する。"""
    return not run_git(step, "rev-list", "-n", "1", commit, "--not", descendant).strip()


def push_commit(step: str, commit: str, ref: str) -> None:
    """コミットを origin の develop へプッシュする。再試行の前に、プッシュ済みかを再判定する。"""
    attempt = 1
    while True:
        try:
            if attempt > 1:
                run_git(step, "fetch", "origin", f"+refs/heads/{BRANCH}:{ref}")
                if contains(step, ref, commit):
                    return
            run_git(step, "push", "origin", f"{commit}:refs/heads/{BRANCH}")
        except TransientError:
            if attempt == NETWORK_ATTEMPTS:
                raise
            wait_before_retry(attempt)
            attempt += 1
        else:
            return


def split_entries(text: str) -> tuple[list[str], list[list[str]]]:
    """索引を、エントリの前の行と、エントリごとの行に分ける。"""
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith("  - ")]
    if not starts:
        raise StepError(step="前提確認", reason=f"{INDEX_NAME} にエントリが無い")
    ends = [*starts[1:], len(lines)]
    return lines[: starts[0]], [lines[a:b] for a, b in zip(starts, ends, strict=True)]


def join_entries(head: Sequence[str], blocks: Sequence[Sequence[str]]) -> str:
    """`split_entries` の逆に、索引の文字列へ戻す。"""
    return "\n".join([*head, *(line for block in blocks for line in block)]) + "\n"


def is_old(block: Sequence[str]) -> bool:
    """変更前のタグを指定するエントリかを返却する。"""
    return any(OLD_REF in line for line in block)


def is_migrated(block: Sequence[str]) -> bool:
    """変更後の文書を MIGRATED_PROJECT に案内するエントリかを返却する。"""
    return not is_old(block) and (
        MIGRATED_PROJECT in list_values(block, "args", "source")
        or any(MIGRATED_PATH_PREFIX in line for line in block)
    )


def rule_of(block: Sequence[str]) -> str:
    """エントリの `rule` の値を返却する。"""
    return block[0].removeprefix("  - rule: ").strip()


def key_range(block: Sequence[str], *keys: str) -> tuple[int, int] | None:
    """入れ子のキーをたどり、最後のキーの行とその値の行の範囲を返却する。キーが無ければ None。"""
    start, end = 0, len(block)
    for depth, key in enumerate(keys):
        # エントリの直下のキーは 4 桁、その中のキーは 6 桁の字下げで並ぶ
        indent = " " * (4 + 2 * depth)
        found = next((i for i in range(start, end) if block[i].startswith(f"{indent}{key}:")), None)
        if found is None:
            return None
        start, stop = found, found + 1
        while stop < end and block[stop].startswith(f"{indent}  "):
            stop += 1
        end = stop
    return start, end


def list_values(block: Sequence[str], *keys: str) -> list[str]:
    """リストの値を、引用符を除いて返却する（1 行のリストとブロックのリストの両方）。"""
    found = key_range(block, *keys)
    if found is None:
        return []
    inline = block[found[0]].split(":", 1)[1].strip()
    values = (
        INLINE_ITEM.findall(inline.strip("[]"))
        if inline
        else [line.strip().removeprefix("- ") for line in block[found[0] + 1 : found[1]]]
    )
    return [value.strip(" \"'") for value in values]


def with_value(block: Sequence[str], value: str, *keys: str) -> list[str]:
    """リストの末尾に値を追加する。既にある値は追加しない。"""
    result = list(block)
    found = key_range(block, *keys)
    if found is None:
        raise StepError(step="前提確認", reason=f"{block[0].strip()} に {'.'.join(keys)} が無い")
    if value.strip('"') in list_values(block, *keys):
        return result
    start, end = found
    if block[start].endswith("]"):
        # 1 行のリスト
        result[start] = f"{block[start].removesuffix(']')}, {value}]"
    else:
        # ブロックのリスト。字下げを最後の値に合わせる
        last = block[end - 1]
        result.insert(end, f"{last[: last.index('- ')]}- {value}")
    return result


def without_project(block: Sequence[str], *keys: str) -> list[str]:
    """リストから、PROJECT の名前とパスの値のみを取り除く。"""
    found = key_range(block, *keys)
    if found is None:
        return list(block)
    start, end = found
    if block[start].endswith("]"):
        # 1 行のリスト
        return [*block[:start], INLINE_ADDED.sub("", block[start]), *block[start + 1 :]]
    # ブロックのリスト
    kept = [
        line
        for line in block[start + 1 : end]
        if line.strip() not in {f"- {PROJECT}", f"- {EXCLUDE_GLOB}"}
        and not line.strip().startswith(f"- {PATH_PREFIX}")
    ]
    return [*block[: start + 1], *kept, *block[end:]]


def exclude_from_old(block: Sequence[str]) -> list[str]:
    """変更前の文書を案内するエントリから、PROJECT を除外する。"""
    result = list(block)
    if key_range(result, "paths") is not None:
        result = with_value(result, EXCLUDE_GLOB, "exclude")
    if key_range(result, "args") is not None:
        result = with_value(result, PROJECT, "exclude_args", "source")
    # 起動したプロジェクトで除外するキーを持つ場合のみ、PROJECT も除外する
    if key_range(result, "projects", "exclude") is not None:
        result = with_value(result, PROJECT, "projects", "exclude")
    return result


def include_in_migrated(block: Sequence[str]) -> list[str]:
    """変更後の文書を案内するエントリの対象に、PROJECT を追加する。"""
    # モジュール構成のスキーマは案内しない
    if rule_of(block) == MODULE_RULE:
        return list(block)
    result = list(block)
    # 引数の条件が無いエントリは、実装ファイルのエントリ
    if key_range(result, "args") is None:
        return with_value(result, CODE_GLOB, "paths")
    result = with_value(result, PROJECT, "args", "source")
    for glob in list_values(block, "paths"):
        if f'"{glob}'.startswith(MIGRATED_PATH_PREFIX):
            added = f'"{glob}"'.replace(MIGRATED_PATH_PREFIX, PATH_PREFIX, 1)
            result = with_value(result, MODULE_FOLDER_ITEM.sub("", added), "paths")
    return result


def switched(text: str) -> str:
    """PROJECT を変更後の文書へ切り替えた索引を返却する。切り替え済みなら同じ文字列になる。"""
    head, blocks = split_entries(text)
    # 変更後のエントリは、変更前のエントリと 1 対 1 のものと、実装ファイルの 1 件。
    # モジュール構成のエントリは案内の対象に含めないため、有無を問わない
    old_rules = [rule_of(b) for b in blocks if is_old(b) and rule_of(b) != MODULE_RULE]
    migrated_rules = [rule_of(b) for b in blocks if is_migrated(b) and rule_of(b) != MODULE_RULE]
    if not old_rules or sorted([*old_rules, V_MODEL_RULE]) != sorted(migrated_rules):
        raise StepError(
            step="前提確認",
            reason=f"変更前のエントリ {len(old_rules)} 件と、変更後のエントリ {len(migrated_rules)} 件が対応しない",
        )
    result: list[list[str]] = []
    for block in blocks:
        if is_old(block):
            result.append(exclude_from_old(block))
        elif is_migrated(block):
            result.append(include_in_migrated(block))
        else:
            result.append(block)
    updated = join_entries(head, result)
    # 一部のみに PROJECT の条件がある索引は、変更前か適用済みかを判定できない
    if text not in (updated, restored(text)):
        raise StepError(step="前提確認", reason=f"一部のエントリのみに {PROJECT} の条件がある")
    return updated


def restored(text: str) -> str:
    """`switched` が追加した PROJECT の条件のみを取り除いた索引を返却する。"""
    head, blocks = split_entries(text)
    result: list[list[str]] = []
    for block in blocks:
        updated = block
        if is_old(block) or is_migrated(block):
            for keys in (
                ("paths",),
                ("exclude",),
                ("args", "source"),
                ("exclude_args", "source"),
                ("projects", "exclude"),
            ):
                updated = without_project(updated, *keys)
        result.append(updated)
    return join_entries(head, result)


def _sample_paths(glob: str) -> list[str]:
    """glob の波括弧を展開し、ワイルドカードを固定の名前に置き換えた相対パスを返却する。"""
    match = re.search(r"\{([^}]*)\}", glob)
    if match is not None:
        return [
            path
            for option in match.group(1).split(",")
            for path in _sample_paths(glob[: match.start()] + option + glob[match.end() :])
        ]
    path = glob.removeprefix("**/").replace("**/", "sample/").replace("**", "sample.py")
    return [path.replace("*", "sample")]


def _path_match(path: str) -> Callable[[Sequence[IndexEntry]], list[MatchedRule]]:
    """ファイルへの書き込みとの照合を作る。"""
    return lambda entries: match_path(entries, path, "write")


def _tool_match(
    source: str | None, operation: dict[str, str]
) -> Callable[[Sequence[IndexEntry]], list[MatchedRule]]:
    """`write_docs` の呼び出しとの照合を作る。`source` が None の場合は引数を省略する。"""
    arguments = {} if source is None else {"source": source}
    return lambda entries: match_tool(
        entries, WRITE_TOOL, {**arguments, "operations": [{**operation}]}
    )


def _sample_ids(pattern: str) -> list[str]:
    """`re:^SC-`・`re:^(NFR|ARCH)-` の形のパターンに該当する文書 ID を返却する。"""
    body = pattern.removeprefix("re:^").removesuffix("-").strip("()")
    return [f"{prefix}-1-1" for prefix in body.split("|")]


def _root(project: str) -> str:
    """プロジェクトの develop の worktree の直下を返却する。"""
    return f"/home/shuhei2441/repo/{project}/.claude/worktrees/develop"


def _entry_cases(block: Sequence[str]) -> list[Case]:
    """変更前のエントリ 1 件の全ての条件について、全てのプロジェクトの操作を作る。"""
    rule = rule_of(block)
    paths = [path for glob in list_values(block, "paths") for path in _sample_paths(glob)]
    operations = [{"kind": kind} for kind in list_values(block, "args", "operations.kind")]
    operations += [
        {"id": sample}
        for pattern in list_values(block, "args", "operations.id")
        for sample in _sample_ids(pattern)
    ]
    after = NO_REFS if rule == MODULE_RULE else NEW_REFS
    cases: list[Case] = []
    for project in (PROJECT, *OTHER_PROJECTS):
        expected = (OLD_REFS, after) if project == PROJECT else None
        cases += [
            Case(
                name=f"{project}: {path}",
                rule=rule,
                project_dir=None,
                match=_path_match(f"{_root(project)}/{path}"),
                expected=expected,
            )
            for path in paths
        ]
        cases += [
            Case(
                name=f"{project}: write_docs {json.dumps(operation)}",
                rule=rule,
                project_dir=None,
                match=_tool_match(project, operation),
                expected=expected,
            )
            for operation in operations
        ]
    # 起動したプロジェクトで除外するエントリは、`source` を省略した操作にも変更前の文書を案内しない
    if key_range(block, "projects", "exclude") is not None:
        cases += [
            Case(
                name=f"{project}: write_docs {json.dumps(operation)}（source を省略）",
                rule=rule,
                project_dir=_root(project),
                match=_tool_match(None, operation),
                expected=(OLD_REFS, NO_REFS) if project == PROJECT else None,
            )
            for project in (PROJECT, *OTHER_PROJECTS)
            for operation in operations
        ]
    return cases


def build_cases(text: str) -> list[Case]:
    """変更前のエントリの条件と、実装ファイルのパスから、照合する操作を作る。"""
    cases = [
        case for block in split_entries(text)[1] if is_old(block) for case in _entry_cases(block)
    ]
    cases += [
        Case(
            name=f"{project}: {path}",
            rule=V_MODEL_RULE,
            project_dir=None,
            match=_path_match(f"{_root(project)}/{path}"),
            expected=(NO_REFS, NEW_REFS) if project == PROJECT else None,
        )
        for project in (PROJECT, *OTHER_PROJECTS)
        for path in CODE_PATHS
    ]
    return cases


def guided_refs(text: str, cases: Sequence[Case]) -> list[Refs]:
    """索引と操作を照合し、操作ごとに案内される文書の `ref` を返却する。"""
    content = read_index_text(str(KNOWLEDGE / INDEX_NAME), text, {})
    if any(outcome.entry is None for outcome in content.outcomes):
        raise StepError(step="索引の読み込み", reason="読み飛ばされるエントリがある")
    # 起動したプロジェクトごとに、照合に使用するエントリを決める
    entries = {
        project_dir: [
            outcome.entry
            for outcome in exclude_project(content, project_dir).outcomes
            if outcome.entry is not None and outcome.status == "effective"
        ]
        for project_dir in {case.project_dir for case in cases}
    }
    result: list[Refs] = []
    for case in cases:
        location = str(KNOWLEDGE / case.rule)
        matched = case.match(entries[case.project_dir])
        tools = [tool for rule in matched if rule.location == location for tool in rule.read_tools]
        result.append(
            frozenset(None if (ref := tool.args.get("ref")) is None else str(ref) for tool in tools)
        )
    return result


def failed_cases(text: str, *, switched_index: bool) -> tuple[list[str], int]:
    """索引と全ての操作を照合し、期待と違う操作の説明と、照合した操作の数を返却する。"""
    cases = build_cases(text)
    failures: list[str] = []
    for case, refs, base in zip(
        cases, guided_refs(text, cases), guided_refs(restored(text), cases), strict=True
    ):
        if case.expected is None:
            # ほかのプロジェクトの案内は、PROJECT の条件の有無で変わらない
            expected, passed = base, refs == base
        elif switched_index:
            expected = case.expected[1]
            passed = refs == expected or (
                case.rule != MODULE_RULE
                and MODULE_OPERATION.search(case.name) is not None
                and refs <= expected
            )
        else:
            # 切り替えの前から変更後の文書も案内される操作があるため、変更前の文書が含まれるかのみを確認する
            expected = case.expected[0]
            passed = expected <= refs
        if not passed:
            failures.append(
                f"{case.name}（{case.rule}）: {sorted(map(str, refs))}（期待は {sorted(map(str, expected))}）"
            )
    return failures, len(cases)


def commit_index(step: str, updated: str, subject: str, ref: str) -> str:
    """端末の worktree とブランチを切り替えずに、一時の worktree でコミットし、その SHA を返却する。"""
    folder = KNOWLEDGE.parent / f"reflection-rule-index-{PROJECT}"
    # 前の実行が強制終了で残した一時の worktree
    if folder.exists():
        run_git(step, "worktree", "remove", "--force", str(folder))
    run_git(step, "worktree", "add", "--detach", str(folder), ref)
    try:
        (folder / INDEX_NAME).write_text(updated, encoding="utf-8")
        run_git(step, "commit", "-m", subject, "-m", COMMIT_BODY, "--", INDEX_NAME, cwd=folder)
        return run_git(step, "rev-parse", "HEAD", cwd=folder).strip()
    finally:
        run_git(step, "worktree", "remove", "--force", str(folder))


def publish(
    step: str, transform: Callable[[str], str], subject: str, *, switched_index: bool
) -> None:
    """origin の develop への反映と、端末の worktree への取り込みを、未適用のもののみ実行する。"""
    ref = f"refs/reflection/rule-index-{PROJECT}"
    run_git_network(step, "fetch", "origin", f"+refs/heads/{BRANCH}:{ref}")
    if not contains("前提確認", ref, "HEAD"):
        raise StepError(
            step="前提確認", reason=f"{KNOWLEDGE} に、origin へ未プッシュのコミットがある"
        )
    text = run_git(step, "show", f"{ref}:{INDEX_NAME}")
    updated = transform(text)
    failures, _ = failed_cases(updated, switched_index=switched_index)
    if failures:
        raise StepError(step="検証", reason="\n".join(failures))
    print("検証: ok")
    target = ref
    if updated == text:
        print(f"{step}: skipped")
    else:
        target = commit_index(step, updated, subject, ref)
        push_commit(step, target, ref)
        print(f"{step}: changed")
    merge_step = "端末の worktree への取り込み"
    if contains(merge_step, "HEAD", target):
        print(f"{merge_step}: skipped")
        return
    run_git(merge_step, "merge", "--ff-only", target)
    print(f"{merge_step}: changed")


def check_worktree() -> str:
    """端末の worktree が develop で、未コミットの変更が無いことを確認し、索引の内容を返却する。"""
    branch = run_git("前提確認", "branch", "--show-current").strip()
    if branch != BRANCH:
        raise StepError(
            step="前提確認", reason=f"{KNOWLEDGE} のブランチが {branch}（想定は {BRANCH}）"
        )
    changed = run_git("前提確認", "status", "--porcelain", "--untracked-files=no").strip()
    if changed:
        raise StepError(step="前提確認", reason=f"{KNOWLEDGE} に未コミットの変更がある\n{changed}")
    return (KNOWLEDGE / INDEX_NAME).read_text(encoding="utf-8")


def report(error: StepError) -> int:
    """失敗した手順の結果の行と理由を出力し、終了コードを返却する。"""
    print(f"{error.step}: failed")
    print(error)
    return 1
