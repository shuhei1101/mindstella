"""記録の型（record_types.py）の TypedDict のキー・必須を、記録のスキーマの properties・required と突き合わせる構造の単体テスト。"""

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import cast, is_typeddict

import pytest

# このファイルを基準にしたリポジトリの直下（tests/unit の 2 つ上）
REPO_ROOT = Path(__file__).resolve().parents[2]
PLUGIN_DIR = REPO_ROOT / "plugins" / "mindstella"
RECORD_TYPES_PATH = PLUGIN_DIR / "src" / "mindstella" / "shared" / "record_types.py"
SCHEMAS_DIR = PLUGIN_DIR / "schemas"

# TypedDict の名前と、突き合わせるスキーマのファイルと、その中の JSON Pointer
SCHEMA_LOCATIONS: dict[str, tuple[str, str]] = {
    "Tag": ("common.schema.json", "/$defs/item/properties/tags/items"),
    "Related": ("common.schema.json", "/$defs/item/properties/related/items"),
    "Link": ("common.schema.json", "/$defs/link"),
    "ItemBase": ("common.schema.json", "/$defs/item"),
    "DecisionOption": ("decisions.schema.json", "/$defs/item/properties/options/items"),
    "UserChoice": ("decisions.schema.json", "/$defs/item/properties/user_choice"),
    "DecisionItem": ("decisions.schema.json", "/$defs/item"),
    "TaskItem": ("tasks.schema.json", "/$defs/item"),
    "ResearchItem": ("research.schema.json", "/$defs/item"),
    "ExternalSource": ("docs.schema.json", "/$defs/item/properties/external"),
    "DocItem": ("docs.schema.json", "/$defs/item"),
    "TermItem": ("terms.schema.json", "/$defs/item"),
    "NoteItem": ("notes.schema.json", "/$defs/item"),
    "LogItem": ("logs.schema.json", "/$defs/item"),
    "FlowSource": ("settings.schema.json", "/properties/flow"),
    "DisplaySettings": ("settings.schema.json", "/properties/display"),
    "TranscriptionSettings": ("settings.schema.json", "/properties/transcription"),
    "MdmarkSettings": ("settings.schema.json", "/properties/mdmark"),
    "FeedbackCheckSettings": ("settings.schema.json", "/properties/feedback_check"),
    "MdmarkMediaSettings": ("settings.schema.json", "/properties/mdmark/properties/media"),
    "PresetCondition": ("settings.schema.json", "/$defs/preset_condition"),
    "PresetAnd": ("settings.schema.json", "/$defs/preset_filter/oneOf/1"),
    "PresetOr": ("settings.schema.json", "/$defs/preset_filter/oneOf/2"),
    "PresetNot": ("settings.schema.json", "/$defs/preset_filter/oneOf/3"),
    "Preset": ("settings.schema.json", "/properties/presets/items"),
    "Settings": ("settings.schema.json", ""),
    "LocationRecord": ("threads.schema.json", "/properties/items/items/properties/loc"),
    "PublishedValuesRecord": (
        "threads.schema.json",
        "/properties/items/items/properties/published_values",
    ),
    "PostFeedbackRecord": ("threads.schema.json", "/properties/items/items/properties/posts/items/properties/feedback"),
    "ThreadPostRecord": ("threads.schema.json", "/properties/items/items/properties/posts/items"),
    "ThreadEventRecord": ("threads.schema.json", "/properties/items/items/properties/events/items"),
    "ThreadKeepRecord": ("threads.schema.json", "/properties/items/items/properties/keep"),
    "ThreadRecord": ("threads.schema.json", "/properties/items/items"),
    "EditRecord": ("edits.schema.json", "/properties/items/items"),
    "EditsFileRecord": ("edits.schema.json", ""),
}

# 説明の理由で NotRequired にし、スキーマの required と突き合わせない TypedDict
SETTINGS_TYPE_NAME = "Settings"


def load_record_types() -> ModuleType:
    """record_types.py をファイルのパスから読み込む（パッケージを import の起点に追加する conftest の外にあるため）。"""
    spec = importlib.util.spec_from_file_location("record_types", RECORD_TYPES_PATH)
    if spec is None or spec.loader is None:
        raise FileNotFoundError(RECORD_TYPES_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def schema_keys(file_name: str, pointer: str) -> tuple[set[str], set[str]]:
    """スキーマのファイルの JSON Pointer の位置の、properties のキーと required のキーを返却する。"""
    node = cast("object", json.loads((SCHEMAS_DIR / file_name).read_text(encoding="utf-8")))
    for token in pointer.split("/")[1:]:
        # 配列は位置、オブジェクトはキーでたどる
        if isinstance(node, list):
            node = cast("list[object]", node)[int(token)]
        else:
            node = cast("dict[str, object]", node)[token]
    schema = cast("dict[str, object]", node)
    properties = set(cast("dict[str, object]", schema["properties"]))
    required = set(cast("list[str]", schema.get("required", [])))
    return properties, required


def typed_dict_keys(name: str) -> tuple[set[str], set[str]]:
    """record_types.py の TypedDict の全てのキーと必須のキーを返却する。"""
    typed_dict = cast("type", getattr(load_record_types(), name))
    required = set(cast("frozenset[str]", typed_dict.__required_keys__))
    optional = set(cast("frozenset[str]", typed_dict.__optional_keys__))
    return required | optional, required


def typed_dict_names(module: ModuleType) -> set[str]:
    """モジュールが定義する TypedDict の名前を返却する。"""
    return {name for name, value in cast("dict[str, object]", vars(module)).items() if is_typeddict(value)}


@pytest.mark.parametrize(
    ("name", "file_name", "pointer"),
    [
        pytest.param(name, file_name, pointer, id=name)
        for name, (file_name, pointer) in SCHEMA_LOCATIONS.items()
        if name != SETTINGS_TYPE_NAME
    ],
)
def test_typed_dict_keys_when_schema_has_same_object(
    name: str, file_name: str, pointer: str
) -> None:
    """TypedDict のキーと必須のキーがスキーマの properties と required に一致する（正常系）。"""
    # 準備
    expected = schema_keys(file_name, pointer)
    # 実行
    actual = typed_dict_keys(name)
    # 検証
    assert actual == expected


def test_typed_dict_keys_when_settings() -> None:
    """Settings のキーはスキーマの properties に一致し、summary も NotRequired にして必須のキーを持たない（正常系）。"""
    # 準備
    properties, _ = schema_keys("settings.schema.json", "")
    # 実行
    keys, required = typed_dict_keys(SETTINGS_TYPE_NAME)
    # 検証
    assert keys == properties
    assert required == set()


def test_typed_dict_keys_when_listing_all_typed_dicts() -> None:
    """record_types.py の全ての TypedDict が突き合わせの対象に載っている（正常系）。"""
    # 準備
    module = load_record_types()
    # 実行
    names = typed_dict_names(module)
    # 検証
    assert names == set(SCHEMA_LOCATIONS)
