"""移し替えの手順の操作ごとの適用方法と、手順の 1 行の説明。"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import shutil
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING, TypeGuard, cast

import yaml

from mindstella.shared.store import as_str, dump_yaml, is_dict, is_list, write_temp

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    # migrator がこのモジュールを読み込むので、型の注釈のためだけに読み込む
    from mindstella.features.migration.migrator import MigrationStep, NeededValue

# 利用者に適用してよいかを確認する操作
DESTRUCTIVE_OPS = frozenset({"rename_file", "move_dir", "delete"})

# 項目ごとに適用する操作が、各項目の位置を示すときの接頭辞
_ITEMS_PREFIX = "items[]."

# 移動前のモジュールの名前（`store` など）を再公開するフォルダ
LEGACY_IMPORT_DIR = Path(__file__).resolve().parent / "legacy_imports"

# import の起点の確認と追加を、1 つのスレッドずつにするロック
_import_path_lock = threading.Lock()

# `call` が呼ぶ変換の関数の名前
_CALL_FUNCTION = "migrate"


class StepError(Exception):
    """1 つの手順が失敗した理由。`apply_migration` がコピーから戻してバージョンと番号を添えた `StepFailedError` にする。"""


def apply_step(root: Path, step: MigrationStep) -> tuple[list[str], list[str]]:
    """操作ごとに手順を適用し、変えたファイル・フォルダ（ワークスペースからの相対パス）と手順の報告の行を返却する。"""
    args = step.args
    if step.op in ("rename_file", "move_dir"):
        return _move(root, as_str(args["from"]), as_str(args["to"])), []
    if step.op == "delete":
        return _delete(root, as_str(args["path"])), []
    if step.op == "call":
        return _call(root, step)
    return _apply_yaml_step(root, step), []


def describe_step(step: MigrationStep) -> str:
    """出力の `steps[].summary` にする、手順の中身の 1 行を作る。"""
    args = step.args
    prefix = _ITEMS_PREFIX if args.get("each_item") else ""
    if step.op == "rename_file":
        return f"{args['from']} を {args['to']} に名前を変える"
    if step.op == "move_dir":
        return f"{args['from']} を {args['to']} へ移す"
    if step.op == "delete":
        return f"{args['path']} を消す"
    if step.op == "call":
        return f"{args['script']} の変換を当てる"
    if step.op == "rename_key":
        return f"{args['file']} の {prefix}{args['from']} を {args['to']} に名前を変える"
    if step.op == "map_values":
        pairs = "、".join(f"{_show(old)} → {_show(new)}" for old, new in _as_mapping(args["map"]).items())
        return f"{args['file']} の {prefix}{args['key']} の値を置き換える（{pairs}）"
    # set_default: 値が要るときは利用者に聞く
    if "ask" in args:
        return f"{args['file']} の {prefix}{args['key']} を利用者に聞く（{args['ask']}）"
    value = json.dumps(args["value"], ensure_ascii=False)
    return f"{args['file']} の {prefix}{args['key']} が無ければ {value} を足す"


def list_needed_values(root: Path, step: MigrationStep) -> list[NeededValue]:
    """`set_default` の `ask` で、今のワークスペースにキーが無いものを返却する。"""
    # 移し替えのモジュールがこのモジュールを読み込むので、使用するときに読み込む
    from mindstella.features.migration.migrator import NeededValue

    args = step.args
    # 値が要る手順だけを確認する
    if step.op != "set_default" or "ask" not in args:
        return []
    try:
        data = _read_yaml(root, as_str(args["file"]))
    except StepError:
        # 読み込めないことは、手順を適用するときに失敗として扱う
        return []
    targets = _targets(data, each_item=bool(args["each_item"]))
    if any(args["key"] not in target for target in targets):
        return [
            NeededValue(
                file=as_str(args["file"]), key=as_str(args["key"]), description=as_str(args["ask"])
            )
        ]
    return []


def _move(root: Path, source: str, destination: str) -> list[str]:
    """ファイル・フォルダを動かす。動かす元が無ければ飛ばし、動かす先があれば例外を送出する。"""
    source_path = _resolve(root, source)
    destination_path = _resolve(root, destination)
    # 動かす元が無い: 既に動かした後として飛ばす
    if not source_path.exists():
        return []
    # 動かす先が既にある
    if destination_path.exists():
        msg = f"動かす先が既にあります: {destination}"
        raise StepError(msg)
    try:
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        source_path.rename(destination_path)
    except OSError as error:
        msg = f"{source} を {destination} に動かせません: {error.strerror or error}"
        raise StepError(msg) from error
    return [source, destination]


def _delete(root: Path, path: str) -> list[str]:
    """ファイル・フォルダを削除する。対象が無ければ飛ばす。"""
    target = _resolve(root, path)
    if not target.exists():
        return []
    try:
        # フォルダは中身ごと、ファイルはそのものを削除する
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
    except OSError as error:
        msg = f"{path} を消せません: {error.strerror or error}"
        raise StepError(msg) from error
    return [path]


def add_legacy_import_path() -> None:
    """適用済みの変換のスクリプトがモジュール名のみで import する名前のフォルダを、import の起点に 1 回だけ追加する。

    ワークスペースごとのスレッドから同時に呼ばれる。並行する移し替えの import が失敗するため、追加した起点は取り除かない。
    """
    with _import_path_lock:
        if str(LEGACY_IMPORT_DIR) not in sys.path:
            sys.path.append(str(LEGACY_IMPORT_DIR))


def _call(root: Path, step: MigrationStep) -> tuple[list[str], list[str]]:
    """手順のバージョンのフォルダの `scripts/{script}.py` を読み込み、`migrate(root)` が返却した変えたパスと報告の行を返却する。"""
    script = step.args["script"]
    path = _resolve(step.folder / "scripts", f"{script}.py")
    spec = importlib.util.spec_from_file_location(f"migration_{step.version}_{script}", path)
    if spec is None or spec.loader is None or not path.exists():
        msg = f"変換のスクリプトを読み込めません: {path}"
        raise StepError(msg)
    add_legacy_import_path()
    module = importlib.util.module_from_spec(spec)
    # 変換のスクリプトが送出するどの例外も、手順の失敗として扱う
    try:
        spec.loader.exec_module(module)
        result = cast("Callable[[Path], object]", getattr(module, _CALL_FUNCTION))(root)
    except Exception as error:
        msg = f"{script} の変換が失敗しました: {error}"
        raise StepError(msg) from error
    # (変えたもの, 報告の行) の組を返却する変換と、変えたものだけを返却する変換がある
    # 変換のスクリプトは型を持たずに読み込むため、返却する値の形を宣言する
    changed, report = (
        cast("tuple[Iterable[object], Iterable[object]]", result)
        if isinstance(result, tuple)
        else (cast("Iterable[object]", result), ())
    )
    return [str(name) for name in changed], [str(line) for line in report]


def _apply_yaml_step(root: Path, step: MigrationStep) -> list[str]:
    """YAML のキーを操作する手順を適用する。中身が変わったときだけ書き込む。"""
    args = step.args
    file_name = as_str(args["file"])
    # 対象のファイルが無い: 後のバージョンで名前を改めたファイルを指す前のバージョンの手順を、今の構造のワークスペースに適用したとして飛ばす
    if not _resolve(root, file_name).exists():
        return []
    data = _read_yaml(root, file_name)
    changed = False
    for position, target in enumerate(_targets(data, each_item=bool(args["each_item"]))):
        if step.op == "rename_key":
            changed |= _rename_key(
                target, as_str(args["from"]), as_str(args["to"]), _label(target, position)
            )
        elif step.op == "map_values":
            changed |= _map_value(target, as_str(args["key"]), _as_mapping(args["map"]))
        else:
            changed |= _set_default(target, args)
    # 何も変えなかったファイルは書き込まない
    if not changed:
        return []
    _write_yaml(root, file_name, data)
    return [file_name]


def _rename_key(target: dict[str, object], old: str, new: str, label: str) -> bool:
    """キーの位置を保ったまま名前を変える。`old` が無ければ飛ばし、`new` も持つときは例外を送出する。"""
    if old not in target:
        return False
    # 名前を変える先のキーを既に持つ
    if new in target:
        msg = f"{label}: {old} と {new} の両方を持つため、{new} に変えられません"
        raise StepError(msg)
    renamed = {(new if key == old else key): value for key, value in target.items()}
    target.clear()
    target.update(renamed)
    return True


def _as_mapping(value: object) -> dict[object, object]:
    """置き換えの対応を、キーと値を `object` のまま辞書として参照する。辞書でなければ TypeError を送出する。"""
    if not _is_mapping(value):
        msg = f"辞書ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return value


def _is_mapping(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。キーに真偽値・整数を持つ対応も、キーと値を `object` のまま絞り込む。"""
    return isinstance(value, dict)


