"""ワークスペースの YAML と本文の読み込み・検証・採番・書き込み。"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import tempfile
from collections.abc import Callable, Collection, Generator, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, TYPE_CHECKING, Literal, TypeGuard, cast, overload

import yaml
from jsonschema import Draft202012Validator, ValidationError
from referencing import Registry
from referencing.jsonschema import DRAFT202012, Schema, SchemaRegistry

from mindstella.shared.errors import (
    ConcurrentWriteError,
    ItemNotFoundError,
    RootFolderExistsError,
    SchemaMismatchError,
    WorkspaceExistsError,
    WorkspaceNotFoundError,
    WriteFailedError,
)
from mindstella.shared.files_serve import FILES_DIR
from mindstella.shared.kinds import (
    BODY_DIR,
    HISTORY_FILE,
    KINDS,
    LEGACY_SETTINGS_FILE,
    RECORD_DIR,
    SETTINGS_FILE,
    Kind,
    body_root,
    kind_of_id,
    records_root,
    status_with,
    statuses_with,
    workspace_path,
)
from mindstella.shared.plugin_paths import PLUGIN_ROOT
from mindstella.shared.readme import README_FILE, write_readme
from mindstella.shared.tag_text import duplicate_tag_indexes
from mindstella.shared.workspace_id import workspace_id_for
from mindstella.shared.yaml_cache import YamlCache

if TYPE_CHECKING:
    import threading

    from mindstella.shared.record_types import (
        DecisionItem,
        DecisionOption,
        DocItem,
        EditsFileRecord,
        Item,
        Settings,
        TermItem,
        ThreadRecord,
    )

# 記録・設定・移し替えの手順の JSON Schema のフォルダ
SCHEMA_DIR = PLUGIN_ROOT / "schemas"

# Registry に登録し、各種類のスキーマが `$ref` で指す共通のスキーマの名前
COMMON_SCHEMA = "common.schema.json"

# 点検と同じ決まりを表す部分スキーマに付ける `$comment`。その中の違反は、点検が理由つきの問題にするため重ねない
CHECK_RULE_COMMENT = "check_rule"

# `config.yaml` を検証するスキーマ
SETTINGS_SCHEMA = "settings.schema.json"

# 置き換える前に書き込む一時ファイルの拡張子（置き換えるファイルと同じフォルダに作る）
TEMP_SUFFIX = ".tmp"

# 置き換え先が無いときの一時ファイルの権限（umask で削る前の値）
_DEFAULT_FILE_MODE = 0o666

# 一番上など、キーのパスが空のときの表記
WHOLE_PATH = "(全体)"

# 前のバージョンの形式でスキーマに合わないときに、エラーの最後に続ける 1 行
LEGACY_HINT = "ヒント: 前の版の形式の記録は、起動スクリプトでワークスペースを開き直すと今の形式に移せます"

# 記録のフォルダが無く直下に前のバージョンの設定ファイルがあるフォルダの WorkspaceNotFoundError・WorkspaceExistsError に続ける 1 行（`{root}` はフォルダの絶対パス）
UPGRADE_HINT = (
    "ヒント: 前の版の形の記録があります。起動スクリプトで {root} を開き直すと今の版へ移し替えます"
)

# 前のバージョンの設定だけが持つキー（`field`・タグの語彙と、v0.14.0 で削除したキー）
_LEGACY_SETTING_KEYS = ("field", "tags", "goal", "phases", "playbooks", "targets", "target_label", "categories")

# ワークスペースを最後に整えたときのプラグインのバージョンを持つファイルの名前（`records_root` の下。v0.6.0 より前は直下）
VERSION_FILE = "mindstella-version.ini"

# プロセスをまたいだ書き換えの排他に使用する空のファイルの名前（`records_root` の下）
LOCK_FILE = ".mindstella.lock"

# 書き換えのまとまりを持つファイルの名前（`records_root` の下）
CHANGES_FILE = "changes.yaml"

# スレッドを持つファイルの名前（`records_root` の下。無ければスレッド 0 件）
THREADS_FILE = "threads.yaml"

# 保存待ちの編集を持つファイルの名前（`records_root` の下。無ければ 0 件）
EDITS_FILE = "edits.yaml"

# project-index の配信元の設定のファイルの名前（`records_root` の下）
SOURCE_CONFIG_FILE = "project-index.yaml"

# 配信の設定が指すスキーマの複製のフォルダの名前（`records_root` の下）
SOURCE_SCHEMA_DIR = "schemas"

# 配信の設定の `paths_base`（設定のファイルのフォルダからワークスペースの直下を指し、直下の本文を配信元の基準に入れる）
SOURCE_PATHS_BASE = ".."

# `related[].type` に使用できる種類
RELATED_TYPES = ("depends_on", "parent", "for", "see_also")

# YAML の読み込みに使用するローダー（libyaml の C 実装があればそれ、無ければ Python の実装）
YAML_LOADER = cast("type[yaml.SafeLoader]", getattr(yaml, "CSafeLoader", yaml.SafeLoader))

# YAML の書き出しに使用するダンパー（libyaml の C 実装があればそれ、無ければ Python の実装）
YAML_DUMPER = cast("type[yaml.SafeDumper]", getattr(yaml, "CSafeDumper", yaml.SafeDumper))

# 無い種類のファイルの要約（中身は常に `{"items": []}` なので、要約を 1 つに決める）
MISSING_DIGEST = "(無い)"

# (ワークスペースのフォルダ, ファイル名) → (バイト列の要約, そのファイルの問題)。常駐サーバーのプロセスの間だけ持つ
_VALIDATION_CACHE: dict[tuple[str, str], tuple[str, tuple[Problem, ...]]] = {}

# 読み込んだ YAML の保持（配信しているワークスペースの記録のフォルダのみを対象にする）
_YAML_CACHE = YamlCache()

# 案（`options`）を持たなくてよい検討事項の状態
OPTIONS_OPTIONAL_STATUSES = statuses_with("decisions", "options_optional")

# 同じ名前のタグの重なりの問題の理由
_DUPLICATE_TAG_DETAIL = "同じタグが既にある"

# 同じ外部の文書を指す資料の問題の理由（後ろに先の資料の ID を添える）
_DUPLICATE_EXTERNAL_DETAIL = "同じ外部の文書を指す資料が既にある"

# 項目のタグの要素を指すキーのパス
_TAG_KEY_PATTERN = re.compile(r"items\[(\d+)\]\.tags\[(\d+)\]")

# 今の日時（UTC のタイムゾーン付き ISO 8601）を返却する関数。テストで決めた日時を注入する
type NowFn = Callable[[], str]

# 常駐サーバーが記録へ書き込んだ後に呼ぶ（ワークスペースと、書き込んだファイルの名前 → 中身。削除したファイルは None）
type OnWritten = Callable[[Path, dict[str, str | None]], None]

# 常駐サーバーが記録へ書き込む前に呼ぶ（まだ記録していない先の書き込みを記録し、比べた時点の本文を加えたワークスペースを返却する）
type RecordPrior = Callable[[Workspace], Workspace]


@dataclass(frozen=True, slots=True, kw_only=True)
class Problem:
    """スキーマ違反・参照切れなど 1 件の問題。"""

    kind: Literal[
        "schema",
        "duplicate_id",
        "broken_ref",
        "missing_body",
        "orphan_body",
        "stale_history",
        "decision_state",
        "glossary_table",
        "missing_external",
        "missing_file",
    ]
    # ワークスペースからの相対パス
    file: str
    # 問題のある項目の ID
    id: str | None
    # `items[0].status` の形式のキーのパス
    key: str | None
    # 中身（参照先の ID・スキーマの理由など）
    detail: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Workspace:
    """読み込んだ設定・種類ごとの項目・読み込めなかったファイル。"""

    # ワークスペースのフォルダ（絶対パス）
    root: Path
    # ファイル名 → 読み込んだ値そのまま。YAML として読み込めないファイルは含めない
    raw: dict[str, object]
    # `config.yaml` の値。辞書でない・読み込めないときは空
    settings: Settings
    # 種類ごとの `items`（ファイルの並びのまま）。構造が合わないときは空
    items: dict[Kind, list[Item]]
    # YAML として読み込めなかったファイル
    load_problems: list[Problem]
    # ファイル名 → 読み込んだバイト列の要約。読み込んで raw に入れたファイルだけを持つ
    digests: dict[str, str] = field(default_factory=dict)
    # 直下からのパス（`docs/{ファイル名}`）→ 先の書き込みを記録した時点の本文。記録していなければ None（置き換える直前に比べない）
    bodies: Mapping[str, str] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ItemRef:
    """ID で引いた項目と、その種類・並びの位置。"""

    kind: Kind
    # `items` の中の位置
    index: int
    item: Item


@dataclass(frozen=True, slots=True, kw_only=True)
class BodyWrite:
    """直下の `docs/` に書き込む 1 つの本文。"""

    # 項目の `body` の値（記録のフォルダからのパス。`../docs/{ID}.mark.md`、資料の HTML の本文は `../docs/{ID}.html`）
    name: str
    # 本文（Markdown か HTML）
    text: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Change:
    """1 つの種類の項目の並びを丸ごと置き換える変更と、一緒に書き込む本文。"""

    kind: Kind
    # 書き換えた後の `items` の並び全体
    items: list[Item]
    body: BodyWrite | None = None
    # 一緒に書き込む `history.yaml` の `items`（項目の ID → 行）。変えないときは None
    history: Mapping[str, object] | None = None
    # 一緒に書き込む `changes.yaml` の新規の中身。変えないときは None
    changes: dict[str, object] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class TextWrite:
    """記録のフォルダの外部にあるファイルに書き込む本文。"""

    # 書き込むファイルの絶対パス（リンクを全て解決した値）
    path: Path
    # 書き込む本文（改行を変換しない）
    text: str


@dataclass(frozen=True, slots=True, kw_only=True)
class BatchChange:
    """複数の種類の項目の並びと複数の本文とまとまりを、一緒に書き込む変更。"""

    # 書き換える種類 → 書き換えた後の `items` の並び全体（書き換えない種類は持たない）
    items: dict[Kind, list[Item]]
    # 一緒に書き込む本文（同じ名前は 1 つだけ。後のものを残す）
    bodies: list[BodyWrite] = field(default_factory=list)
    # 一緒に書き込む `history.yaml` の `items`（項目の ID → 行）。変えないときは None
    history: Mapping[str, object] | None = None
    # 一緒に書き込む `changes.yaml` の新規の中身。変えないときは None
    changes: dict[str, object] | None = None
    # 書き換えた後に削除する本文のパス（`body` の値）
    removed_bodies: list[str] = field(default_factory=list)
    # 一緒に書き込む `config.yaml` の新規の中身。変えないときは None（まとめて保存が使用する）
    settings: Settings | None = None
    # 一緒に書き込む `threads.yaml` の `items`。変えないときは None（タグを付け替えたとき）
    threads: list[ThreadRecord] | None = None
    # 最後に書き込む `edits.yaml` の新規の中身。変えないときは None（まとめて保存が編集を空にする）
    edits: EditsFileRecord | None = None
    # 一緒に書き込む CLAUDE.md の実体のパスと本文（まとめて保存が CLAUDE.md の編集を適用する）。同じパスは持たない
    claude_md: list[TextWrite] = field(default_factory=list)


def load_workspace(root: Path) -> Workspace:
    """設定と 7 種類の YAML を読み込む。読み込めないファイルは問題に記録して空として扱う。"""
    root = root.resolve()
    # .mindstella/config.yaml が無いフォルダはワークスペースではない
    require_workspace(root)

    records = records_root(root)
    raw: dict[str, object] = {}
    digests: dict[str, str] = {}
    load_problems: list[Problem] = []
    for file_name in [SETTINGS_FILE, *(spec.file for spec in KINDS.values())]:
        path = records / file_name
        # 種類のファイルが無い: 項目が 0 件のものとして扱う
        if not path.is_file():
            raw[file_name] = {"items": []}
            digests[file_name] = MISSING_DIGEST
            continue
        try:
            raw[file_name], digests[file_name] = _read_yaml(path)
        except yaml.YAMLError as error:
            # YAML として読み込めない: 問題に記録し、raw には入れない
            load_problems.append(
                Problem(
                    kind="schema",
                    file=file_name,
                    id=None,
                    key=WHOLE_PATH,
                    detail=f"YAML として読めません: {' '.join(str(error).split())}",
                )
            )

    settings = raw.get(SETTINGS_FILE)
    return Workspace(
        root=root,
        raw=raw,
        settings=as_settings(settings),
        items={kind: _extract_items(raw.get(spec.file)) for kind, spec in KINDS.items()},
        load_problems=load_problems,
        digests=digests,
    )


def require_workspace(root: Path) -> None:
    """`.mindstella/config.yaml` があるかを確認し、無ければ例外を送出する。直下に前のバージョンの設定ファイルだけがあれば移し替えを案内する。"""
    # .mindstella/config.yaml がある: ワークスペース
    if (records_root(root) / SETTINGS_FILE).is_file():
        return
    # 直下に前のバージョンの設定ファイルだけがある: 移し替えの案内を添える
    if (root / SETTINGS_FILE).is_file() or (root / LEGACY_SETTINGS_FILE).is_file():
        msg = f"ワークスペースがありません: {root}"
        raise WorkspaceNotFoundError(
            msg,
            [UPGRADE_HINT.replace("{root}", str(root))],
        )
    # どれも無い
    msg = f"ワークスペースがありません: {root}"
    raise WorkspaceNotFoundError(msg)


def check_settings(root: Path) -> tuple[Settings, list[Problem]]:
    """`config.yaml` だけを読み込んで設定のスキーマと突き合わせ、読み込んだ設定と問題を返却する。"""
    root = root.resolve()
    require_workspace(root)
    try:
        value, _ = _read_yaml(records_root(root) / SETTINGS_FILE)
    except yaml.YAMLError as error:
        # YAML として読み込めない: 空の設定と、全体の問題 1 件を返却する
        problem = Problem(
            kind="schema",
            file=SETTINGS_FILE,
            id=None,
            key=WHOLE_PATH,
            detail=f"YAML として読めません: {' '.join(str(error).split())}",
        )
        return {}, [problem]
    # スキーマと突き合わせ、キーのパスの順に問題を並べる
    validator = load_validators()[SETTINGS_SCHEMA]
    found = sorted(
        schema_errors(validator, value), key=lambda error: _path_order(list(error.absolute_path))
    )
    problems = [
        Problem(
            kind="schema",
            file=SETTINGS_FILE,
            id=None,
            key=_format_path(list(error.absolute_path)),
            detail=error.message,
        )
        for error in found
    ]
    return as_settings(value), problems


def _open_lock_file(lock_dir: Path) -> IO[str]:
    """ロックのファイルを追記で開く。開けなければ書き込めなかったエラーにする。"""
    lock_path = lock_dir / LOCK_FILE
    try:
        return lock_path.open("a")
    except OSError as error:
        raise write_failed(lock_path, error) from error


@contextlib.contextmanager
def workspace_lock(
    root: Path,
    process_lock: threading.Lock,
    *,
    create: bool = False,
    require: Callable[[Path], None] = require_workspace,
) -> Generator[None]:
    """プロセスの中の鍵とワークスペースの排他ロックをこの順に取り、抜けるときに放す。"""
    records = records_root(root)
    with process_lock:
        root_created = records_created = False
        if create:
            # まだ無いフォルダへ書き込む `init` のために、記録のフォルダごと作る
            root_created = not root.exists()
            records_created = not records.exists()
            records.mkdir(parents=True, exist_ok=True)
        else:
            # ワークスペースでないフォルダには何も作らず止める
            require(root)
        # 記録のフォルダが無い（移す前の構造）ときだけ、直下にロックのファイルを配置する
        lock_dir = records if records.is_dir() else root
        try:
            with _open_lock_file(lock_dir) as stream:
                # 別のプロセスが持っている間は、取れるまで待つ
                fcntl.flock(stream, fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(stream, fcntl.LOCK_UN)
        except BaseException:
            # この鍵で作った記録のフォルダに、ロックのファイルしか無いまま失敗したときは、何も作らなかった状態に戻す
            if records_created and [path.name for path in records.iterdir()] == [LOCK_FILE]:
                (records / LOCK_FILE).unlink()
                records.rmdir()
                # 無かった root も、空になったら削除する
                if root_created and not any(root.iterdir()):
                    root.rmdir()
            raise


def validate_workspace(workspace: Workspace, *, unchanged: Collection[str] = ()) -> list[Problem]:
    """設定と 7 種類をスキーマと突き合わせ、合わない箇所を問題の並びにする。

    `unchanged` のファイルは、読み込んだ中身の要約が同じ前回の検証の結果を使用する。
    """
    # ファイル名の順に並べるための、ファイル名 → そのファイルの問題（キーのパスの順）
    by_file: dict[str, list[Problem]] = {}
    for problem in workspace.load_problems:
        by_file.setdefault(problem.file, []).append(problem)
    for file_name in [SETTINGS_FILE, *(spec.file for spec in KINDS.values())]:
        # 読み込めなかったファイルは load_problems が持っているので突き合わせない
        if file_name not in workspace.raw:
            continue
        by_file.setdefault(file_name, []).extend(
            _cached_file_problems(workspace, file_name, reuse=file_name in unchanged)
        )
    return [problem for file_name in sorted(by_file) for problem in by_file[file_name]]


def _cached_file_problems(workspace: Workspace, file_name: str, *, reuse: bool) -> list[Problem]:
    """1 つのファイルの問題を、使用できるなら前回の結果から、使用できなければ検証して返却し、結果を記録する。"""
    key = (str(workspace.root), file_name)
    digest = workspace.digests.get(file_name)
    cached = _VALIDATION_CACHE.get(key)
    # 差し替えていないファイルで、前回と同じ中身: 前回の結果を使用する
    if reuse and digest is not None and cached is not None and cached[0] == digest:
        return list(cached[1])
    problems = _file_problems(file_name, workspace.raw[file_name])
    # 差し替えていないファイルだけ記録する（差し替えたファイルの要約は差し替える前の中身のもの）
    if reuse and digest is not None:
        _VALIDATION_CACHE[key] = (digest, tuple(problems))
    return problems


def _file_problems(file_name: str, value: object) -> list[Problem]:
    """1 つのファイルの値を、スキーマと、タグの重なりと、検討事項の案と状態の決まりと突き合わせる。"""
    schema_by_file = {SETTINGS_FILE: SETTINGS_SCHEMA}
    schema_by_file.update({spec.file: spec.schema for spec in KINDS.values()})
    # キーのパスの順に並べるための (パスの順, 問題)
    entries: list[tuple[tuple[tuple[int, object], ...], Problem]] = []
    validator = load_validators()[schema_by_file[file_name]]
    check_rule_nodes = _check_rule_node_ids(validator.schema)
    for error in schema_errors(validator, value):
        # 点検と同じ決まりの違反: 検討事項の案と状態・関連の点検が理由つきの問題にする
        if id(error.schema) in check_rule_nodes:
            continue
        path = list(error.absolute_path)
        problem = Problem(
            kind="schema",
            file=file_name,
            id=_item_id_at(value, path),
            key=_format_path(path),
            detail=error.message,
        )
        entries.append((_path_order(path), problem))
    # 同じ名前のタグの重なりは、スキーマでは見られないのでここで追加する（種類の YAML だけ）
    if file_name != SETTINGS_FILE:
        for index, item in enumerate(_raw_items(value)):
            tags = item.get("tags")
            if not is_list(tags):
                continue
            for tag_index in duplicate_tag_indexes(tags):
                tag_path: list[str | int] = ["items", index, "tags", tag_index]
                raw_id = item.get("id")
                problem = Problem(
                    kind="schema",
                    file=file_name,
                    id=raw_id if isinstance(raw_id, str) else None,
                    key=_format_path(tag_path),
                    detail=_DUPLICATE_TAG_DETAIL,
                )
                entries.append((_path_order(tag_path), problem))
    # 同じ外部の文書を指す資料の重なりは、スキーマでは見られないのでここで追加する
    if file_name == KINDS["docs"].file:
        for index, problem in _duplicate_external_hits(value):
            entries.append((_path_order(["items", index, "external"]), problem))
    # 検討事項の案と状態の決まりは、スキーマでは見られないのでここで追加する
    if file_name == KINDS["decisions"].file:
        for index, name, problem in _decision_rule_hits(value):
            entries.append((_path_order(["items", index, name]), problem))
    entries.sort(key=lambda entry: entry[0])
    return [problem for _, problem in entries]


def _check_rule_node_ids(schema: object, *, inside: bool = False) -> set[int]:
    """スキーマのうち、`$comment` が `CHECK_RULE_COMMENT` の部分スキーマとその中の部分スキーマの `id` を集める。

    jsonschema のエラーのスキーマのパスは `$ref` をたどった区切りを持たないため、違反した部分スキーマ（`error.schema`）の同一性で判定する。
    """
    found: set[int] = set()
    if is_dict(schema):
        inside = inside or schema.get("$comment") == CHECK_RULE_COMMENT
        if inside:
            found.add(id(schema))
        for child in schema.values():
            found |= _check_rule_node_ids(child, inside=inside)
    elif is_list(schema):
        for child in schema:
            found |= _check_rule_node_ids(child, inside=inside)
    return found


def _duplicate_external_hits(value: object) -> list[tuple[int, Problem]]:
    """`external` の配信元・ブランチ・パスの組が前の資料と同じ 2 件目以降の、位置と問題を返却する。"""
    first: dict[tuple[object, object, object], str] = {}
    hits: list[tuple[int, Problem]] = []
    for index, item in enumerate(_raw_items(value)):
        external = item.get("external")
        if not is_dict(external):
            continue
        key = (external.get("source"), external.get("ref"), external.get("path"))
        raw_id = item.get("id")
        item_id = raw_id if isinstance(raw_id, str) else None
        # 前の資料と同じ外部の文書: 2 件目以降を問題にする
        if key in first:
            hits.append(
                (
                    index,
                    Problem(
                        kind="schema",
                        file=KINDS["docs"].file,
                        id=item_id,
                        key=_format_path(["items", index, "external"]),
                        detail=f"{_DUPLICATE_EXTERNAL_DETAIL}（{first[key]}）",
                    ),
                )
            )
        else:
            first[key] = item_id or ""
    return hits


def check_decision_rules(decisions: object) -> list[Problem]:
    """検討事項の並びを案と状態の決まりと突き合わせ、合わない決まりごとに問題にする。"""
    return [problem for _, _, problem in _decision_rule_hits(decisions)]


def _decision_rule_hits(decisions: object) -> list[tuple[int, str, Problem]]:
    """案と状態の決まりに合わない問題を、項目の位置・問題のキー（`options` か `status`）つきで返却する。"""
    # 一番上が辞書で `items` が配列のときだけ確認する（構造の誤りはスキーマの検証が検出する）
    items = decisions.get("items") if is_dict(decisions) else None
    if not is_list(items):
        return []
    problems: list[tuple[int, str, Problem]] = []
    for index, item in enumerate(items):
        # 辞書でない要素と、状態・案の型がスキーマに合わない要素は、スキーマの検証が検出する
        if not is_dict(item):
            continue
        status = item.get("status")
        options = item.get("options", [])
        if not isinstance(status, str) or not is_list(options):
            continue
        raw_id = item.get("id")
        item_id = raw_id if isinstance(raw_id, str) else None
        label = item_id or f"items[{index}]"
        adopted = [
            option
            for option in options
            if is_dict(option) and option.get("adopted") is True
        ]
        # 案を持たなくてよい状態以外は、案を 1 つ以上持つ
        if status not in OPTIONS_OPTIONAL_STATUSES and not options:
            problems.append(
                (
                    index,
                    "options",
                    _decision_problem(
                        item_id,
                        f"items[{index}].options",
                        f"{label} は状態 {status} のため案を 1 つ以上持つ（options に案を書く）",
                    ),
                )
            )
        # 決定済みは、採用した案を持つ
        if status == status_with("decisions", "adopted") and not adopted:
            problems.append(
                (
                    index,
                    "options",
                    _decision_problem(
                        item_id,
                        f"items[{index}].options",
                        f"{label} は決定済みなのに採用した案を持たない（adopt で案を採用する）",
                    ),
                )
            )
        # 採用した案を持つ検討事項は、未決定にしない
        if status == status_with("decisions", "undecided") and adopted:
            problems.append(
                (
                    index,
                    "status",
                    _decision_problem(
                        item_id,
                        f"items[{index}].status",
                        f"{label} は採用した案 {adopted[0].get('key')} を持つのに未決定"
                        "（adopt で決定済みにするか、採用を外す）",
                    ),
                )
            )
        problems.extend(
            (index, "user_choice", problem)
            for problem in _user_choice_problems(item, index, label, item_id, status, options)
        )
    return problems


def _user_choice_problems(
    item: dict[str, object],
    index: int,
    label: str,
    item_id: str | None,
    status: str,
    options: list[object],
) -> list[Problem]:
    """利用者の選択が案と状態の決まりに合わない問題を返却する（持たなければ空）。"""
    user_choice = item.get("user_choice")
    # 利用者の選択を持たないか、構造がスキーマに合わない（スキーマの検証が検出する）
    if not is_dict(user_choice) or not isinstance(user_choice.get("key"), str):
        return []
    where = f"items[{index}].user_choice"
    problems: list[Problem] = []
    keys = {option.get("key") for option in options if is_dict(option)}
    # 選んだ案の記号が案に無い
    if user_choice["key"] not in keys:
        problems.append(
            _decision_problem(
                item_id,
                where,
                f"{label} の利用者の選択 {user_choice['key']} は案に無い（案を戻すか、user_choice を削除する）",
            )
        )
    # 決定済みは利用者の選択を持たない
    if status == status_with("decisions", "adopted"):
        problems.append(
            _decision_problem(
                item_id, where, f"{label} は決定済みなのに利用者の選択を持つ（adopt で採用して片付ける）"
            )
        )
    return problems


def _decision_problem(item_id: str | None, key: str, detail: str) -> Problem:
    """案と状態の決まりに合わない問題 1 件を作る。"""
    return Problem(
        kind="decision_state", file=KINDS["decisions"].file, id=item_id, key=key, detail=detail
    )


def _load_registry() -> SchemaRegistry:
    """共通のスキーマを登録した Registry を返却する（各種類のスキーマが `common.schema.json#/$defs/...` で指せるように）。"""
    common = cast("Schema", json.loads((SCHEMA_DIR / COMMON_SCHEMA).read_text(encoding="utf-8")))
    registry: SchemaRegistry = Registry()
    return registry.with_resources([(COMMON_SCHEMA, DRAFT202012.create_resource(common))])


def load_display_validator() -> Draft202012Validator:
    """設定のスキーマの `display` の部分だけを検証する検証器を作る（選べる見た目と種類の名前はスキーマだけが持つ）。"""
    schema = as_dict(cast("object", json.loads((SCHEMA_DIR / SETTINGS_SCHEMA).read_text(encoding="utf-8"))))
    return Draft202012Validator(as_dict(as_dict(schema["properties"])["display"]), registry=_load_registry())


def load_key_validator(kind: Kind, key: str) -> Draft202012Validator | None:
    """その種類の項目のキー 1 つの値を検証する検証器を作る（そのキーを持たない種類なら None）。"""
    schema = as_dict(cast("object", json.loads((SCHEMA_DIR / KINDS[kind].schema).read_text(encoding="utf-8"))))
    item_schema = as_dict(as_dict(schema["$defs"])["item"])
    key_schema = as_dict(item_schema["properties"]).get(key)
    if key_schema is None:
        return None
    return Draft202012Validator(as_dict(key_schema), registry=_load_registry())


def kind_required_keys(kind: Kind) -> frozenset[str]:
    """その種類の項目が必ず持つキー（削除できないキー）を返却する。"""
    schema = as_dict(cast("object", json.loads((SCHEMA_DIR / KINDS[kind].schema).read_text(encoding="utf-8"))))
    return frozenset(as_str(key) for key in as_list(as_dict(as_dict(schema["$defs"])["item"])["required"]))


def load_validators() -> dict[str, Draft202012Validator]:
    """共通のスキーマを Registry に登録し、設定と 7 種類の検証器を作る。"""
    registry = _load_registry()
    schema_names = [SETTINGS_SCHEMA, *(spec.schema for spec in KINDS.values())]
    validators: dict[str, Draft202012Validator] = {}
    for schema_name in schema_names:
        schema = as_dict(cast("object", json.loads((SCHEMA_DIR / schema_name).read_text(encoding="utf-8"))))
        validators[schema_name] = Draft202012Validator(schema, registry=registry)
    return validators


def find_item(workspace: Workspace, item_id: str) -> ItemRef:
    """ID で項目を引く。"""
    kind = kind_of_id(item_id)
    # 構造が合わないか、頭の文字がどの種類にも該当しない
    if kind is None:
        msg = f"項目がありません: {item_id}"
        raise ItemNotFoundError(msg)
    for index, item in enumerate(workspace.items[kind]):
        if item.get("id") == item_id:
            return ItemRef(kind=kind, index=index, item=item)
    # その種類に ID の項目が無い
    msg = f"項目がありません: {item_id}"
    raise ItemNotFoundError(msg)


def next_id(workspace: Workspace, kind: Kind, *, taken: Iterable[str] = ()) -> str:
    """その種類の連番の最大 + 1 の ID を返却する（`taken` の ID も最大に数え、削除した ID を振り直さない）。"""
    # 読み込んだ項目の ID は検証の前の値なので、文字列でないものを数えない
    ids: list[object] = [item.get("id") for item in workspace.items[kind]]
    numbers = [
        int(item_id.split("-", 1)[1])
        for item_id in (*ids, *taken)
        if isinstance(item_id, str) and kind_of_id(item_id) == kind
    ]
    return f"{KINDS[kind].prefix}-{max(numbers, default=0) + 1}"


def now_utc() -> str:
    """今の日時を UTC のタイムゾーン付き ISO 8601（秒まで）で返却する。"""
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def build_mismatch_error(
    problems: list[Problem],
    workspace: Workspace | None = None,
    *,
    written_ids: frozenset[str] = frozenset(),
) -> SchemaMismatchError:
    """問題ごとの `{ファイル名}: {キーのパス}: {理由}` の行を持つ例外を作る。workspace を引き渡すと前のバージョンの形式の問題かも決める。"""
    lines = [
        f"{problem.file}: {problem.key or WHOLE_PATH}: {problem.detail}" for problem in problems
    ]
    legacy = workspace is not None and any(
        is_legacy_problem(p, workspace, written_ids=written_ids) for p in problems
    )
    return SchemaMismatchError(lines, legacy=legacy)


def is_legacy_problem(
    problem: Problem, workspace: Workspace, *, written_ids: frozenset[str] = frozenset()
) -> bool:
    """問題が、前のバージョンの形式（資料の `done`・題名の無い設定・`field` を持つ設定・`tags` を持つ設定・書き込む項目以外の案と状態の合わない検討事項・書き込む項目以外の文字列のタグ）から来ているかを返却する。"""
    # 案と状態の合わない検討事項は、書き込む項目のものでなければ前のバージョンの形式から来ている
    if problem.kind == "decision_state":
        return problem.id not in written_ids
    # スキーマ違反以外（参照切れなど）は前のバージョンの形式のせいではない
    if problem.kind != "schema":
        return False
    # 設定: 題名（summary）が無いか、field・タグの語彙（tags）・削除したキーを持つ
    if problem.file == SETTINGS_FILE:
        raw_settings = workspace.raw.get(SETTINGS_FILE)
        return isinstance(raw_settings, dict) and (
            "summary" not in raw_settings
            or any(key in raw_settings for key in _LEGACY_SETTING_KEYS)
        )
    # 項目のタグ: 書き込む項目以外の文字列のタグ
    tag_match = _TAG_KEY_PATTERN.fullmatch(problem.key or "")
    if tag_match is not None and problem.id not in written_ids:
        items = _extract_items(workspace.raw.get(problem.file))
        item_index, tag_index = int(tag_match.group(1)), int(tag_match.group(2))
        if item_index < len(items):
            tags = items[item_index].get("tags")
            if isinstance(tags, list) and tag_index < len(tags):
                return isinstance(tags[tag_index], str)
        return False
    # v0.13.0 より前の構造の項目（履歴のキー・参照のキー・文字列の関連・docs/ の無い本文）を持つ
    if problem.id is not None and problem.id not in written_ids:
        items = _extract_items(workspace.raw.get(problem.file))
        if any(item.get("id") == problem.id and _has_legacy_item_form(item) for item in items):
            return True
    # 資料: done を持ち、status を持たない
    if problem.file == KINDS["docs"].file and problem.id is not None:
        docs = _extract_items(workspace.raw.get(problem.file))
        return any(
            item.get("id") == problem.id and "done" in item and "status" not in item
            for item in docs
        )
    return False


# v0.13.0 より前のバージョンで項目が持っていたキー（履歴のキーと参照のキー）
_LEGACY_ITEM_KEYS = frozenset(
    {
        "created",
        "updated",
        "updated_by",
        "seq",
        "added_seq",
        "history",
        "history_dropped_seq",
        "depends_on",
        "parent",
        "for",
    }
)


def _has_legacy_item_form(item: Mapping[str, object]) -> bool:
    """項目が v0.13.0 より前の構造（履歴のキー・参照のキー・文字列の関連・docs/ の無い本文）を持つか。"""
    related = item.get("related")
    body = item.get("body")
    return (
        any(key in item for key in _LEGACY_ITEM_KEYS)
        or (is_list(related) and any(isinstance(entry, str) for entry in related))
        or (isinstance(body, str) and "/" not in body)
    )


def save_change(workspace: Workspace, change: Change) -> dict[str, str | None]:
    """1 種類の項目の並びと本文とまとまりを、検証してから全て書き換えるか、どれも書き換えない。

    書き込んだ種類の YAML と本文（記録のフォルダからのパス）→ 書き込んだ中身を返却する（変更の検知に引き渡す）。
    """
    spec = KINDS[change.kind]
    # 書き戻すと中身を失う構造のファイルには書き込まない（変更を適用する前の、そのファイルの問題を返却する）
    if _loses_content_on_rewrite(workspace, change.kind):
        current = [p for p in validate_workspace(workspace) if p.file == spec.file]
        raise build_mismatch_error(current, workspace)
    # 変更を適用した後のワークスペース全体を検証する
    changed_raw = {**workspace.raw, spec.file: {"items": change.items}}
    changed = replace(workspace, raw=changed_raw)
    problems = validate_workspace(changed, unchanged=[f for f in workspace.raw if f != spec.file])
    if problems:
        written_ids = _written_ids(workspace.items[change.kind], change.items)
        raise build_mismatch_error(problems, changed, written_ids=written_ids)

    records = records_root(workspace.root)
    yaml_path = records / spec.file
    history_path = records / HISTORY_FILE
    changes_path = records / CHANGES_FILE
    body_path = _body_path_of(records, change.body.name) if change.body else None
    # 置き換える前の中身を記録する（無ければ None）
    previous_body = body_path.read_bytes() if body_path and body_path.is_file() else None
    previous_yaml = yaml_path.read_bytes() if yaml_path.is_file() else None

    # 一時ファイルを先に全て書き込む
    temps: list[Path] = []
    body_temp: Path | None = None
    history_temp: Path | None = None
    changes_temp: Path | None = None
    previous_history = history_path.read_bytes() if history_path.is_file() else None
    yaml_text = dump_yaml({"items": change.items})
    try:
        yaml_temp = write_temp(yaml_path, yaml_text)
        temps.append(yaml_temp)
        if change.body and body_path:
            body_path.parent.mkdir(exist_ok=True)
            body_temp = write_temp(body_path, change.body.text)
            temps.append(body_temp)
        if change.history is not None:
            history_temp = write_temp(history_path, dump_yaml({"items": change.history}))
            temps.append(history_temp)
        if change.changes is not None:
            changes_temp = write_temp(changes_path, dump_yaml(change.changes))
            temps.append(changes_temp)
    except OSError as error:
        _remove_files(temps)
        raise write_failed(yaml_path, error) from error
    # 読み込んだ後にほかが種類の YAML を書き込んでいれば、何も置き換えない
    try:
        _require_unchanged(workspace, [spec.file])
    except ConcurrentWriteError:
        _remove_files(temps)
        raise

    # 本文 → YAML → 履歴 → まとまりの順に置き換える
    try:
        if body_temp and body_path:
            os.replace(body_temp, body_path)
    except OSError as error:
        _remove_files(temps)
        raise write_failed(body_path or yaml_path, error) from error
    try:
        os.replace(yaml_temp, yaml_path)
    except OSError as error:
        # YAML を置き換えられなかった: 置き換えた本文を元に戻す
        if body_path and body_temp:
            _restore_body(body_path, previous_body)
        _remove_files(temps)
        raise write_failed(yaml_path, error) from error
    try:
        if history_temp:
            os.replace(history_temp, history_path)
    except OSError as error:
        # 履歴を置き換えられなかった: 置き換えた YAML と本文を元に戻す
        _restore_file(yaml_path, previous_yaml)
        if body_path and body_temp:
            _restore_body(body_path, previous_body)
        _remove_files(temps)
        raise write_failed(history_path, error) from error
    try:
        if changes_temp:
            os.replace(changes_temp, changes_path)
    except OSError as error:
        # まとまりを置き換えられなかった: 置き換えた履歴・YAML・本文を元に戻す
        if history_temp:
            _restore_file(history_path, previous_history)
        _restore_file(yaml_path, previous_yaml)
        if body_path and body_temp:
            _restore_body(body_path, previous_body)
        _remove_files(temps)
        raise write_failed(changes_path, error) from error
    # 書き込んだ中身は検証を済ませたので、次の読み込みで再検証しないよう記録する
    _remember_valid(workspace.root, [(yaml_path, yaml_text)])
    written: dict[str, str | None] = {spec.file: yaml_text}
    if change.body is not None:
        # 本文は変更の検知の前回の中身と同じく、直下からのパス（`docs/{ファイル名}`）で返却する
        written[workspace_path(change.body.name)] = change.body.text
    return written


def save_batch(workspace: Workspace, change: BatchChange) -> dict[str, str | None]:
    """複数の種類の項目の並びと本文とまとまりを、検証してから全て書き換えるか、どれも書き換えない。

    書き込んだ種類の YAML と本文（記録のフォルダからのパス）→ 書き込んだ中身（削除した本文は None）を返却する（変更の検知に引き渡す）。
    """
    kinds: list[Kind] = [kind for kind in KINDS if kind in change.items]
    # 書き戻すと中身を失う構造のファイルには書き込まない（変更を適用する前の、そのファイルの問題を返却する）
    for kind in kinds:
        if _loses_content_on_rewrite(workspace, kind):
            file_name = KINDS[kind].file
            current = [p for p in validate_workspace(workspace) if p.file == file_name]
            raise build_mismatch_error(current, workspace)
    # 変更を適用した後のワークスペース全体を検証する
    changed_raw = {
        **workspace.raw,
        **{KINDS[kind].file: {"items": change.items[kind]} for kind in kinds},
    }
    # 設定も一緒に書き込むときは、新規の設定で検証する
    if change.settings is not None:
        changed_raw[SETTINGS_FILE] = change.settings
    changed = replace(workspace, raw=changed_raw)
    replaced_files = {KINDS[kind].file for kind in kinds}
    if change.settings is not None:
        replaced_files.add(SETTINGS_FILE)
    problems = validate_workspace(
        changed, unchanged=[f for f in workspace.raw if f not in replaced_files]
    )
    if problems:
        written_ids = frozenset[str]().union(
            *(_written_ids(workspace.items[kind], change.items[kind]) for kind in kinds)
        )
        raise build_mismatch_error(problems, changed, written_ids=written_ids)

    # 置き換える順（本文 → 種類の YAML → まとまり）に、書き込む先と中身を並べる
    records = records_root(workspace.root)
    bodies = {body.name: body for body in change.bodies}
    targets: list[tuple[Path, str]] = [
        (_body_path_of(records, body.name), body.text) for body in bodies.values()
    ]
    body_paths = {path for path, _ in targets}
    targets.extend(
        (records / KINDS[kind].file, dump_yaml({"items": change.items[kind]})) for kind in kinds
    )
    # 設定 → CLAUDE.md → スレッド → まとまり → 保存待ちの編集の順に、引き渡したものだけを置き換える
    if change.settings is not None:
        targets.append((records / SETTINGS_FILE, dump_yaml(change.settings)))
    targets.extend((file.path, file.text) for file in change.claude_md)
    if change.threads is not None:
        targets.append((records / THREADS_FILE, dump_yaml({"items": change.threads})))
    if change.history is not None:
        targets.append((records / HISTORY_FILE, dump_yaml({"items": change.history})))
    if change.changes is not None:
        targets.append((records / CHANGES_FILE, dump_yaml(change.changes)))
    if change.edits is not None:
        targets.append((records / EDITS_FILE, dump_yaml(change.edits)))
    # 置き換える前の中身を記録する（無ければ None）
    previous = {path: path.read_bytes() if path.is_file() else None for path, _ in targets}
    # 削除する本文の中身も記録する（無ければ削除せずに飛ばす）
    removed_paths = [_body_path_of(records, name) for name in change.removed_bodies]
    removed_previous = {path: path.read_bytes() for path in removed_paths if path.is_file()}

    # 一時ファイルを先に全て書き込む
    temps: list[Path] = []
    for path, text in targets:
        try:
            if path in body_paths:
                path.parent.mkdir(exist_ok=True)
            temps.append(write_temp(path, text))
        except OSError as error:
            _remove_files(temps)
            raise write_failed(path, error) from error
    # 読み込んだ後にほかが種類の YAML を書き込んでいれば、何も置き換えない
    try:
        _require_unchanged(workspace, [KINDS[kind].file for kind in kinds])
    except ConcurrentWriteError:
        _remove_files(temps)
        raise

    # 順に置き換え、失敗したら置き換えたファイルを元の内容に戻す（前に無ければ削除する）
    replaced: list[Path] = []
    for (path, _), temp in zip(targets, temps, strict=True):
        try:
            os.replace(temp, path)
        except OSError as error:
            for done in reversed(replaced):
                _restore_file(done, previous[done])
            _remove_files(temps)
            raise write_failed(path, error) from error
        replaced.append(path)

    # 最後に削除する本文を削除する: 失敗したら、置き換えたファイルと削除した本文を元の内容に戻す
    removed_done: list[Path] = []
    for path in removed_paths:
        # 削除する本文が無い: 飛ばす
        if path not in removed_previous:
            continue
        try:
            path.unlink()
        except OSError as error:
            for done in reversed(replaced):
                _restore_file(done, previous[done])
            for done in removed_done:
                done.write_bytes(removed_previous[done])
            raise write_failed(path, error) from error
        removed_done.append(path)
    # 書き込んだ種類の YAML と設定は検証を済ませたので、次の読み込みで再検証しないよう記録する
    _remember_valid(
        workspace.root, [(path, text) for path, text in targets if path in {records / name for name in replaced_files}]
    )
    # CLAUDE.md は、変更の検知が比べないため返却しない
    returned = {*body_paths, *(records / KINDS[kind].file for kind in kinds)}
    written: dict[str, str | None] = {
        _written_name(records, path): text
        for path, text in targets
        if path in returned
    }
    for path in removed_done:
        written[_written_name(records, path)] = None
    return written


def _written_name(records: Path, path: Path) -> str:
    """書き込んだファイルを、変更の検知の前回の中身のキー（種類の YAML は記録のフォルダから、本文は直下から）にする。"""
    # 本文のフォルダのファイルか
    if path.parent.name == BODY_DIR:
        # 本文: 直下からのパス
        return f"{BODY_DIR}/{path.name}"
    # 種類の YAML: 記録のフォルダからのパス
    return path.relative_to(records).as_posix()


def _body_path_of(records: Path, name: str) -> Path:
    """記録のフォルダと本文のパス（`body` の値）を結んだパスを返却する。"""
    return records / name


def _require_unchanged(workspace: Workspace, file_names: list[str]) -> None:
    """種類の YAML の今の中身が読み込んだときと同じかを確認し、違えば ConcurrentWriteError を送出する。"""
    records = records_root(workspace.root)
    for file_name in file_names:
        expected = workspace.digests.get(file_name)
        # 読み込んだときの要約を持たない（ワークスペースを読み込まずに組み立てた）: 比べない
        if expected is None:
            continue
        path = records / file_name
        current = _digest(path.read_bytes()) if path.is_file() else MISSING_DIGEST
        if current != expected:
            raise ConcurrentWriteError(file_name)


def _require_same_bodies(workspace: Workspace, names: Collection[str]) -> None:
    """本文（直下からのパス）の今の中身が、先の書き込みを記録した時点と同じかを確認し、違えば ConcurrentWriteError を送出する。"""
    raise NotImplementedError


def build_source_config(workspace_id: str, summary: str) -> dict[str, object]:
    """ワークスペースの ID と題名から、記録の配信の設定（`project-index.yaml`）の中身を組み立てる。"""
    documents: list[dict[str, object]] = []
    for kind, spec in KINDS.items():
        metadata: dict[str, str] = {"id": "id", "name": "title"}
        # 問いを持つ種類: 説明に問いを出す
        if spec.has_lead:
            metadata["description"] = "lead"
        metadata.update(
            {"tags": "tags[].name", "main_tags": "tags[main].name", "related": "related"}
        )
        # 状態を持つ種類: 状態を出す
        if spec.statuses:
            metadata["status"] = "status"
        documents.append(
            {
                "id": kind,
                "title": spec.label,
                "paths": [f"{RECORD_DIR}/{spec.file}"],
                "schema": f"{SOURCE_SCHEMA_DIR}/{spec.schema}",
                "records": "items",
                "body_file": "body",
                # 日時は history.yaml が持つので、project-index に created・updated を付けさせない
                "write_dates": False,
                "metadata": metadata,
            }
        )
    return {
        "version": "3",
        "name": workspace_id,
        "description": summary,
        "related": {"types": list(RELATED_TYPES)},
        "paths_base": SOURCE_PATHS_BASE,
        "documents": documents,
    }


def source_schema_files() -> list[str]:
    """配信の設定が指すスキーマの複製にコピーする、プラグインのスキーマのファイル名を返却する。"""
    return [COMMON_SCHEMA, *(spec.schema for spec in KINDS.values())]


def sync_source_schemas(root: Path) -> list[str]:
    """配信の設定が指すスキーマの複製を、プラグインのスキーマと比べて無いか違うファイルだけ書き直す。"""
    records = records_root(root)
    copies = records / SOURCE_SCHEMA_DIR
    written: list[str] = []
    try:
        copies.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        msg = f"スキーマの複製を書けません: {copies}: {error.strerror or error}"
        raise WriteFailedError(msg) from error
    for name in source_schema_files():
        target = copies / name
        content = (SCHEMA_DIR / name).read_bytes()
        # 中身が同じ複製: 書き込まない
        if target.is_file() and target.read_bytes() == content:
            continue
        # 無いか違う複製: 一時ファイルに書き込んでから置き換える
        temp: Path | None = None
        try:
            temp = _write_temp(target, content.decode("utf-8"))
            os.replace(temp, target)
        except OSError as error:
            # 置き換えられなかった一時ファイルは残さない
            if temp is not None:
                _remove_files([temp])
            msg = f"スキーマの複製を書けません: {target}: {error.strerror or error}"
            raise WriteFailedError(msg) from error
        written.append(f"{records.name}/{SOURCE_SCHEMA_DIR}/{name}")
    # 複製の側にだけあるファイルは、配信の設定が指さないので削除しない
    return written


def add_write_dates(root: Path) -> list[str]:
    """配信の設定の種類の行のうち write_dates を持たない行に `write_dates: false` を追加する。"""
    records = records_root(root)
    path = records / SOURCE_CONFIG_FILE
    # 設定が無い: 書き込まない
    if not path.is_file():
        return []
    try:
        config = cast("object", yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        # 読み込めない設定: 利用者が書き換えたものに手を加えず、project-index の検証に任せる
        return []
    rows = config.get("documents") if is_dict(config) else None
    # documents が並びでない: 書き込まない
    if not is_list(rows):
        return []
    kind_ids = set(KINDS)
    changed = False
    for row in rows:
        # 種類の行で write_dates を持たない: false を追加する（持つ行は利用者の値として残す）
        if is_dict(row) and row.get("id") in kind_ids and "write_dates" not in row:
            row["write_dates"] = False
            changed = True
    # 追加する行が無い: 書き込まない
    if not changed:
        return []
    temp: Path | None = None
    try:
        temp = _write_temp(path, dump_yaml(config))
        os.replace(temp, path)
    except OSError as error:
        # 置き換えられなかった一時ファイルは残さない
        if temp is not None:
            _remove_files([temp])
        msg = f"配信の設定を書けません: {path}: {error.strerror or error}"
        raise WriteFailedError(msg) from error
    return [f"{records.name}/{SOURCE_CONFIG_FILE}"]


def _remember_valid(root: Path, written: list[tuple[Path, str]]) -> None:
    """検証を済ませて書き込んだファイルを、中身の要約と問題 0 件で記録する。"""
    for path, text in written:
        _VALIDATION_CACHE[(str(root), path.name)] = (_digest(text.encode("utf-8")), ())


def create_workspace(
    root: Path, settings: Settings, *, version: str, applied: int
) -> list[str]:
    """設定を検証してから、`.mindstella/` に設定・空の 7 種類の YAML・バージョンのファイルを作り、直下に `docs/` を作って README を書き込む。"""
    root = root.resolve()
    records = records_root(root)
    if (records / SETTINGS_FILE).exists():
        msg = f"既にワークスペースがあります: {root}"
        raise WorkspaceExistsError(msg)
    # 直下に前のバージョンの設定ファイルがあるフォルダも、記録を残したまま空の記録を作らない（移し替えを案内する）
    if (root / SETTINGS_FILE).exists() or (root / LEGACY_SETTINGS_FILE).exists():
        msg = f"既にワークスペースがあります: {root}"
        raise WorkspaceExistsError(
            msg,
            [UPGRADE_HINT.replace("{root}", str(root))],
        )
    # 直下に本文か埋め込むファイルのフォルダと同じ名前のフォルダがあれば、利用者のファイルと混ぜずに止める
    for folder_name in (BODY_DIR, FILES_DIR):
        if (root / folder_name).exists():
            msg = f"直下に {folder_name}/ が既にあります: {root}（本文・埋め込むファイルのフォルダと同じ名前のため、改名してから作り直してください）"
            raise RootFolderExistsError(msg)

    # 設定と空の 7 種類で検証する（問題があればフォルダも作らない）
    raw: dict[str, object] = {SETTINGS_FILE: settings}
    raw.update({spec.file: {"items": []} for spec in KINDS.values()})
    candidate = Workspace(
        root=root,
        raw=raw,
        settings=settings,
        items={kind: [] for kind in KINDS},
        load_problems=[],
    )
    problems = validate_workspace(candidate)
    if problems:
        raise build_mismatch_error(problems)

    # この関数が作ったファイルとフォルダ（途中で失敗したときに削除する）
    created: list[Path] = []
    files: list[str] = []
    try:
        top_missing = _first_missing_ancestor(records)
        records.mkdir(parents=True, exist_ok=True)
        if top_missing is not None:
            created.append(top_missing)
        _make_dir(body_root(root), created)
        files.append(f"{BODY_DIR}/")
        for spec in KINDS.values():
            (records / spec.file).write_text(dump_yaml({"items": []}), encoding="utf-8")
            created.append(records / spec.file)
            files.append(f"{RECORD_DIR}/{spec.file}")
        (records / VERSION_FILE).write_text(f"{version}\n{applied}\n", encoding="utf-8")
        created.append(records / VERSION_FILE)
        files.append(f"{RECORD_DIR}/{VERSION_FILE}")
        # 記録を project-index で配信する設定と、設定が指すスキーマの複製
        source_config = build_source_config(_workspace_id(root, settings), str(settings.get("summary")))
        (records / SOURCE_CONFIG_FILE).write_text(dump_yaml(source_config), encoding="utf-8")
        created.append(records / SOURCE_CONFIG_FILE)
        files.append(f"{RECORD_DIR}/{SOURCE_CONFIG_FILE}")
        _make_dir(records / SOURCE_SCHEMA_DIR, created)
        for schema_name in source_schema_files():
            shutil.copyfile(SCHEMA_DIR / schema_name, records / SOURCE_SCHEMA_DIR / schema_name)
        files.append(f"{RECORD_DIR}/{SOURCE_SCHEMA_DIR}/")
        # 直下の README は、前からあったものを失敗のときに削除しないよう、無かったときだけ作ったものに数える
        readme_existed = (root / README_FILE).exists()
        readme_written = write_readme(root)
        if readme_written and not readme_existed:
            created.append(root / README_FILE)
        # config.yaml は最後に書き込む（途中で止まってもワークスペースとして扱われない）
        (records / SETTINGS_FILE).write_text(dump_yaml(settings), encoding="utf-8")
        files.append(f"{RECORD_DIR}/{SETTINGS_FILE}")
    except WriteFailedError:
        # README を書き込めなかった: 作ったものを削除してそのまま例外を送出する
        _remove_created(created)
        raise
    except OSError as error:
        _remove_created(created)
        raise write_failed(root, error) from error
    # README は、この呼び出しで書き込んだときだけ末尾に記載する（利用者が書き込んだものは記載しない）
    if readme_written:
        files.append(README_FILE)
    return files


def _workspace_id(root: Path, settings: Settings) -> str:
    """設定の `id` を返却する。無ければフォルダから振る。"""
    value = settings.get("id")
    return str(value) if value else workspace_id_for(root)


_RELEASE_SUFFIXES = (".md", ".html")


def read_body(workspace: Workspace, name: str) -> str | None:
    """項目の `body` が指す本文を読み込む。ファイルが無いか、パスが直下の `docs/` の外を指すときは None を返却する。"""
    return body_reader(workspace)(name)


def body_reader(workspace: Workspace) -> Callable[[str], str | None]:
    """`docs/` の実体のパスを 1 回のみ解決し、項目の `body` の値から本文を読み込む関数を返却する。"""
    records = records_root(workspace.root).resolve()
    body_dir = body_root(workspace.root).resolve()

    def _read(name: str) -> str | None:
        """本文を読み込む。ファイルが無いか、直下の `docs/` の外を指す場合は None を返却する。"""
        path = Path(os.path.normpath(_body_path_of(records, name)))
        # 直下のファイルそのもの: パスを解決しなくても docs/ の中にあると分かる。それ以外は、解決した先が docs/ の中かを確認する
        if path.parent != body_dir or path.is_symlink():
            path = _body_path_of(records, name).resolve()
            if not path.is_relative_to(body_dir):
                return None
        if not path.is_file():
            return None
        return path.read_text(encoding="utf-8")

    return _read


def hold_workspace(root: Path) -> None:
    """ワークスペースの記録のフォルダを、読み込んだ YAML の保持の対象にする（配信を始める際に呼ぶ）。"""
    _YAML_CACHE.hold(records_root(root))


def release_workspace(root: Path) -> None:
    """ワークスペースの、読み込んだ YAML と検証の結果を破棄する（配信を終える際に呼ぶ）。"""
    _YAML_CACHE.release(records_root(root))
    # ほかのスレッドが行を追加するため、辞書を走査せずにキーを指定して削除する
    for file_name in [SETTINGS_FILE, *(spec.file for spec in KINDS.values())]:
        _VALIDATION_CACHE.pop((str(root), file_name), None)


def body_format(name: str | None) -> Literal["markdown", "html"] | None:
    """本文のファイル名の拡張子から形式を返却する（`body` を持たないか、知らない拡張子なら None）。"""
    # 文字列でない: 本文を持たない
    if not isinstance(name, str):
        return None
    if name.endswith(".html"):
        return "html"
    if name.endswith(".md"):
        return "markdown"
    return None


def as_ids(value: object) -> list[str]:
    """参照のキーの値（`parent` は文字列、ほかは配列）を ID の並びにする。"""
    if isinstance(value, str):
        return [value]
    if is_list(value):
        return [element for element in value if isinstance(element, str)]
    return []


def related_ids(item: Mapping[str, object], related_type: str) -> list[str]:
    """項目の `related` のうち、種類が同じ要素の `to` を並べて返却する（`related` が無ければ空）。"""
    related = item.get("related")
    if not is_list(related):
        return []
    targets = [entry.get("to") for entry in related if is_dict(entry) and entry.get("type") == related_type]
    return [target for target in targets if isinstance(target, str)]


@overload
def as_item(value: object) -> Item: ...
@overload
def as_item(value: object, kind: Literal["decisions"]) -> DecisionItem: ...
@overload
def as_item(value: object, kind: Literal["docs"]) -> DocItem: ...
@overload
def as_item(value: object, kind: Literal["terms"]) -> TermItem: ...
def as_item(value: object, kind: Kind | None = None) -> Item:
    """読み込んだ記録・入力を当てはめた辞書を項目（`kind` を指定すればその種類の項目）にする。種類は呼び出し元が ID か読み込んだファイルで確認し、キーと値は書き込む前のスキーマの検証が確認する。"""
    if not isinstance(value, dict):
        msg = f"項目が辞書ではありません（種類: {kind}）: {type(value).__name__}"
        raise TypeError(msg)
    return cast("Item", value)


def as_option(value: object) -> DecisionOption:
    """入力を当てはめた辞書を検討事項の案にする。キーと値は書き込む前のスキーマの検証が確認する。"""
    if not isinstance(value, dict):
        msg = f"案が辞書ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return cast("DecisionOption", value)


def as_settings(value: object) -> Settings:
    """読み込んだ config.yaml・入力を当てはめた辞書を設定にする（辞書でなければ空の設定）。キーと値は設定のスキーマの検証が確認する。"""
    if not isinstance(value, dict):
        return {}
    return cast("Settings", value)


def unchecked_items(items: Sequence[Mapping[str, object]]) -> list[Mapping[str, object]]:
    """項目の並びを、キーと値を確認する前の値として参照する（読み込んだ記録の崩れを点検するときに使用する）。"""
    return list(items)


def is_dict(value: object) -> TypeGuard[dict[str, object]]:
    """値がキーを全て文字列で持つ辞書か。読み込んだ値の値を検証の前の `object` のまま絞り込む。"""
    return _is_object_dict(value) and all(isinstance(key, str) for key in value)


def _is_object_dict(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。キーと値を検証の前の `object` のまま絞り込む。"""
    return isinstance(value, dict)


