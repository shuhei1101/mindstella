"""ワークスペースのバージョンとプラグインのバージョンを比べ、バージョンごとの手順を並べる・コピーを取って適用する・値を入れる・バージョンを書き換える。"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Literal, cast

import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import (
    ValidationError,
    best_match,  # pyright: ignore[reportUnknownVariableType] 型スタブが key の引数の型を持たない
)

from mindstella.features.migration.backup import Backup, restore_backup, take_backup
from mindstella.features.migration.migration_ops import StepError, apply_step, list_needed_values
from mindstella.shared.errors import (
    SchemaMismatchError,
    StepFailedError,
    StepsInvalidError,
    WorkspaceNewerError,
    WorkspaceNotFoundError,
    WriteFailedError,
)
from mindstella.shared.kinds import ID_PATTERN, LEGACY_SETTINGS_FILE, SETTINGS_FILE, records_root
from mindstella.shared.plugin_paths import PLUGIN_ROOT
from mindstella.shared.store import (
    SCHEMA_DIR,
    add_write_dates,
    as_dict,
    as_dicts,
    as_str,
    build_mismatch_error,
    dump_yaml,
    is_dict,
    load_workspace,
    schema_errors,
    sync_source_schemas,
    validate_workspace,
    write_failed,
    write_temp,
)
from mindstella.shared.versions import (
    Version,
    compare_versions,
    parse_release_version,
    read_applied_steps,
    read_plugin_version,
    read_workspace_version,
    write_workspace_version,
)

if TYPE_CHECKING:
    from pathlib import Path

# 変換のスクリプトが、そのまま残したファイルを報告する行の頭（変換は同じ値を自分で持つ）
KEPT_FILE_PREFIX = "kept_file: "

# 手順の報告の行の頭（手順のバージョンと番号）
_REPORT_PREFIX = re.compile(r"^v\d+\.\d+\.\d+ #\d+: ")

# 移せなかった値の報告の行を分けた数（項目の ID・キー・値）
_REPORT_FIELDS = 3

# バージョンごとの手順を配置する場所
MIGRATIONS_DIR = PLUGIN_ROOT / "migrations"

# 1 つのバージョンの手順を持つファイルの名前
STEPS_FILE = "steps.yaml"

# `steps.yaml` の構造のスキーマ
STEPS_SCHEMA = SCHEMA_DIR / "migration-steps.schema.json"

# コピーから戻せなかったときに、`StepFailedError` の `lines` へ追加する 1 行
_RESTORE_FAILED_LINE = "写しから戻せませんでした。写しは {ref} にあります"

# `values` のキーのパスの区切り
_KEY_PATH_SEPARATOR = "."

# バージョンのファイルが 2 行目を持たないとき、この版以上ならそのバージョンの手順を全て当て直し、より前なら当て直さない（2 行目を書き込む前に同じバージョンへ後から手順を追加したのは v0.14.0 だけ。`migrations/v0.14.0/` のバージョンの番号を変えるときは一緒に修正する）
UNTRACKED_STEPS_FROM = Version(0, 14, 0)


# 手順の操作の名前（`steps.yaml` の `steps[].op`）
type _StepOp = Literal[
    "rename_file", "move_dir", "delete", "rename_key", "set_default", "map_values", "call"
]


@dataclass(frozen=True, slots=True, kw_only=True)
class MigrationStep:
    """`steps.yaml` の 1 つの手順と、そのバージョン・番号。"""

    version: Version
    index: int
    op: _StepOp
    args: dict[str, object]
    folder: Path


@dataclass(frozen=True, slots=True, kw_only=True)
class NeededValue:
    """`set_default` の `ask` で、値が無いキー。"""

    file: str
    key: str
    description: str


@dataclass(frozen=True, slots=True, kw_only=True)
class MigrationReport:
    """`migrate` の結果。『ワークスペースの作成』が応答の `migration` にする。"""

    workspace_version: Version | None
    plugin_version: Version
    relation: Literal["older", "same", "newer"]
    steps: list[MigrationStep] = field(default_factory=list)
    needs_values: list[NeededValue] = field(default_factory=list)
    backup: Backup | None = None
    recorded: Version | None = None
    reports: list[str] = field(default_factory=list)
    # 値が要るキーに入れた仮の値（`{file, key, value}`）
    provisional: list[dict[str, str]] = field(default_factory=list)
    # 移せずに記録から消えた値（`{item, key, value}`）
    not_carried: list[dict[str, str]] = field(default_factory=list)
    # 移し替えの対象にせずにそのまま残したファイル（`{path, reason}`）
    kept_files: list[dict[str, str]] = field(default_factory=list)
    # 書き直したスキーマの複製と配信の設定のワークスペースからのパス
    source_files: list[str] = field(default_factory=list)


def list_versions(*, migrations_dir: Path = MIGRATIONS_DIR) -> list[Version]:
    """手順の配置先にあるバージョンのフォルダを、バージョンの順に返却する。バージョンの形式でないフォルダとファイルは含めない。"""
    found: list[Version] = []
    for path in migrations_dir.iterdir():
        # フォルダだけを確認する
        if not path.is_dir():
            continue
        try:
            found.append(parse_release_version(path.name))
        except ValueError:
            # バージョンの形式でない名前のフォルダは手順の配置先ではない
            continue
    return sorted(found)


def count_steps(version: Version, *, migrations_dir: Path = MIGRATIONS_DIR) -> int:
    """1 つのバージョンの移し替えの手順の数を返却する。バージョンのフォルダか `steps.yaml` が無ければ 0。"""
    # 手順の無いバージョン
    if not (migrations_dir / str(version) / STEPS_FILE).is_file():
        return 0
    return len(load_steps(version, migrations_dir=migrations_dir))


def load_steps(version: Version, *, migrations_dir: Path = MIGRATIONS_DIR) -> list[MigrationStep]:
    """1 つのバージョンの `steps.yaml` を読み込み、スキーマと突き合わせて手順に並べる。"""
    folder = migrations_dir / str(version)
    try:
        data = cast("object", yaml.safe_load((folder / STEPS_FILE).read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError) as error:
        msg = f"{version} の {STEPS_FILE} を読めません"
        raise StepsInvalidError(
            msg, [f"{version}/{STEPS_FILE}: {error}"]
        ) from error
    problems = _validate_steps(data)
    if problems:
        msg = f"{version} の {STEPS_FILE} が手順の形に合いません"
        raise StepsInvalidError(
            msg,
            [f"{version}/{STEPS_FILE}: {problem}" for problem in problems],
        )
    return [
        MigrationStep(
            version=version,
            index=index,
            op=cast("_StepOp", raw["op"]),
            args={key: value for key, value in raw.items() if key != "op"},
            folder=folder,
        )
        for index, raw in enumerate(as_dicts(as_dict(data)["steps"]), start=1)
    ]


def plan_migration(
    root: Path,
    *,
    from_version: Version | None = None,
    to_version: Version | None = None,
    migrations_dir: Path = MIGRATIONS_DIR,
) -> MigrationReport:
    """バージョンを比べ、`from` より後で `to` 以下のバージョンの手順と値が要るキーを返却する。何も書き込まない。"""
    require_migratable(root)
    workspace_version = read_workspace_version(root)
    plugin_version = read_plugin_version()
    relation = compare_versions(workspace_version, plugin_version)
    # 省いたバージョンは、ワークスペースのバージョン・プラグインのバージョンで埋める
    lower = from_version if from_version is not None else workspace_version
    upper = to_version if to_version is not None else plugin_version
    steps: list[MigrationStep] = []
    # ワークスペースのバージョンで埋めた: そのバージョンに後から追加した手順（適用し終えた数より後ろ）を先に並べる
    if from_version is None and lower is not None and lower <= upper and lower in list_versions(
        migrations_dir=migrations_dir
    ):
        applied = read_applied_steps(root)
        # 適用し終えた数が無い: v0.14.0 以上はそのバージョンの手順を全て当て直し、より前は適用し終えたものとして扱う
        if applied is None:
            applied = 0 if lower >= UNTRACKED_STEPS_FROM else len(
                load_steps(lower, migrations_dir=migrations_dir)
            )
        steps.extend(load_steps(lower, migrations_dir=migrations_dir)[applied:])
    for version in list_versions(migrations_dir=migrations_dir):
        # lower より後で upper 以下のバージョン（lower が None なら全て）
        if (lower is None or version > lower) and version <= upper:
            steps.extend(load_steps(version, migrations_dir=migrations_dir))
    return MigrationReport(
        workspace_version=workspace_version,
        plugin_version=plugin_version,
        relation=relation,
        steps=steps,
        needs_values=_collect_needed_values(root, steps, applied=False),
    )


def apply_migration(
    root: Path,
    *,
    from_version: Version | None = None,
    to_version: Version | None = None,
    migrations_dir: Path = MIGRATIONS_DIR,
) -> MigrationReport:
    """コピーを取ってから手順をバージョンの順に適用する。失敗したらコピーから戻して例外を送出する。バージョンのファイルは書き込まない。"""
    plan = plan_migration(
        root, from_version=from_version, to_version=to_version, migrations_dir=migrations_dir
    )
    # ワークスペースのバージョンの方が新規の
    if plan.relation == "newer":
        msg = (
            f"ワークスペースの版 {plan.workspace_version} はプラグインの版 "
            f"{plan.plugin_version} より新しいため移し替えられません。プラグインを更新してください"
        )
        raise WorkspaceNewerError(msg)
    # 適用する手順が無い: コピーを取らずに返却する
    if not plan.steps:
        return plan
    target_version = to_version if to_version is not None else plan.plugin_version
    backup = take_backup(root, target_version)
    reports: list[str] = []
    for step in plan.steps:
        try:
            _, report = apply_step(root, step)
        except StepError as error:
            raise _step_failed(root, step, backup, error) from error
        reports.extend(f"{step.version} #{step.index}: {line}" for line in report)
    return MigrationReport(
        workspace_version=plan.workspace_version,
        plugin_version=plan.plugin_version,
        relation=plan.relation,
        steps=plan.steps,
        needs_values=_collect_needed_values(root, plan.steps, applied=True),
        backup=backup,
        reports=reports,
    )


def migrate(root: Path, *, to_version: Version | None = None) -> MigrationReport:
    """手順を適用し、値が要るキーに仮の値を入れ、バージョンを書き込み、スキーマの複製と配信の設定をそろえる。"""
    report = apply_migration(root, to_version=to_version, migrations_dir=MIGRATIONS_DIR)
    # 適用する手順が無く、バージョンが同じ: スキーマの複製と配信の設定だけをそろえる
    if not report.steps and report.relation == "same":
        return replace(report, source_files=_sync_source_files(root))
    # プラグインのバージョンより前までを適用した: 仮の値もバージョンも書き込まない
    if to_version is not None and to_version < report.plugin_version:
        return report
    # 題名はフォルダの名前、ほかのキーは空文字を仮の値にする
    provisional = [
        {
            "file": needed.file,
            "key": needed.key,
            "value": root.resolve().name if needed.key == "summary" else "",
        }
        for needed in report.needs_values
    ]
    try:
        set_values(root, [(entry["file"], entry["key"], entry["value"]) for entry in provisional])
        recorded = record_version(root)
    except (SchemaMismatchError, WriteFailedError):
        # 適用した後のワークスペースが合わない・書き込めない: コピーから戻して例外を送出する
        if report.backup is not None:
            restore_backup(root, report.backup)
        raise
    # バージョンを書き込んだ後なので、スキーマの複製・配信の設定が書き込めなくてもコピーから戻さない
    source_files = _sync_source_files(root)
    # 手順のバージョンと番号の頭（`v0.14.0 #1: `）を除外する
    lines = [_REPORT_PREFIX.sub("", line, count=1) for line in report.reports]
    return replace(
        report,
        recorded=recorded,
        provisional=provisional,
        not_carried=[_not_carried_of(line) for line in lines if not line.startswith(KEPT_FILE_PREFIX)],
        kept_files=[_kept_file_of(line) for line in lines if line.startswith(KEPT_FILE_PREFIX)],
        source_files=source_files,
    )


def _sync_source_files(root: Path) -> list[str]:
    """スキーマの複製と配信の設定をそろえ、書き直したファイルのパスを返却する。"""
    return [*sync_source_schemas(root), *add_write_dates(root)]


def _kept_file_of(line: str) -> dict[str, str]:
    """そのまま残したファイルの報告の 1 行を `{path, reason}` にする。"""
    path, _, reason = line.removeprefix(KEPT_FILE_PREFIX).partition(": ")
    return {"path": path, "reason": reason}


def _not_carried_of(line: str) -> dict[str, str]:
    """手順の報告の 1 行を `{item, key, value}` にする（`{ID}: {キー}: {値}`・`config.yaml: {キー}: {値}` でない行は値だけにする）。"""
    parts = line.split(": ", _REPORT_FIELDS - 1)
    # 項目の ID か設定のファイル・キー・値の 3 つに分かれる
    if len(parts) == _REPORT_FIELDS and (ID_PATTERN.match(parts[0]) or parts[0] == SETTINGS_FILE):
        return {"item": parts[0], "key": parts[1], "value": parts[2]}
    return {"item": "", "key": "", "value": line}


def set_values(root: Path, assignments: list[tuple[str, str, str]]) -> None:
    """値が要るキーに値を入れる。バージョンのファイルは書き込まない。"""
    require_migratable(root)
    # ファイルごとに、入れる値を引き渡した順にまとめる
    by_file: dict[str, list[tuple[str, str]]] = {}
    for file_name, key_path, value in assignments:
        by_file.setdefault(file_name, []).append((key_path, value))
    targets: dict[Path, str] = {}
    for file_name, pairs in by_file.items():
        path = _inside(root, file_name)
        data = _load_mapping(path, file_name)
        for key_path, value in pairs:
            _put(data, key_path, value, file_name)
        targets[path] = dump_yaml(data)
    _replace_all(targets)


def record_version(root: Path, *, to_version: Version | None = None) -> Version:
    """ワークスペースを点検し、スキーマに合えばバージョンのファイルを書き込む。"""
    target = to_version if to_version is not None else read_plugin_version()
    current = read_workspace_version(root)
    # ワークスペースのバージョンの方が新規の
    if current is not None and current > target:
        msg = (
            f"ワークスペースの版 {current} は書く版 {target} より新しいため書き換えられません。"
            "プラグインを更新してください"
        )
        raise WorkspaceNewerError(msg)
    problems = validate_workspace(load_workspace(root))
    if problems:
        raise build_mismatch_error(problems)
    write_workspace_version(root, target, applied=count_steps(target))
    return target


def _validate_steps(data: object) -> list[str]:
    """`steps.yaml` の中身を手順の構造のスキーマと突き合わせ、合わない箇所の行を返却する。"""
    schema = as_dict(cast("object", json.loads(STEPS_SCHEMA.read_text(encoding="utf-8"))))
    validator = Draft202012Validator(schema)
    lines: list[str] = []
    for error in schema_errors(validator, data):
        # oneOf で除外されたときは、最も近い候補の理由を出す
        chosen = cast("ValidationError", best_match(error.context)) if error.context else error
        lines.append(f"{chosen.json_path}: {chosen.message}")
    return lines


def _collect_needed_values(
    root: Path, steps: list[MigrationStep], *, applied: bool
) -> list[NeededValue]:
    """各手順の値が要るキーを集める。同じファイル・キーは 1 つにし、ファイル名は全ての手順を適用した後の名前にする。"""
    needed: dict[tuple[str, str], NeededValue] = {}
    for position, step in enumerate(steps):
        later_steps = steps[position + 1 :]
        # 手順を適用した後は、後の手順で改めた先のファイルを読み込む。適用する前は、今のファイルを読み込む
        target = (
            replace(step, args={**step.args, "file": renamed_file(as_str(step.args["file"]), later_steps)})
            if applied and "file" in step.args
            else step
        )
        for value in list_needed_values(root, target):
            # 値が要るキーは、改めた先の名前で返却する
            file_name = renamed_file(value.file, later_steps)
            needed.setdefault((file_name, value.key), replace(value, file=file_name))
    return list(needed.values())


def _step_failed(
    root: Path, step: MigrationStep, backup: Backup, error: StepError
) -> StepFailedError:
    """コピーから戻し、失敗したバージョン・番号・操作・理由を持つ例外を作る。戻せなければコピーの場所を添える。"""
    lines: list[str] = []
    try:
        restore_backup(root, backup)
    except OSError:
        # 戻せなかった: 利用者が戻せるよう、コピーの場所を通知する
        lines.append(_RESTORE_FAILED_LINE.format(ref=backup.ref))
    except WriteFailedError as failed:
        # git が上限までに終わらなかった: 復元の方法を含む理由を通知する
        lines.append(str(failed))
    return StepFailedError(f"{step.version} の手順 {step.index}（{step.op}）: {error}", lines)


def require_migratable(root: Path) -> None:
    """`.mindstella/config.yaml`、直下の `config.yaml`・`mindmap.yaml`（前のバージョンの設定ファイル）のどれかがあるかを確認し、どれも無ければ例外を送出する。"""
    if (
        (records_root(root) / SETTINGS_FILE).is_file()
        or (root / SETTINGS_FILE).is_file()
        or (root / LEGACY_SETTINGS_FILE).is_file()
    ):
        return
    msg = f"ワークスペースがありません: {root}"
    raise WorkspaceNotFoundError(msg)


def renamed_file(file: str, later_steps: list[MigrationStep]) -> str:
    """ファイル名を、その後に並ぶ `rename_file` を順に辿った先の名前にする。"""
    current = file
    for step in later_steps:
        # 今の名前を動かす手順: 動かした先の名前にする
        if step.op == "rename_file" and step.args["from"] == current:
            current = as_str(step.args["to"])
    return current


def _inside(root: Path, file_name: str) -> Path:
    """ワークスペースの中のファイルのパスを組む。外を指すなら例外を送出する。"""
    path = (root / file_name).resolve()
    # ワークスペースの外を指している
    if not path.is_relative_to(root.resolve()):
        raise SchemaMismatchError([f"{file_name}: (全体): ワークスペースの外は指せません"])
    return path


def _load_mapping(path: Path, file_name: str) -> dict[str, object]:
    """YAML を読み込み、一番上が辞書であることを確認する。"""
    try:
        data = cast("object", yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError) as error:
        raise SchemaMismatchError([f"{file_name}: (全体): 読めません"]) from error
    # 一番上が辞書でない
    if not is_dict(data):
        raise SchemaMismatchError([f"{file_name}: (全体): 辞書ではありません"])
    return data


def _put(data: dict[str, object], key_path: str, value: str, file_name: str) -> None:
    """キーのパスを辿って値を配置する。途中の辞書が無ければ作る。"""
    *parents, last = key_path.split(_KEY_PATH_SEPARATOR)
    current = data
    for part in parents:
        child = current.setdefault(part, {})
        # 途中が辞書でない
        if not is_dict(child):
            raise SchemaMismatchError([f"{file_name}: {key_path}: {part} は辞書ではありません"])
        current = child
    current[last] = value


def _replace_all(targets: dict[Path, str]) -> None:
    """全てのファイルを一時ファイルに書き込んでから、置き換える。失敗したら残った一時ファイルを削除する。"""
    temps: dict[Path, Path] = {}
    # 書き込み・置き換えの途中のファイル（失敗の行に出す）
    path: Path | None = None
    try:
        for path, text in targets.items():
            temps[path] = write_temp(path, text)
        for path, temp in temps.items():
            os.replace(temp, path)
    except OSError as error:
        # 置き換えられなかった一時ファイルは残さない
        for temp in temps.values():
            temp.unlink(missing_ok=True)
        # ファイルに触れる前の失敗: そのまま送出する
        if path is None:
            raise
        raise write_failed(path, error) from error
