"""開発側の点検：ワークスペースの構造（スキーマ）を変えた PR（任意のキーを追加するだけの変更を除く）が、バージョンを上げて移し替えの手順を追加しているか。

今のワークスペースがそのまま読み込める変更は、手順の代わりに `migrations/no-steps.yaml` に変えたスキーマの中身のハッシュを記載して通す。

最新のタグを読み込むため、タグを取っていない clone では先に `git fetch --tags` を実行する（タグが 1 つも無ければ skip する）。
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import migrator
import pytest
import versions
import yaml
from json_values import as_list, is_dict, is_list
from versions import Version

# このファイルから確認したリポジトリの直下（tests/unit/scripts の 3 つ上）
REPO_ROOT_PARENT_DEPTH = 3
REPO_ROOT = Path(__file__).resolve().parents[REPO_ROOT_PARENT_DEPTH]

# リリースのバージョンを持つファイル（リポジトリの直下の version.ini）
RELEASE_VERSION_FILE = REPO_ROOT / "version.ini"

# スキーマの配置先（リポジトリの直下からの相対パス）
SCHEMA_RELATIVE_DIR = "plugins/mindstella/skills/mindmap/schemas"

# 移し替えの手順の構造のスキーマ。ワークスペースの構造ではないので、比べない
STEPS_SCHEMA_NAME = "migration-steps.schema.json"

# 手順の要らない変更の一覧（変えたスキーマのファイル名・変えた後の中身の SHA-256・理由）
NO_STEPS_FILE = REPO_ROOT / "plugins/mindstella/skills/mindmap/migrations/no-steps.yaml"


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


def _latest_tag() -> Version | None:
    """`v{メジャー}.{マイナー}.{パッチ}` のタグのうち、バージョンが最も新規のものを返却する。タグが無ければ None。"""
    tags: list[Version] = []
    for name in _git("tag", "--list", "v*").stdout.split():
        # バージョンの構造でないタグは、バージョンの順に並べないので飛ばす
        try:
            tags.append(versions.parse_release_version(name))
        except ValueError:
            continue
    return max(tags) if tags else None


def _schema_names_at(tag: Version) -> set[str]:
    """タグの時点のスキーマのファイル名を返却する（手順の構造のスキーマを除く）。"""
    listed = _git("ls-tree", "--name-only", str(tag), f"{SCHEMA_RELATIVE_DIR}/").stdout.split()
    return {Path(name).name for name in listed if Path(name).name != STEPS_SCHEMA_NAME}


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
    removed: list[str] = []
    changed: list[str] = []
    for name in sorted(_schema_names_at(tag)):
        # タグの時点にあったファイルが消えた
        if not (current_dir / name).exists():
            removed.append(name)
            continue
        # タグの時点にあったファイルの中身の違い（任意のキーを追加しただけなら、既存のワークスペースがそのまま通るので変わりとしない）
        shown = _git("show", f"{tag}:{SCHEMA_RELATIVE_DIR}/{name}")
        tagged_schema = json.loads(shown.stdout)
        current_schema = json.loads((current_dir / name).read_text(encoding="utf-8"))
        if _schema_change_needs_migration(tagged=tagged_schema, current=current_schema):
            changed.append(name)
    return removed, changed


def _no_steps_hashes() -> dict[str, str]:
    """手順の要らない変更の一覧から、スキーマのファイル名 → 載っている中身の SHA-256 を返却する。"""
    entries = yaml.safe_load(NO_STEPS_FILE.read_text(encoding="utf-8"))
    return {entry["schema"]: entry["sha256"] for entry in entries}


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
    """最新のタグからスキーマが任意のキーの追加より大きく変わったら、手順の要らない変更の一覧に今の中身で載るか、タグより新規にプラグインの版以下の手順がある（正常系）。"""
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
    schema = json.loads(json.dumps(BASE_SCHEMA))
    schema["properties"]["items"]["items"].update(changes)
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
def test_schema_change_needs_migration(current: dict[str, object], expected: bool) -> None:
    """任意のキーを追加しただけの違いは手順を求めず、それ以外の違いは求める（正常系）。"""
    # 準備
    tagged = BASE_SCHEMA
    # 実行
    result = _schema_change_needs_migration(tagged=tagged, current=current)
    # 検証
    assert result is expected