def is_list(value: object) -> TypeGuard[list[object]]:
    """値が配列か。読み込んだ値の要素を検証の前の `object` のまま絞り込む。"""
    return isinstance(value, list)


def as_dict(value: object) -> dict[str, object]:
    """検証を通った値を、キーを文字列で持つ辞書として参照する。辞書でなければ TypeError を送出する。"""
    if not is_dict(value):
        msg = f"辞書ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return value


def as_list(value: object) -> list[object]:
    """検証を通った値を配列として参照する。配列でなければ TypeError を送出する。"""
    if not is_list(value):
        msg = f"配列ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return value


def as_dicts(value: object) -> list[dict[str, object]]:
    """検証を通った値を、辞書の配列として参照する。配列でないか辞書でない要素があれば TypeError を送出する。"""
    return [as_dict(element) for element in as_list(value)]


def as_str(value: object) -> str:
    """検証を通った値を文字列として参照する。文字列でなければ TypeError を送出する。"""
    if not isinstance(value, str):
        msg = f"文字列ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return value


def as_str_or_none(value: object) -> str | None:
    """検証を通った値を、文字列か None として参照する。どちらでもなければ TypeError を送出する。"""
    return None if value is None else as_str(value)


def as_int(value: object) -> int:
    """検証を通った値を整数として参照する。整数でなければ（真偽値も）TypeError を送出する。"""
    if not isinstance(value, int) or isinstance(value, bool):
        msg = f"整数ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return value


