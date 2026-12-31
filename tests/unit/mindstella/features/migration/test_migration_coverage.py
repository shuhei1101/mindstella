"""開発側の点検：ワークスペースの構造（スキーマ）を変えた PR（任意のキーを追加するだけの変更を除く）が、バージョンを上げて移し替えの手順を追加しているか。

今のワークスペースがそのまま読み込める変更は、手順の代わりに `migrations/no-steps.yaml` に変えたスキーマの中身のハッシュを記載して通す。

最新のタグを読み込むため、タグを取っていない clone では先に `git fetch --tags` を実行する（タグが 1 つも無ければ skip する）。

既存の手順の書き換えの点検は、最新のタグと `origin/develop` との分岐点の `migrations/` を読み込む。
`origin/develop` を取っていない clone では先に `git fetch origin develop` を実行する（無い時点は飛ばす）。
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_dicts, as_list, as_str, is_dict, is_list
from migration_helpers import init_git_repo, run_git
from mindstella.features.migration import migrator
from mindstella.shared import versions

if TYPE_CHECKING:
    from mindstella.shared.versions import Version

# このファイルを基準にしたリポジトリの直下（tests/unit/mindstella/features/migration の 5 つ上）
REPO_ROOT_PARENT_DEPTH = 5
REPO_ROOT = Path(__file__).resolve().parents[REPO_ROOT_PARENT_DEPTH]

# リリースのバージョンを持つファイル（リポジトリの直下の version.ini）
RELEASE_VERSION_FILE = REPO_ROOT / "version.ini"

# プラグインのフォルダと、フォルダ構成を変える前にスキーマと手順を配置していたフォルダ（リポジトリの直下からの相対パス）
PLUGIN_RELATIVE_DIR = "plugins/mindstella"
PREVIOUS_RELATIVE_DIR = "plugins/mindstella/skills/mindmap"

# スキーマの配置先（リポジトリの直下からの相対パス）
SCHEMA_RELATIVE_DIR = f"{PLUGIN_RELATIVE_DIR}/schemas"

# 移し替えの手順の構造のスキーマ。ワークスペースの構造ではないので、比べない
STEPS_SCHEMA_NAME = "migration-steps.schema.json"

# 手順の要らない変更の一覧（変えたスキーマのファイル名・変えた後の中身の SHA-256・理由）
NO_STEPS_FILE = REPO_ROOT / "plugins/mindstella/migrations/no-steps.yaml"

# 移し替えの手順の配置先（リポジトリの直下からの相対パス）
MIGRATIONS_RELATIVE_DIR = f"{PLUGIN_RELATIVE_DIR}/migrations"

# 分岐点を求める base ブランチ
BASE_BRANCH_REF = "origin/develop"


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    """リポジトリの直下で git を呼び、終了コードが 0 以外でも例外にせず返却する。"""
    return subprocess.run(
        ["git", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _relative_dir_at(ref: str, name: str) -> str:
    """その時点の `schemas`・`migrations` のフォルダを、今の配置先・前の配置先の順に探して返却する。

    どちらも無い時点は、比べずに通さないよう例外にする。
    """
    for parent in (PLUGIN_RELATIVE_DIR, PREVIOUS_RELATIVE_DIR):
        if _git("ls-tree", "--name-only", f"{ref}:{parent}/{name}").stdout.split():
            return f"{parent}/{name}"
    msg = f"{ref} の {name} のフォルダを参照できません"
    raise FileNotFoundError(msg)


def _latest_tag() -> Version | None:
    """`v{メジャー}.{マイナー}.{パッチ}` のタグのうち、バージョンが最も新しいものを返却する。タグが無ければ None。"""
    tags: list[Version] = []
    for name in _git("tag", "--list", "v*").stdout.split():
        # バージョンの形式でないタグは、バージョンの順に並べないので飛ばす
        try:
            tags.append(versions.parse_release_version(name))
        except ValueError:
            continue
    return max(tags) if tags else None


def _schema_names_at(tag: Version) -> set[str]:
    """タグの時点のスキーマのファイル名を返却する（手順の構造のスキーマを除く）。"""
    listed = _git("ls-tree", "--name-only", f"{tag}:{_relative_dir_at(str(tag), 'schemas')}").stdout.split()
    return {name for name in listed if name != STEPS_SCHEMA_NAME}


def _without_added_optional_keys(*, tagged: object, current: object) -> object:
    """今のスキーマから、タグの時点に無かった任意のキー（`properties` に増えて `required` に入っていないもの）を除いて返却する。"""
    # 入れ子のオブジェクト: キーごとに、タグの時点の同じ場所と比べる
    if is_dict(tagged) and is_dict(current):
        required = set(as_list(current.get("required", [])))
        result: dict[str, object] = {}
        for key, value in current.items():
            tagged_properties = tagged.get("properties")
            if key == "properties" and is_dict(value) and is_dict(tagged_properties):
                # 増えたキーのうち、任意のものは除く（必須のものは残し、差として見える）
                result[key] = {
                    name: _without_added_optional_keys(tagged=tagged_properties.get(name), current=sub)
                    for name, sub in value.items()
                    if name in tagged_properties or name in required
                }
            else:
                result[key] = _without_added_optional_keys(tagged=tagged.get(key), current=value)
        return result
    # 同じ長さの配列: 要素ごとに比べる
    if is_list(tagged) and is_list(current) and len(tagged) == len(current):
        return [
            _without_added_optional_keys(tagged=before, current=after)
            for before, after in zip(tagged, current, strict=True)
        ]
    return current


def _schema_change_needs_migration(*, tagged: dict[str, object], current: dict[str, object]) -> bool:
    """タグの時点のスキーマから今のスキーマへの違いが、任意のキーを追加しただけに限られなければ真を返却する。"""
    return _without_added_optional_keys(tagged=tagged, current=current) != tagged


def _schema_hash(text: str) -> str:
    """スキーマの中身（UTF-8 の文字列）の SHA-256 を 16 進で返却する。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _changed_schemas_since(tag: Version) -> tuple[list[str], list[str]]:
    """タグの時点にあったスキーマのうち、消えたものと、任意のキーを追加しただけでない違いがあるものの名前を返却する（追加したファイルは比べない）。"""
    current_dir = REPO_ROOT / SCHEMA_RELATIVE_DIR
    tagged_dir = _relative_dir_at(str(tag), "schemas")
    removed: list[str] = []
    changed: list[str] = []
    for name in sorted(_schema_names_at(tag)):
        # タグの時点にあったファイルが消えた
        if not (current_dir / name).exists():
            removed.append(name)
            continue
        # タグの時点にあったファイルの中身の違い（任意のキーを追加しただけなら、既存のワークスペースがそのまま通るので変わりとしない）
        shown = _git("show", f"{tag}:{tagged_dir}/{name}")
        tagged_schema = as_dict(cast("object", json.loads(shown.stdout)))
        current_schema = as_dict(cast("object", json.loads((current_dir / name).read_text(encoding="utf-8"))))
        if _schema_change_needs_migration(tagged=tagged_schema, current=current_schema):
            changed.append(name)
    return removed, changed