def _map_value(target: dict[str, object], key: str, mapping: dict[object, object]) -> bool:
    """`key` の値が `mapping` にあれば置き換える。"""
    if key not in target:
        return False
    current = target[key]
    for old, new in mapping.items():
        # 真偽値と整数は == で等しくなるので、型も合わせる
        if type(old) is type(current) and old == current:
            target[key] = new
            return True
    return False


def _set_default(target: dict[str, object], args: dict[str, object]) -> bool:
    """キーが無い項目に既定の値を追加する。値が要る（`ask`）ときは何も書き込まない。"""
    if args["key"] in target or "ask" in args:
        return False
    target[as_str(args["key"])] = copy.deepcopy(args["value"])
    return True


def _targets(data: object, *, each_item: bool) -> list[dict[str, object]]:
    """手順を適用する辞書を返却する。`each_item` なら `items[]` の各項目、そうでなければ最上位の辞書。"""
    if not is_dict(data):
        return []
    if not each_item:
        return [data]
    items = data.get("items")
    return [item for item in items if is_dict(item)] if is_list(items) else []


def _label(target: dict[str, object], position: int) -> str:
    """エラーの文に添える項目の呼び名（ID があれば ID、無ければ `items[n]`）。"""
    item_id = target.get("id")
    return item_id if isinstance(item_id, str) else f"items[{position}]"