def schema_errors(validator: Draft202012Validator, value: object) -> Iterator[ValidationError]:
    """検証の前の値をスキーマと突き合わせ、違反を返却する。"""
    # iter_errors は JSON の値の型を受ける。型スタブの 2 つ目の多重定義が instance の型を持たないため、1 つ目の構造に合わせる
    iter_errors = cast("Callable[[object], Iterator[ValidationError]]", validator.iter_errors)
    return iter_errors(value)


def dump_yaml(data: object) -> str:
    """日本語をそのままにし、キーの並びを保って YAML の文字列にする。"""
    return yaml.dump(data, Dumper=YAML_DUMPER, allow_unicode=True, sort_keys=False)


def load_yaml_text(text: str, *, path: Path | None = None) -> object:
    """ワークスペースの YAML の文字列を読み込む（空の文字列は None）。同じ中身の値を保持していれば読み込まずに返却し、`path` が配信しているワークスペースの記録なら保持する。"""
    return _YAML_CACHE.load(text, _parse_yaml, path=path)


def _parse_yaml(text: str) -> object:
    """YAML の文字列を `YAML_LOADER` で読み込む。"""
    # YAML_LOADER は CSafeLoader か SafeLoader（コードを動かすタグを読み込まない）
    return cast("object", yaml.load(text, Loader=YAML_LOADER))  # noqa: S506