def _no_steps_hashes() -> dict[str, str]:
    """手順の要らない変更の一覧から、スキーマのファイル名 → 載っている中身の SHA-256 を返却する。"""
    entries = as_dicts(cast("object", yaml.safe_load(NO_STEPS_FILE.read_text(encoding="utf-8"))))
    return {as_str(entry["schema"]): as_str(entry["sha256"]) for entry in entries}


def _unlisted_schemas(changed: list[str]) -> list[str]:
    """変えたスキーマのうち、一覧に今の中身のハッシュで載っていないものの名前を返却する。"""
    listed = _no_steps_hashes()
    current_dir = REPO_ROOT / SCHEMA_RELATIVE_DIR
    return [
        name
        for name in changed
        if listed.get(name) != _schema_hash((current_dir / name).read_text(encoding="utf-8"))
    ]


def test_schema_changes_have_migration() -> None:
    """最新のタグからスキーマが任意のキーの追加より大きく変わったら、手順の要らない変更の一覧に今の中身で載るか、タグより新しく、プラグインのバージョン以下の手順がある（正常系）。"""
    # 準備
    latest = _latest_tag()
    if latest is None:
        pytest.skip("版のタグが 1 つも無い clone では確かめない")
    removed, changed = _changed_schemas_since(latest)
    # 一覧に今の中身のハッシュで載っていない変えたスキーマ（消えたスキーマは一覧で通さない）
    unlisted = _unlisted_schemas(changed)
    plugin_version = versions.read_plugin_version()
    covering = [
        version for version in migrator.list_versions() if latest < version <= plugin_version
    ]
    # 検証
    assert covering != [] or (removed == [] and unlisted == []), (
        f"スキーマが {latest} から変わっている（消えた: {removed}、一覧に載っていない: {unlisted}）のに、"
        f"{latest} より新しく {plugin_version} 以下の版の手順が migrations/ にありません。"
        "今のワークスペースが読めない変更なら版を上げて手順を足し、読める変更なら no-steps.yaml に行を足してください"
    )