def _read_yaml(root: Path, file_name: str) -> object:
    """ワークスペースの YAML を読み込む。読み込めなければ例外を送出する。"""
    path = _resolve(root, file_name)
    try:
        return cast("object", yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError) as error:
        msg = f"{file_name} を読めません: {_reason(error)}"
        raise StepError(msg) from error


def _write_yaml(root: Path, file_name: str, data: object) -> None:
    """YAML を一時ファイルに書き込んでから置き換える。"""
    path = _resolve(root, file_name)
    try:
        temp = write_temp(path, dump_yaml(data))
    except OSError as error:
        msg = f"{file_name} を書けません: {error.strerror or error}"
        raise StepError(msg) from error
    try:
        os.replace(temp, path)
    except OSError as error:
        # 置き換えられなかった一時ファイルは残さない
        temp.unlink(missing_ok=True)
        msg = f"{file_name} を書けません: {error.strerror or error}"
        raise StepError(msg) from error


def _resolve(base: Path, relative: str) -> Path:
    """基準のフォルダからの相対パスを組み、基準の配下にあることを確認する。"""
    path = (base / relative).resolve()
    # 基準のフォルダの外を指している
    if not path.is_relative_to(base.resolve()):
        msg = f"ワークスペースの外は指せません: {relative}"
        raise StepError(msg)
    return path


def _reason(error: Exception) -> str:
    """OSError は理由の文字列を、それ以外は例外の文を 1 行で返却する。"""
    if isinstance(error, OSError):
        return error.strerror or str(error)
    return " ".join(str(error).split())


def _show(value: object) -> str:
    """説明に出す値を文字にする（真偽値は true・false）。"""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)