def read_kind_items(root: Path, kind: Kind) -> list[Item]:
    """1 種類の YAML だけを読み込み、`items` を返却する（無いか読み込めなければ空）。"""
    path = records_root(root) / KINDS[kind].file
    # ファイルが無い: 項目 0 件
    if not path.is_file():
        return []
    try:
        value, _ = _read_yaml(path)
    except yaml.YAMLError:
        # YAML として読み込めない: 項目 0 件として扱う（問題は点検が検出する）
        return []
    return _extract_items(value)


def _digest(data: bytes) -> str:
    """ファイルの中身が同じかを比べる要約を作る。"""
    return hashlib.blake2b(data, digest_size=16).hexdigest()


def _read_yaml(path: Path) -> tuple[object, str]:
    """1 ファイルを読み込み、値（空のファイルは None）とバイト列の要約を返却する。"""
    data = path.read_bytes()
    return load_yaml_text(data.decode("utf-8"), path=path), _digest(data)


def _extract_items(value: object) -> list[Item]:
    """一番上が辞書で `items` が配列のときだけ、その要素のうち辞書のものを取り出して項目にする。"""
    return [as_item(item) for item in _raw_items(value)]


def _raw_items(value: object) -> list[dict[str, object]]:
    """一番上が辞書で `items` が配列のときだけ、その要素のうち辞書のものを検証の前の値のまま取り出す。"""
    if not is_dict(value):
        return []
    items = value.get("items")
    if not is_list(items):
        return []
    return [item for item in items if is_dict(item)]