def test_plugin_version_not_behind_release_version() -> None:
    """プラグインのバージョンがリポジトリの直下の version.ini のバージョンより前でない（正常系）。"""
    # 準備
    release_lines = RELEASE_VERSION_FILE.read_text(encoding="utf-8").splitlines()
    release_version = versions.parse_release_version(release_lines[0])
    # 実行
    plugin_version = versions.read_plugin_version()
    # 検証
    assert plugin_version >= release_version


# 項目の構造のスキーマ（`items` の中に `properties` と `required` を持つ）
BASE_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id"],
                "properties": {"id": {"type": "string"}, "title": {"type": "string"}},
                "additionalProperties": False,
            },
        }
    },
}


def _with_item_schema(**changes: object) -> dict[str, object]:
    """BASE_SCHEMA の `items` の中の項目のスキーマに、引き渡した値を重ねたコピーを返却する。"""
    schema = as_dict(cast("object", json.loads(json.dumps(BASE_SCHEMA))))
    as_dict(as_dict(as_dict(schema["properties"])["items"])["items"]).update(changes)
    return schema


@pytest.mark.parametrize(
    ("current", "expected"),
    [
        pytest.param(BASE_SCHEMA, False, id="same"),
        pytest.param(
            _with_item_schema(
                properties={
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "aliases": {"type": "array", "items": {"type": "string", "minLength": 1}},
                }
            ),
            False,
            id="optional_key_added",
        ),
        pytest.param(
            _with_item_schema(
                required=["id", "kind"],
                properties={
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "kind": {"type": "string"},
                },
            ),
            True,
            id="required_key_added",
        ),
        pytest.param(
            _with_item_schema(properties={"id": {"type": "integer"}, "title": {"type": "string"}}),
            True,
            id="key_type_changed",
        ),
        pytest.param(
            _with_item_schema(properties={"id": {"type": "string"}}),
            True,
            id="key_removed",
        ),
        pytest.param(_with_item_schema(additionalProperties=True), True, id="additional_changed"),
        pytest.param(
            _with_item_schema(
                properties={
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "aliases": {"type": "array"},
                },
                additionalProperties=True,
            ),
            True,
            id="optional_key_added_with_other_change",
        ),
    ],
)
def test_schema_change_needs_migration(current: dict[str, object], *, expected: bool) -> None:
    """任意のキーを追加しただけの違いは手順を求めず、それ以外の違いは求める（正常系）。"""
    # 準備
    tagged = BASE_SCHEMA
    # 実行
    result = _schema_change_needs_migration(tagged=tagged, current=current)
    # 検証
    assert result is expected