def _written_ids(before: list[Item], after: list[Item]) -> frozenset[str]:
    """読み込んだ時点の並びと変更後の並びを比べ、追加した項目と中身が違う項目の ID を返却する。"""
    before_by_id = {item.get("id"): item for item in before}
    # 変更後の項目は検証で問題が見つかった値なので、文字列でない ID を数えない
    after_ids: list[object] = [item.get("id") for item in after]
    return frozenset(
        item_id
        for item_id, item in zip(after_ids, after, strict=True)
        if isinstance(item_id, str)
        and (item_id not in before_by_id or before_by_id[item_id] != item)
    )


def _item_id_at(value: object, path: list[str | int]) -> str | None:
    """キーのパスが `items[n]` の下を指すとき、その項目の ID を返却する。"""
    if len(path) <= 1 or path[0] != "items" or not isinstance(path[1], int):
        return None
    items = value.get("items") if is_dict(value) else None
    if not is_list(items) or path[1] >= len(items):
        return None
    item = items[path[1]]
    item_id = item.get("id") if is_dict(item) else None
    return item_id if isinstance(item_id, str) else None


def _path_order(path: list[str | int]) -> tuple[tuple[int, object], ...]:
    """キーのパスを、添字は数の順・キーは名前の順で比べられる構造にする。"""
    return tuple((0, part) if isinstance(part, int) else (1, part) for part in path)


def _format_path(path: Iterable[str | int]) -> str:
    """`absolute_path` を `items[0].status` の形式の文字列にする。"""
    text = ""
    for part in path:
        # 添字は直前に `[n]` をつなぐ
        if isinstance(part, int):
            text += f"[{part}]"
        # キーは `.` でつなぐ（先頭は付けない）
        else:
            text += f".{part}" if text else part
    return text or WHOLE_PATH


def format_path(path: Iterable[str | int]) -> str:
    """`absolute_path` を `items[0].status` の形式の文字列にする。"""
    return _format_path(path)


def remove_files(paths: list[Path]) -> None:
    """後始末として一時ファイルを削除する（元の失敗を優先するので削除できなくても続ける）。"""
    _remove_files(paths)


def write_temp(target: Path, text: str) -> Path:
    """置き換え先と同じフォルダに一時ファイルを書き込み、そのパスを返却する（置き換えは呼ぶ側が行う）。"""
    return _write_temp(target, text)


def _write_temp(target: Path, text: str) -> Path:
    """置き換え先と同じフォルダに一時ファイルを書き込み、置き換え先の権限に合わせてそのパスを返却する。"""
    fd, name = tempfile.mkstemp(dir=target.parent, suffix=TEMP_SUFFIX)
    temp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        # mkstemp は 0600 で作るので、置き換えた後に権限が変わらないよう合わせる
        if target.exists():
            # 置き換え先がある: その権限をコピーする
            shutil.copymode(target, temp)
        else:
            # 置き換え先が無い: 通常のファイルと同じ権限（0o666 から umask を引いたもの）にする
            temp.chmod(_DEFAULT_FILE_MODE & ~_current_umask())
    except OSError:
        # 書き込めなかった一時ファイルは残さない
        _remove_files([temp])
        raise
    return temp