def _fork_point() -> str | None:
    """base ブランチとの分岐点の commit を返却する。base ブランチを取っていなければ None。"""
    merged = _git("merge-base", "HEAD", BASE_BRANCH_REF)
    return merged.stdout.strip() or None


def _order_points() -> list[str]:
    """手順の並びを比べる時点（最新のタグと分岐点）の ref を返却する。取れない時点は含めない。"""
    latest = _latest_tag()
    return [ref for ref in (None if latest is None else str(latest), _fork_point()) if ref is not None]


def _versions_at(ref: str) -> list[str]:
    """その時点の `migrations/` にあるバージョンのフォルダの名前を返却する。"""
    listed = _git("ls-tree", "--name-only", f"{ref}:{_relative_dir_at(ref, 'migrations')}").stdout.split()
    return [name for name in listed if name.startswith("v")]


def _steps_at(ref: str, version: str) -> list[dict[str, object]]:
    """その時点のバージョンの `steps.yaml` の手順の並びを返却する。"""
    shown = _git("show", f"{ref}:{_relative_dir_at(ref, 'migrations')}/{version}/steps.yaml").stdout
    return as_dicts(as_dict(cast("object", yaml.safe_load(shown)))["steps"])


def _current_steps(version: str) -> list[dict[str, object]]:
    """作業ツリーのバージョンの `steps.yaml` の手順の並びを返却する（無ければ空）。"""
    path = REPO_ROOT / MIGRATIONS_RELATIVE_DIR / version / "steps.yaml"
    # フォルダごと消えた: 手順が無いものとして比べ、全ての手順の書き換えにする
    if not path.exists():
        return []
    return as_dicts(as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))["steps"])


def _rewritten_steps(ref: str) -> list[str]:
    """その時点の手順のうち、作業ツリーで書き換えた・削除した手順を、バージョンと手順の番号つきで返却する。"""
    rewritten: list[str] = []
    for version in _versions_at(ref):
        current = _current_steps(version)
        for index, step in enumerate(_steps_at(ref, version), start=1):
            # 同じ位置の手順の中身が変わった・手順が無くなった
            if index > len(current) or current[index - 1] != step:
                rewritten.append(f"{version} の手順 {index}: steps.yaml")
    return rewritten


def _script_changed(ref: str, version: str, script: str) -> bool:
    """手順が呼ぶスクリプトの中身が、その時点と作業ツリーで違えば真を返却する。"""
    name = f"{version}/scripts/{script}.py"
    shown = _git("show", f"{ref}:{_relative_dir_at(ref, 'migrations')}/{name}")
    current = REPO_ROOT / MIGRATIONS_RELATIVE_DIR / name
    # その時点に無いスクリプトは比べない
    if shown.returncode != 0:
        return False
    return not current.exists() or current.read_text(encoding="utf-8") != shown.stdout


def _rewritten_scripts(ref: str) -> list[str]:
    """その時点の手順が呼ぶスクリプトのうち、作業ツリーで中身が変わったものを、バージョンと手順の番号つきで返却する。"""
    rewritten: list[str] = []
    for version in _versions_at(ref):
        for index, step in enumerate(_steps_at(ref, version), start=1):
            script = step.get("script")
            # 手順が呼ぶスクリプトの中身が変わった
            if isinstance(script, str) and _script_changed(ref, version, script):
                rewritten.append(f"{version} の手順 {index}: scripts/{script}.py")
    return rewritten


def _rewritten_scripts_since_fork() -> list[str]:
    """分岐点の手順が呼ぶスクリプトのうち、作業ツリーで中身が変わったものを返却する。base ブランチが無ければ空。"""
    fork_point = _fork_point()
    # base ブランチを取っていない: 比べる時点が無い
    if fork_point is None:
        return []
    return _rewritten_scripts(fork_point)