def _loses_content_on_rewrite(workspace: Workspace, kind: Kind) -> bool:
    """その種類のファイルが、項目の並びで書き戻すと中身を失う構造か。

    読み込めない・一番上が辞書でない・`items` の横にキーがある・辞書でない要素がある、など
    `items` に取り出せない中身があるときに真になる。項目の中の値だけが合わない構造は、変更で修正できるので偽。
    """
    file_name = KINDS[kind].file
    # YAML として読み込めないファイル
    if any(problem.file == file_name for problem in workspace.load_problems):
        return True
    # 読み込んだ値が、取り出した項目の並びだけの構造と違う
    return workspace.raw.get(file_name) != {"items": workspace.items[kind]}


def _current_umask() -> int:
    """今の umask を返却する（読み込むには一度設定するしかないので、再設定して戻す）。"""
    mask = os.umask(0)
    os.umask(mask)
    return mask


def _remove_files(paths: list[Path]) -> None:
    """後始末として一時ファイルを削除する（元の失敗を優先するので削除できなくても続ける）。"""
    for path in paths:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)


def _restore_body(body_path: Path, previous_body: bytes | None) -> None:
    """置き換えた本文を、置き換える前の中身に戻す（前に本文が無ければ削除する）。"""
    _restore_file(body_path, previous_body)


def _restore_file(path: Path, previous: bytes | None) -> None:
    """置き換えたファイルを、置き換える前の中身に戻す（前に無ければ削除する）。"""
    # 前に無かった: 新規に書き込んだものを削除する
    if previous is None:
        path.unlink(missing_ok=True)
        return
    path.write_bytes(previous)


def write_failed(path: Path, error: OSError) -> WriteFailedError:
    """置き換え先のパスと OSError の理由を持つ例外を作る。"""
    return WriteFailedError(f"書き込めませんでした: {path}（{error.strerror or error}）")


def _first_missing_ancestor(path: Path) -> Path | None:
    """まだ無いパスのうち、一番上のものを返却する（全て在るときは None）。"""
    missing: Path | None = None
    current = path
    while not current.exists():
        missing = current
        current = current.parent
    return missing


def _make_dir(path: Path, created: list[Path]) -> None:
    """フォルダが無ければ作り、作ったものを記録する。"""
    if not path.exists():
        path.mkdir()
        created.append(path)


def _remove_created(created: list[Path]) -> None:
    """作ったファイルとフォルダを、作った順の逆に削除する（元の失敗を優先するので削除できなくても続ける）。"""
    for path in reversed(created):
        with contextlib.suppress(OSError):
            # フォルダは中身ごと、ファイルはそのものを削除する
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