def test_released_steps_unchanged() -> None:
    """リリース済みの手順は末尾への追加だけ（正常系）。"""
    # 準備
    order_points = _order_points()
    if not order_points:
        pytest.skip("版のタグも base ブランチも無い clone では確かめない")
    # 実行
    rewritten = {ref: _rewritten_steps(ref) for ref in order_points}
    rewritten_scripts = _rewritten_scripts_since_fork()
    # 検証
    assert rewritten == {ref: [] for ref in order_points}, (
        "ワークスペースへ適用されうる既存の移し替えの手順を書き換えています。"
        f"既存の手順は変えず、手順は末尾へ追加してください: {rewritten}"
    )
    assert rewritten_scripts == [], (
        "ワークスペースへ適用されうる既存の移し替えの手順のスクリプトを書き換えています。"
        f"既存のスクリプトは変えず、手順を末尾へ追加してください: {rewritten_scripts}"
    )


# 点検の見本のリポジトリに置く、手順とスクリプトの中身
SAMPLE_STEPS = "steps:\n  - op: call\n    script: convert\n"
SAMPLE_SCRIPT = "def migrate(root):\n    return []\n"


@pytest.fixture
def sample_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """前の配置先に手順を持つ commit の後に、今の配置先へ移動したリポジトリを作り、点検の対象にする。"""
    repo = tmp_path / "repo"
    init_git_repo(repo)
    version_dir = repo / PREVIOUS_RELATIVE_DIR / "migrations" / "v0.1.0"
    (version_dir / "scripts").mkdir(parents=True)
    (version_dir / "steps.yaml").write_text(SAMPLE_STEPS, encoding="utf-8")
    (version_dir / "scripts" / "convert.py").write_text(SAMPLE_SCRIPT, encoding="utf-8")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "before")
    (repo / PREVIOUS_RELATIVE_DIR / "migrations").rename(repo / MIGRATIONS_RELATIVE_DIR)
    monkeypatch.setitem(globals(), "REPO_ROOT", repo)
    return repo


def test_rewritten_steps_when_moved(sample_repo: Path) -> None:
    """配置先を移動しただけなら、書き換えとしない（正常系）。"""
    # 準備
    moved = sample_repo / MIGRATIONS_RELATIVE_DIR / "v0.1.0" / "steps.yaml"
    # 実行
    result = (_rewritten_steps("HEAD"), _rewritten_scripts("HEAD"))
    # 検証
    assert moved.exists()
    assert result == ([], [])


def test_rewritten_steps_when_rewritten(sample_repo: Path) -> None:
    """移動の後に手順とスクリプトを書き換えると、どちらも検出する（異常系）。"""
    # 準備
    version_dir = sample_repo / MIGRATIONS_RELATIVE_DIR / "v0.1.0"
    (version_dir / "steps.yaml").write_text(SAMPLE_STEPS.replace("convert", "other"), encoding="utf-8")
    (version_dir / "scripts" / "convert.py").write_text(SAMPLE_SCRIPT.replace("[]", "['a']"), encoding="utf-8")
    # 実行
    result = (_rewritten_steps("HEAD"), _rewritten_scripts("HEAD"))
    # 検証
    assert result == (["v0.1.0 の手順 1: steps.yaml"], ["v0.1.0 の手順 1: scripts/convert.py"])


def test_versions_at_when_dir_missing(sample_repo: Path) -> None:
    """過去の時点にどちらの配置先も無ければ、比べずに通さず例外を送出する（異常系）。"""
    # 準備
    run_git(sample_repo, "rm", "-r", "-q", "--cached", ".")
    run_git(sample_repo, "commit", "-q", "--allow-empty", "-m", "empty")
    # 実行・検証
    with pytest.raises(FileNotFoundError, match="migrations"):
        _versions_at("HEAD")
