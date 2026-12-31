"""記録の形式の移行（関数 `migrate`）の結合テスト。

関数はテストごとの子プロセスで呼び、結果か例外を JSON で受け取る。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_dicts, as_list, as_str, as_str_or_none
from rule_file_helpers import LOCAL_RULE_FILE, WORKSPACE_RULE_FILE, link_original
from session_fixtures import SOURCE_DIR
from workspace_fixtures import (
    LOCK_FILE_NAME,
    MDMARK_COMMAND_ENV,
    NOOP_MDMARK_COMMAND,
    RECORD_DIR,
    plugin_version,
    step_versions_after,
    workspace_id_of,
    write_yaml,
)

from .http_helpers import post_json

if TYPE_CHECKING:
    from collections.abc import Callable

    from .fixture_types import (
        CallTool,
        MakeComment,
        MakeDraft,
        MakeEdit,
        MakeItem,
        MakeLegacyWorkspace,
        MakeSubmission,
        MakeThread,
        MakeWorkspace,
        SnapshotTree,
        WriteComments,
        WriteDrafts,
        WriteEdits,
        WriteSubmissions,
        WriteThreads,
    )

# プラグインのバージョン（plugins/mindstella/version.ini の 1 行目）
PLUGIN_VERSION = plugin_version()

# バージョンを記録する前の形式から並ぶ手順のバージョン（migrations/ の全ての手順のバージョン）
STEP_VERSIONS = step_versions_after(None)

# 手順 3（set_default）が失敗する、題名を追加する手順のバージョン
SUMMARY_STEP_VERSION = "v0.3.0"

# ワークスペースのバージョンを持つファイルの名前
VERSION_FILE = "mindstella-version.ini"

# 引き渡す題名
SUMMARY = "要件出しのスキルを設計する"

# 前のバージョンの設定ファイルの名前と、今の設定ファイルの名前
LEGACY_SETTINGS = "mindmap.yaml"
SETTINGS = "config.yaml"

# 読み込めない mindmap.yaml（閉じていないフローの配列）
BROKEN_SETTINGS = "field: [\n"

# バージョンが新規のワークスペースに書き込むバージョン
NEWER_VERSION = "v99.0.0"

# 資料を mdmark の今の記載方法へ移す手順のバージョンと、その前のバージョン
MDMARK_STEP_VERSION = "v0.13.0"

# 資料を mdmark の今の記載方法へ移す手順の、v0.13.0 の中の番号
MDMARK_STEP_INDEX = 5
BEFORE_MDMARK_VERSION = "v0.12.1"

# v0.13.0 までの config.yaml の、プレビューの配信の固定のポート
FIXED_PREVIEW_PORT = 47800

# mdmark の今のバージョンで廃止した flow の範囲の定義（種類 llm・script のノード）
RETIRED_FLOW: dict[str, object] = {
    "title": "問い合わせへの自動返信",
    "scope": "メールを受け取ってから下書きを作るまで",
    "width": 600,
    "height": 200,
    "nodes": [
        {"id": "recv", "kind": "script", "x": 20, "y": 60, "w": 140, "h": 64, "name": "受け取り"},
        {
            "id": "draft",
            "kind": "llm",
            "x": 300,
            "y": 60,
            "w": 140,
            "h": 64,
            "name": "返信の下書き",
        },
    ],
    "wires": [
        {
            "id": "w-body",
            "from": "recv",
            "to": "draft",
            "line": "flow",
            "points": [[160, 92], [300, 92]],
            "label": "本文",
        }
    ],
}

# mdmark の今のバージョンで廃止した sequence の範囲の定義
RETIRED_SEQUENCE: dict[str, object] = {
    "title": "問い合わせ 1 通の流れ",
    "participants": [
        {"id": "recv", "kind": "script", "name": "受け取り"},
        {"id": "draft", "kind": "llm", "name": "返信の下書き"},
    ],
    "steps": [{"from": "recv", "to": "draft", "label": "本文"}],
}


# 子プロセスで `migrate` を呼び、結果か例外を JSON で標準出力に書き込むコード
RUNNER = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from mindstella.features.migration import migrator
from mindstella.features.migration.migration_ops import DESTRUCTIVE_OPS
to_version = migrator.parse_release_version(sys.argv[3]) if sys.argv[3] else None
try:
    report = migrator.migrate(Path(sys.argv[2]), to_version=to_version)
except Exception as error:
    lines = [str(error), *getattr(error, "lines", [])]
    print(json.dumps({"error": type(error).__name__, "text": "\\n".join(lines)}, ensure_ascii=False))
    sys.exit(0)
print(json.dumps({
    "workspace_version": None if report.workspace_version is None else str(report.workspace_version),
    "plugin_version": str(report.plugin_version),
    "relation": report.relation,
    "steps": [
        {"version": str(step.version), "index": step.index, "op": step.op, "destructive": step.op in DESTRUCTIVE_OPS or bool(step.args.get("destructive"))}
        for step in report.steps
    ],
    "backup": None if report.backup is None else {"kind": report.backup.kind, "ref": report.backup.ref},
    "recorded": None if report.recorded is None else str(report.recorded),
    "provisional": report.provisional,
    "not_carried": report.not_carried,
    "kept_files": report.kept_files,
    "reports": report.reports,
    "source_files": report.source_files,
}, ensure_ascii=False))
"""


@dataclass(frozen=True)
class MigrateResult:
    """`migrate` の結果。例外のときは `error` に型の名前、`text` にメッセージと行を持つ。"""

    error: str | None
    text: str
    data: dict[str, object] | None


def _migrate(
    root: Path, to_version: str | None = None, env: dict[str, str] | None = None
) -> MigrateResult:
    """子プロセスで `migrate` を呼ぶ。"""
    completed = subprocess.run(
        [sys.executable, "-c", RUNNER, str(SOURCE_DIR), str(root), to_version or ""],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={
            **os.environ,
            "PYTHONUTF8": "1",
            MDMARK_COMMAND_ENV: NOOP_MDMARK_COMMAND,
            **(env or {}),
        },
        check=True,
    )
    payload = as_dict(cast("object", json.loads(completed.stdout.strip().splitlines()[-1])))
    if "error" in payload:
        return MigrateResult(error=as_str_or_none(payload["error"]), text=as_str(payload["text"]), data=None)
    return MigrateResult(error=None, text="", data=payload)


def _retired_range(directive: str, definition: dict[str, object]) -> str:
    """廃止した図の範囲（マーカーと JSON のコードブロック）を返却する。"""
    body = json.dumps(definition, ensure_ascii=False, indent=2)
    return f"<!-- {directive} -->\n\n```json\n{body}\n```\n\n<!-- /{directive} -->\n"


def _make_mdmark_workspace(make_workspace: MakeWorkspace, make_item: MakeItem) -> Path:
    """A-1 に flow・sequence の図、A-2 に引数を書き込んだ表のマーカーを持つ、v0.12.1 のワークスペースを作る。"""
    root = make_workspace(
        make_item("A-1", body="docs/A-1.md"),
        make_item("A-2", body="docs/A-2.md"),
        bodies={
            "A-1.md": f"# 構成\n\n{_retired_range('flow', RETIRED_FLOW)}\n{_retired_range('sequence', RETIRED_SEQUENCE)}",
            "A-2.md": "# 一覧\n\n<!-- table: data +count -->\n\n| 名前 | 数 |\n| --- | --- |\n| a | 1 |\n\n<!-- /table -->\n",
        },
        legacy_bodies=True,
    )
    (root / RECORD_DIR / VERSION_FILE).write_text(f"{BEFORE_MDMARK_VERSION}\n", encoding="utf-8")
    return root


def _read_items(root: Path, file_name: str) -> list[dict[str, object]]:
    """ワークスペースの種類ごとの YAML の項目の並びを読み込む。"""
    return as_dicts(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / file_name).read_text(encoding="utf-8"))))["items"])


def _read_docs(root: Path) -> list[dict[str, object]]:
    """ワークスペースの資料の並びを読み込む。"""
    return as_dicts(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "docs.yaml").read_text(encoding="utf-8"))))["items"])


def _mtimes(root: Path) -> dict[str, int]:
    """フォルダの下の全てのファイルの更新日時（ナノ秒）を、相対パス → 更新日時で返却する。"""
    return {
        path.relative_to(root).as_posix(): path.stat().st_mtime_ns
        for path in sorted(root.rglob("*"))
        if path.is_file() and path.name != LOCK_FILE_NAME
    }


def _git(cwd: Path, *args: str) -> str:
    """cwd で git を呼び、標準出力を返却する。失敗したら例外にする。"""
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return result.stdout


def _init_git(path: Path) -> None:
    """フォルダを git の作業ツリーにし、コミットに要る作者をそのリポジトリの設定に配置する。"""
    _git(path, "init", "-q")
    _git(path, "config", "user.name", "テスト")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "commit.gpgsign", "false")


def _create_current_workspace(tmp_path: Path, valid_settings: dict[str, object]) -> Path:
    """プラグインのバージョンを記録した今の形式のワークスペースを作り、そのフォルダを返却する。"""
    root = tmp_path / "current"
    records = root / RECORD_DIR
    (records / "docs").mkdir(parents=True)
    write_yaml(records / "config.yaml", valid_settings)
    # 作成と同じく、2 行目にそのバージョンの手順を適用し終えた数を配置する
    steps = as_list(as_dict(cast("object", yaml.safe_load(
        (MIGRATIONS_DIR / PLUGIN_VERSION / "steps.yaml").read_text(encoding="utf-8")
    )))["steps"])
    (records / VERSION_FILE).write_text(f"{PLUGIN_VERSION}\n{len(steps)}\n", encoding="utf-8")
    # 作成で配置される、プラグインと同じ中身のスキーマの複製
    copies = records / "schemas"
    copies.mkdir()
    for name in SOURCE_SCHEMAS:
        shutil.copyfile(PLUGIN_SCHEMA_DIR / name, copies / name)
    return root


# 子プロセスでプラグインの配信の設定を組み立て、YAML で標準出力に書き込むコード
SOURCE_CONFIG_RUNNER = """
import sys
import pytest
import yaml
sys.path.insert(0, sys.argv[1])
from mindstella.shared import store
print(yaml.safe_dump(store.build_source_config("current", "題名"), allow_unicode=True, sort_keys=False))
"""


def _build_source_config() -> dict[str, object]:
    """プラグインの `build_source_config` が組み立てる配信の設定を返却する。"""
    completed = subprocess.run(
        [sys.executable, "-c", SOURCE_CONFIG_RUNNER, str(SOURCE_DIR)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return as_dict(cast("object", yaml.safe_load(completed.stdout)))


# 配信の設定が指すスキーマ（プラグインの `schemas/` の中の名前）
SOURCE_SCHEMAS = (
    "common.schema.json",
    "decisions.schema.json",
    "tasks.schema.json",
    "research.schema.json",
    "docs.schema.json",
    "terms.schema.json",
    "notes.schema.json",
    "logs.schema.json",
)

# プラグインのスキーマの配置先
PLUGIN_SCHEMA_DIR = SOURCE_DIR.parent / "schemas"

# 移し替えの手順の配置先
MIGRATIONS_DIR = SOURCE_DIR.parent / "migrations"


def _read_version(root: Path) -> str:
    """記録のフォルダのバージョンのファイルの 1 行目。"""
    return (root / RECORD_DIR / VERSION_FILE).read_text(encoding="utf-8").splitlines()[0]


def test_normal_when_apply(make_legacy_workspace: MakeLegacyWorkspace) -> None:
    """コピーを取ってプラグインのバージョンまでの手順を適用し、題名に仮の値を入れてバージョンのファイルを書き込む（正常系）。"""
    # 準備
    root = make_legacy_workspace(
        legacy_docs={"A-1": True, "A-2": False},
        without_summary=True,
        settings_file=LEGACY_SETTINGS,
        top=True,
    )
    before = {
        as_dict(item)["id"]: item
        for item in as_list(as_dict(cast("object", yaml.safe_load((root / "docs.yaml").read_text(encoding="utf-8"))))["items"])
    }
    docs_before = (root / "docs.yaml").read_bytes()
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    payload = result.data
    assert payload is not None
    after = {item["id"]: item for item in _read_docs(root)}
    assert (after["A-1"]["status"], after["A-2"]["status"]) == ("完成", "下書き")
    assert "done" not in after["A-1"]
    assert "done" not in after["A-2"]
    # 更新日時は v0.13.0 の手順で history.yaml の行へ値を変えずに移る
    history = as_dict(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "history.yaml").read_text(encoding="utf-8"))))[
        "items"
    ])
    assert as_dict(history["A-1"])["updated"] == as_dict(before["A-1"])["updated"]
    assert as_dict(history["A-2"])["updated"] == as_dict(before["A-2"])["updated"]
    # 設定ファイルの名前が改まって記録のフォルダへ移り、本文のフォルダは v0.14.0 の手順で直下へ戻る
    assert sorted(path.name for path in root.iterdir()) == [RECORD_DIR, "docs"]
    settings = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / SETTINGS).read_text(encoding="utf-8"))))
    assert settings["summary"] == root.name
    assert {"file": ".mindstella/config.yaml", "key": "summary", "value": root.name} in as_list(
        payload["provisional"]
    )
    assert as_dict(payload["backup"])["kind"] == "copy"
    assert (Path(as_str(as_dict(payload["backup"])["ref"])) / "docs.yaml").read_bytes() == docs_before
    assert (Path(as_str(as_dict(payload["backup"])["ref"])) / LEGACY_SETTINGS).exists()
    assert _read_version(root) == PLUGIN_VERSION
    assert payload["recorded"] == PLUGIN_VERSION


# 子プロセスで、引き渡した全てのワークスペースの `migrate` をスレッドから同時に呼び、例外の並びを標準出力に書き込むコード
CONCURRENT_RUNNER = """
import json, sys, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from mindstella.features.migration import migrator
roots = [Path(name) for name in sys.argv[2:]]
barrier = threading.Barrier(len(roots))
def run(root):
    barrier.wait()
    migrator.migrate(root, to_version=None)
with ThreadPoolExecutor(max_workers=len(roots)) as pool:
    futures = [pool.submit(run, root) for root in roots]
print(json.dumps([None if future.exception() is None else repr(future.exception()) for future in futures]))
"""

# 記録の中の日時（移し替えのたびに変わる）
RECORD_TIME_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}T[\d:.]+(?:Z|[+-]\d{2}:\d{2})")


def _comparable_records(root: Path) -> dict[str, str]:
    """ワークスペースのファイルの相対パスと中身を、日時と、フォルダの名前から作る値を置き換えて返却する。"""
    workspace_id = workspace_id_of(root)
    return {
        path.relative_to(root).as_posix(): RECORD_TIME_PATTERN.sub("{日時}", path.read_text(encoding="utf-8"))
        .replace(workspace_id, "{ID}")
        .replace(root.name, "{名前}")
        for path in sorted(root.rglob("*"))
        if path.is_file() and path.name != LOCK_FILE_NAME
    }


def test_normal_when_migrated_concurrently(tmp_path: Path, make_legacy_workspace: MakeLegacyWorkspace) -> None:
    """1 つのプロセスで 4 つのワークスペースを同時に移し替えても、1 つずつ移し替えた場合と同じ記録になる（正常系）。"""
    # 準備
    source = make_legacy_workspace(
        legacy_docs={"A-1": True, "A-2": False},
        without_summary=True,
        settings_file=LEGACY_SETTINGS,
        top=True,
    )
    single = shutil.copytree(source, tmp_path / "talk-single")
    roots = [shutil.copytree(source, tmp_path / f"talk-parallel-{number}") for number in range(1, 5)]
    expected = _migrate(single)
    assert expected.error is None, expected.text
    # 実行
    completed = subprocess.run(
        [sys.executable, "-c", CONCURRENT_RUNNER, str(SOURCE_DIR), *map(str, roots)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1", MDMARK_COMMAND_ENV: NOOP_MDMARK_COMMAND},
        check=True,
    )
    # 検証
    assert json.loads(completed.stdout.strip().splitlines()[-1]) == [None, None, None, None]
    assert [_read_version(root) for root in roots] == [PLUGIN_VERSION] * 4
    assert [_comparable_records(root) for root in roots] == [_comparable_records(single)] * 4


def test_normal_when_backup_git(tmp_path: Path, make_legacy_workspace: MakeLegacyWorkspace) -> None:
    """git の作業ツリーの中のワークスペースでは、ワークスペースのパスだけをコミットしてコピーにする（正常系）。"""
    # 準備
    root = make_legacy_workspace(
        legacy_docs={"A-1": True}, without_summary=True, settings_file=LEGACY_SETTINGS, top=True
    )
    # ワークスペースの親を作業ツリーにし、外部のファイルはどちらもコミットしない
    _init_git(tmp_path)
    (tmp_path / "other.txt").write_text("外のファイル\n", encoding="utf-8")
    (tmp_path / "staged.txt").write_text("ステージしたファイル\n", encoding="utf-8")
    _git(tmp_path, "add", "staged.txt")
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    backup = as_dict(result.data["backup"])
    assert backup["kind"] == "git"
    committed = _git(tmp_path, "show", "--name-only", "--pretty=format:", as_str(backup["ref"])).split()
    assert committed != []
    assert all(name.startswith(f"{root.name}/") for name in committed)
    assert _git(tmp_path, "diff", "--cached", "--name-only").split() == ["staged.txt"]


def test_normal_when_same(
    tmp_path: Path, valid_settings: dict[str, object], snapshot_tree: SnapshotTree
) -> None:
    """今のバージョンのワークスペースでは並べる手順が無く、何も書き込まない（正常系）。"""
    # 準備
    root = _create_current_workspace(tmp_path, valid_settings)
    before = (snapshot_tree(root), _mtimes(root))
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert (result.data["relation"], result.data["steps"], result.data["provisional"]) == (
        "same",
        [],
        [],
    )
    assert (snapshot_tree(root), _mtimes(root)) == before


def test_normal_when_backup_ignored(
    tmp_path: Path, make_legacy_workspace: MakeLegacyWorkspace
) -> None:
    """git の作業ツリーの中でも、ignore されたファイルを持つワークスペースは複製でコピーを取る（正常系）。"""
    # 準備
    root = make_legacy_workspace(
        legacy_docs={"A-1": True}, without_summary=True, settings_file=LEGACY_SETTINGS, top=True
    )
    _init_git(tmp_path)
    (tmp_path / ".gitignore").write_text("*\n", encoding="utf-8")
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    backup = as_dict(result.data["backup"])
    assert backup["kind"] == "copy"
    assert (Path(as_str(backup["ref"])) / "docs.yaml").exists()
    assert _git(tmp_path, "rev-list", "--all", "--count").strip() == "0"


def test_normal_when_already_current(
    make_workspace: MakeWorkspace, make_item: MakeItem, valid_settings: dict[str, object]
) -> None:
    """今の構造（config.yaml が題名を持ち、資料が status）にバージョンのファイルが無くても、何も変えずに成功する（正常系）。"""
    # 準備（今の構造の設定はワークスペースの ID を持つ）
    root = make_workspace(
        make_item("A-1", status="完成"),
        settings={"id": "mindstella-workspace-0a1b2c", **valid_settings},
    )
    watched = [root / RECORD_DIR / SETTINGS, root / RECORD_DIR / "docs.yaml"]
    before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in watched]
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert result.data["provisional"] == []
    assert [(path.read_bytes(), path.stat().st_mtime_ns) for path in watched] == before
    assert not (root / LEGACY_SETTINGS).exists()
    assert not (root / SETTINGS).exists()


def test_normal_when_field_to_playbooks(
    make_workspace: MakeWorkspace, valid_settings: dict[str, object]
) -> None:
    """v0.5.0 の手順で前のバージョンの設定ファイル mindmap.yaml の field を playbooks の 1 件の配列へ移す（正常系）。"""
    # 準備
    settings = {**valid_settings, "field": "システム開発", "target_label": "システム"}
    root = make_workspace(settings=settings, settings_file=LEGACY_SETTINGS, top=True)
    (root / VERSION_FILE).write_text("v0.4.0\n", encoding="utf-8")
    # 実行
    result = _migrate(root, to_version="v0.5.0")
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert [(step["version"], step["op"]) for step in as_dicts(result.data["steps"])] == [("v0.5.0", "call")]
    moved = as_dict(cast("object", yaml.safe_load((root / LEGACY_SETTINGS).read_text(encoding="utf-8"))))
    assert "field" not in moved
    assert moved["playbooks"] == ["システム開発"]
    assert moved["target_label"] == "システム"
    assert (root / VERSION_FILE).read_text(encoding="utf-8") == "v0.4.0\n"


def test_normal_when_rename_settings_file(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """v0.6.0 の手順で mindmap.yaml を config.yaml に改め、直下の記録を .mindstella/ へ移す（正常系）。"""
    # 準備
    # 前のバージョン（v0.5.0）の形式: config.yaml を持たず、題名を持つ mindmap.yaml を持つ。記録は全て直下にある
    root = make_workspace(
        make_item("D-1", body="D-1.md"),
        bodies={"D-1.md": "本文\n"},
        settings_file=LEGACY_SETTINGS,
        top=True,
        with_history=False,
    )
    (root / VERSION_FILE).write_text("v0.5.0\n", encoding="utf-8")
    (root / "release").mkdir(exist_ok=True)
    (root / "release" / "資料.md").write_text("資料\n", encoding="utf-8")
    (root / "preview.html").write_text("<html></html>\n", encoding="utf-8")
    legacy = {
        "config": (root / LEGACY_SETTINGS).read_bytes(),
        "decisions": (root / "decisions.yaml").read_bytes(),
        "body": (root / "docs" / "D-1.md").read_bytes(),
        "release": (root / "release" / "資料.md").read_bytes(),
    }
    # 実行
    result = _migrate(root, to_version="v0.6.0")
    # 検証
    assert result.error is None, result.text
    payload = result.data
    assert payload is not None
    assert payload["workspace_version"] == "v0.5.0"
    steps = as_dicts(payload["steps"])
    assert {step["version"] for step in steps} == {"v0.6.0"}
    assert (steps[0]["op"], steps[0]["destructive"]) == ("rename_file", True)
    assert all(step["destructive"] for step in steps)
    # 直下には記録のフォルダだけが残る
    assert [path.name for path in root.iterdir()] == [RECORD_DIR]
    records = root / RECORD_DIR
    assert (records / SETTINGS).read_bytes() == legacy["config"]
    assert (records / "decisions.yaml").read_bytes() == legacy["decisions"]
    assert (records / "docs" / "D-1.md").read_bytes() == legacy["body"]
    assert (records / "release" / "資料.md").read_bytes() == legacy["release"]
    assert payload["provisional"] == []
    assert (records / VERSION_FILE).read_text(encoding="utf-8") == "v0.5.0\n"


def test_error_when_newer(
    tmp_path: Path, valid_settings: dict[str, object], snapshot_tree: SnapshotTree
) -> None:
    """バージョンが新規のワークスペースには手順を適用しない（異常系）。"""
    # 準備
    root = _create_current_workspace(tmp_path, valid_settings)
    (root / RECORD_DIR / VERSION_FILE).write_text(f"{NEWER_VERSION}\n", encoding="utf-8")
    before = snapshot_tree(root)
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error == "WorkspaceNewerError"
    assert NEWER_VERSION in result.text
    assert PLUGIN_VERSION in result.text
    assert snapshot_tree(root) == before
    assert list(root.parent.glob(f"{root.name}.before-*")) == []


def test_error_when_step_fails(
    make_legacy_workspace: MakeLegacyWorkspace, snapshot_tree: SnapshotTree
) -> None:
    """手順 1・2 が docs.yaml を書き換えた後に手順 3 が失敗すると、コピーから戻して終わる（異常系）。"""
    # 準備
    root = make_legacy_workspace(
        legacy_docs={"A-1": True, "A-2": False}, settings_file=LEGACY_SETTINGS, top=True
    )
    # 手順 3 が読み込む mindmap.yaml だけを読み込めない中身にする
    (root / LEGACY_SETTINGS).write_text(BROKEN_SETTINGS, encoding="utf-8")
    before = snapshot_tree(root)
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error == "StepFailedError"
    assert result.text.startswith(f"{SUMMARY_STEP_VERSION} の手順 3（set_default）: ")
    assert LEGACY_SETTINGS in result.text
    # 手順 1・2 が書き換えた docs.yaml も含めて、全てのファイルが呼ぶ前と同じ
    assert snapshot_tree(root) == before


def test_error_when_schema_mismatch(
    make_workspace: MakeWorkspace, valid_settings: dict[str, object], snapshot_tree: SnapshotTree
) -> None:
    """手順を適用した後にスキーマに合わなければコピーから戻し、バージョンを書き込まない（異常系）。"""
    # 準備
    root = make_workspace(settings={**valid_settings, "summary": 123}, legacy_bodies=True)
    (root / RECORD_DIR / VERSION_FILE).write_text("v0.13.0\n", encoding="utf-8")
    before = snapshot_tree(root)
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error == "SchemaMismatchError"
    assert any(
        line.startswith("config.yaml: ") and "summary" in line for line in result.text.splitlines()
    )
    assert snapshot_tree(root) == before


def test_error_when_workspace_not_found(tmp_path: Path, snapshot_tree: SnapshotTree) -> None:
    """config.yaml も mindmap.yaml も無いフォルダを指すと、何も書き込まずに終わる（異常系）。"""
    # 準備
    root = tmp_path / "empty"
    root.mkdir()
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error == "WorkspaceNotFoundError"
    assert str(root) in result.text
    assert snapshot_tree(root) == {}


def _read_decisions(root: Path) -> list[dict[str, object]]:
    """ワークスペースの検討事項の並びを読み込む。"""
    return _read_items(root, "decisions.yaml")


def test_normal_when_answer_to_option(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """v0.7.0 の手順で、案を持たない決定済みの検討事項にだけ回答から採用した案を作る（正常系）。"""
    # 準備
    adopted_option = {"key": "A", "content": "案 A", "adopted": True}
    decided = make_item("D-1", status="決定済み", answer="種類ごとに分ける", reason="探しやすい")
    undecided = make_item("D-2", status="未決定")
    already = make_item("D-3", status="決定済み", options=[adopted_option])
    root = make_workspace(
        *(
            {key: value for key, value in item.items() if key != "options"}
            for item in (decided, undecided)
        ),
        already,
        with_history=False,
    )
    (root / RECORD_DIR / VERSION_FILE).write_text("v0.6.0\n", encoding="utf-8")
    before = _read_decisions(root)
    # 実行
    result = _migrate(root, to_version="v0.7.0")
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert [
        (step["version"], step["op"], step["destructive"]) for step in as_dicts(result.data["steps"])
    ] == [("v0.7.0", "call", False)]
    after = _read_decisions(root)
    assert after[0]["options"] == [
        {"key": "A", "content": "種類ごとに分ける", "reason": "探しやすい", "adopted": True}
    ]
    for key in ("status", "answer", "updated"):
        assert after[0][key] == before[0][key]
    assert after[1:] == before[1:]
    assert (root / RECORD_DIR / VERSION_FILE).read_text(encoding="utf-8") == "v0.6.0\n"
    # もう一度当てても、案は 1 件のまま
    again = _migrate(root, to_version="v0.7.0")
    assert again.error is None, again.text
    assert len(as_list(_read_decisions(root)[0]["options"])) == 1


def test_normal_when_submissions_to_threads(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_submission: MakeSubmission,
    write_submissions: WriteSubmissions,
    call_tool: CallTool,
) -> None:
    """v0.7.0 のワークスペースの送信を、取り込み済みはクローズ、取り込んでいないものはオープンのスレッドへ移す（正常系）。"""
    # 準備
    taken_at = "2026-10-02T08:00:00+00:00"
    root = make_workspace(make_item("D-1"))
    no_target = make_submission("S-2", body="全体に目を通した")
    del no_target["target"]
    write_submissions(root, make_submission("S-1", taken=taken_at), no_target)
    (root / RECORD_DIR / VERSION_FILE).write_text("v0.7.0\n", encoding="utf-8")
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    threads = _read_items(root, "threads.yaml")
    closed, opened = threads
    assert (closed["id"], closed["status"], closed["target"]) == ("TH-1", "closed", "D-1")
    assert [(event["kind"], event["author"]) for event in as_dicts(closed["events"])] == [("closed", "ai")]
    assert as_dicts(closed["posts"])[0]["taken"] == taken_at
    assert (opened["id"], opened["status"], "target" in opened) == ("TH-2", "open", False)
    assert as_dicts(opened["posts"])[0]["taken"] is None
    # 利用者が送信したものは利用者の既読
    assert [as_dicts(thread["posts"])[0]["seen"] for thread in threads] == [True, True]
    assert not (root / RECORD_DIR / "submissions.yaml").exists()
    assert call_tool("check", workspace=str(root)).data == {
        "ok": True,
        "problems": [],
        "warnings": [],
    }
    awaiting = call_tool("threads", workspace=str(root), awaiting=True)
    assert awaiting.data is not None
    assert [item["id"] for item in as_dicts(awaiting.data["items"])] == ["TH-2"]


def test_normal_when_tags_to_vocabulary(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    snapshot_tree: SnapshotTree,
) -> None:
    """v0.9.0 のワークスペースの項目とスレッドが使用しているタグを、説明なしで語彙へ登録する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", tags=["保存", "通知"]), make_item("N-1", tags=["脱線", "保存"])
    )
    write_threads(root, make_thread("TH-1", tags=["起票"]))
    (root / RECORD_DIR / VERSION_FILE).write_text("v0.9.0\n", encoding="utf-8")
    config_path = root / RECORD_DIR / SETTINGS
    settings_before = cast("object", yaml.safe_load(config_path.read_text(encoding="utf-8")))
    records_before = {
        name: data
        for name, data in snapshot_tree(root).items()
        if name != f"{RECORD_DIR}/{SETTINGS}"
    }
    # 実行（この手順の次のバージョンが語彙を削除するので、v0.10.0 までを適用する）
    result = _migrate(root, to_version="v0.10.0")
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert [
        (step["version"], step["op"], step["destructive"]) for step in as_dicts(result.data["steps"])
    ] == [("v0.10.0", "call", False)]
    settings = as_dict(cast("object", yaml.safe_load(config_path.read_text(encoding="utf-8"))))
    assert settings["tags"] == [
        {"name": "保存"},
        {"name": "脱線"},
        {"name": "起票"},
        {"name": "通知"},
    ]
    assert {key: value for key, value in settings.items() if key != "tags"} == settings_before
    records_after = {
        name: data
        for name, data in snapshot_tree(root).items()
        if name != f"{RECORD_DIR}/{SETTINGS}"
    }
    assert records_after == records_before
    # もう一度当てても、タグは 4 件のまま
    again = _migrate(root, to_version="v0.10.0")
    assert again.error is None, again.text
    assert len(as_list(as_dict(cast("object", yaml.safe_load(config_path.read_text(encoding="utf-8"))))["tags"])) == 4


def test_normal_when_tag_vocabulary_removed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    valid_settings: dict[str, object],
    snapshot_tree: SnapshotTree,
) -> None:
    """v0.10.0 のワークスペースの config.yaml からタグの語彙を削除し、項目とスレッドのタグは残す（正常系）。"""
    # 準備
    vocabulary = [{"name": "保存", "summary": "保存の話"}, {"name": "通知"}]
    root = make_workspace(
        make_item("D-1", tags=["保存", "通知"]), settings={**valid_settings, "tags": vocabulary}
    )
    write_threads(root, make_thread("TH-1", tags=["起票"]))
    (root / RECORD_DIR / VERSION_FILE).write_text("v0.10.0\n", encoding="utf-8")
    config_path = root / RECORD_DIR / SETTINGS
    settings_before = as_dict(cast("object", yaml.safe_load(config_path.read_text(encoding="utf-8"))))
    records_before = {
        name: data
        for name, data in snapshot_tree(root).items()
        if name != f"{RECORD_DIR}/{SETTINGS}"
    }
    # 実行
    result = _migrate(root, to_version="v0.11.0")
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert [
        (step["version"], step["op"], step["destructive"]) for step in as_dicts(result.data["steps"])
    ] == [("v0.11.0", "call", True)]
    settings = cast("object", yaml.safe_load(config_path.read_text(encoding="utf-8")))
    assert settings == {key: value for key, value in settings_before.items() if key != "tags"}
    records_after = {
        name: data
        for name, data in snapshot_tree(root).items()
        if name != f"{RECORD_DIR}/{SETTINGS}"
    }
    assert records_after == records_before
    # もう一度当てても、config.yaml は変わらない
    config_after = config_path.read_text(encoding="utf-8")
    again = _migrate(root, to_version="v0.11.0")
    assert again.error is None, again.text
    assert config_path.read_text(encoding="utf-8") == config_after


def test_normal_when_tags_to_objects(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """v0.11.0 のワークスペースの項目の文字列のタグを {name} に置き換え、スレッドのタグは残す（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", tags=["保存", "通知", "ＡＰＩ", "api"]),
        make_item("N-1", tags=[]),
        with_history=False,
    )
    write_threads(root, make_thread("TH-1", tags=["起票"]))
    (root / RECORD_DIR / VERSION_FILE).write_text("v0.11.0\n", encoding="utf-8")
    decisions_path = root / RECORD_DIR / "decisions.yaml"
    updated_before = _read_decisions(root)[0]["updated"]
    # 実行
    result = _migrate(root, to_version="v0.12.0")
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert [
        (step["version"], step["op"], step["destructive"]) for step in as_dicts(result.data["steps"])
    ] == [("v0.12.0", "call", True)]
    decision = _read_decisions(root)[0]
    assert decision["tags"] == [{"name": "保存"}, {"name": "通知"}, {"name": "ＡＰＩ"}]
    assert decision["updated"] == updated_before
    assert _read_items(root, "notes.yaml")[0]["tags"] == []
    assert _read_items(root, "threads.yaml")[0]["tags"] == ["起票"]
    # もう一度当てても、D-1 は変わらない
    decisions_after = decisions_path.read_text(encoding="utf-8")
    again = _migrate(root, to_version="v0.12.0")
    assert again.error is None, again.text
    assert decisions_path.read_text(encoding="utf-8") == decisions_after


def test_normal_when_project_index_layout(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """v0.12.0 のワークスペースの参照・本文・履歴を、記録を project-index で配る構造にする（正常系）。"""
    # 準備
    stamps = {"created": "2026-10-01T00:00:00+00:00", "updated": "2026-10-02T00:00:00+00:00"}
    history = [
        {"seq": 2, "at": "2026-10-02T00:00:00+00:00", "by": "ai", "before": {"answer": None}}
    ]
    root = make_workspace(
        make_item("D-1", **stamps),
        make_item(
            "D-2",
            depends_on=["D-1"],
            parent="D-1",
            related=["R-1"],
            body="D-2.md",
            history=history,
            **stamps,
        ),
        make_item("R-1", **stamps),
        make_item("T-1", depends_on=["T-2"], **{"for": ["D-2"]}, **stamps),
        make_item("T-2", **stamps),
        bodies={"D-2.md": "D-2 の本文\n"},
        with_history=False,
    )
    (root / RECORD_DIR / VERSION_FILE).write_text("v0.12.0\n", encoding="utf-8")
    # 実行
    result = _migrate(root, to_version=MDMARK_STEP_VERSION)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    # 手順は refs_to_related・body_to_docs_path・place_source_config・meta_to_history_yaml・mdmark_documents の順
    assert [
        (step["version"], step["op"], step["destructive"]) for step in as_dicts(result.data["steps"])
    ] == [
        ("v0.13.0", "call", True),
        ("v0.13.0", "call", True),
        ("v0.13.0", "call", False),
        ("v0.13.0", "call", True),
        ("v0.13.0", "call", True),
    ]
    decisions = {item["id"]: item for item in _read_decisions(root)}
    tasks = {item["id"]: item for item in _read_items(root, "tasks.yaml")}
    assert decisions["D-2"]["related"] == [
        {"to": "D-1", "type": "depends_on"},
        {"to": "D-1", "type": "parent"},
        {"to": "R-1", "type": "see_also"},
    ]
    assert not {"depends_on", "parent", "updated", "history"} & set(decisions["D-2"])
    assert tasks["T-1"]["related"] == [
        {"to": "T-2", "type": "depends_on"},
        {"to": "D-2", "type": "for"},
    ]
    assert not {"for", "depends_on"} & set(tasks["T-1"])
    assert decisions["D-2"]["body"] == "docs/D-2.md"
    row = as_dict(as_dict(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "history.yaml").read_text(encoding="utf-8"))))["items"])[
        "D-2"
    ])
    assert (row["updated"], row["history"]) == (stamps["updated"], history)
    assert (root / RECORD_DIR / "dev-docs.yaml").is_file()
    assert (root / RECORD_DIR / "schemas").is_dir()
    after = snapshot_tree(root)
    again = _migrate(root, to_version=MDMARK_STEP_VERSION)
    assert again.error is None, again.text
    assert snapshot_tree(root) == after


def test_normal_when_mdmark_documents(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool
) -> None:
    """資料の flow・sequence の図を map へ、引数のマーカーを JSON の記載へ移し、map の種類を設定へ移す（正常系）。"""
    # 準備
    root = _make_mdmark_workspace(make_workspace, make_item)
    # 実行（実際の mdmark の CLI を呼ぶ。空の指定は既定の差し替えを削除する）
    result = _migrate(root, env={MDMARK_COMMAND_ENV: ""})
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    record = root / RECORD_DIR
    first = (root / "docs" / "A-1.mark.md").read_text(encoding="utf-8")
    assert "<!-- flow" not in first
    assert "<!-- sequence" not in first
    assert first.count("<!-- /map -->") == 2
    second = (root / "docs" / "A-2.mark.md").read_text(encoding="utf-8")
    assert '<!-- table: {"kind": "data"' in second
    settings = as_dict(cast("object", yaml.safe_load((record / SETTINGS).read_text(encoding="utf-8"))))
    assert {"llm", "script"} <= set(as_dict(as_dict(as_dict(settings["mdmark"])["map"])["kinds"]))
    # v0.13.0 の 5 件目（mdmark_documents）の報告の行
    prefix = f"{MDMARK_STEP_VERSION} #{MDMARK_STEP_INDEX}: "
    assert [line for line in as_list(result.data["reports"]) if as_str(line).startswith(prefix)] != []
    assert not (record / "mdmark.config.yaml").exists()
    assert not (record / ".mdmark").exists()
    assert call_tool("check", workspace=str(root)).data == {
        "ok": True,
        "problems": [],
        "warnings": [],
    }


def test_error_when_mdmark_documents_fail(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree, tmp_path: Path
) -> None:
    """mdmark の CLI が終了コード 0 以外で終わると、コピーから戻してエラーを返却する（異常系）。"""
    # 準備
    root = _make_mdmark_workspace(make_workspace, make_item)
    fake = tmp_path / "fake_mdmark.py"
    fake.write_text(
        'import sys\nprint("変換できません: docs/A-1.md")\nsys.exit(1)\n', encoding="utf-8"
    )
    before = snapshot_tree(root)
    # 実行
    result = _migrate(
        root, to_version=MDMARK_STEP_VERSION, env={MDMARK_COMMAND_ENV: f"{sys.executable} {fake}"}
    )
    # 検証
    assert result.error == "StepFailedError"
    assert result.text.startswith(f"{MDMARK_STEP_VERSION} の手順 {MDMARK_STEP_INDEX}（call）: ")
    assert "変換できません: docs/A-1.md" in result.text
    assert snapshot_tree(root) == before


# v0.14.0 の手順で削除する設定のキーを持つ設定
DISCUSSION_SETTINGS: dict[str, object] = {
    "playbooks": ["壁打ち"],
    "goal": {"phase": "結論", "summary": "まとめる", "deliverables": []},
    "phases": ["問い", "結論"],
    "targets": [{"name": "認証"}],
    "target_label": "対象",
    "categories": [{"name": "方式", "target": "認証", "summary": "方式の話"}],
}


def test_normal_when_discussion_keys_removed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    valid_settings: dict[str, object],
    snapshot_tree: SnapshotTree,
) -> None:
    """v0.14.0 の手順で、削除するキーを削除し、対象・カテゴリーをタグへ、属性・観点・確かさを本文へ移す（正常系）。"""
    # 準備
    root = make_workspace(
        make_item(
            "D-1",
            phase="結論",
            target="認証",
            category="方式",
            attrs={"優先度": "高"},
            weight="大",
        ),
        make_item("A-1", deliverable=True, status="完成", body="docs/A-1.mark.md"),
        make_item("R-1", angles=["費用", "運用"], confidence="中"),
        settings={**valid_settings, **DISCUSSION_SETTINGS},
        bodies={"A-1.mark.md": "資料の本文\n"},
        legacy_bodies=True,
    )
    records = root / RECORD_DIR
    (records / VERSION_FILE).write_text("v0.13.0\n", encoding="utf-8")
    (records / "release").mkdir(exist_ok=True)
    (records / "release" / "資料.md").write_text("書き出した資料\n", encoding="utf-8")
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    settings = cast("object", yaml.safe_load((records / SETTINGS).read_text(encoding="utf-8")))
    assert settings == valid_settings
    removed = {
        "phase",
        "target",
        "category",
        "attrs",
        "weight",
        "deliverable",
        "angles",
        "confidence",
    }
    decision = _read_decisions(root)[0]
    research = _read_items(root, "research.yaml")[0]
    doc = _read_docs(root)[0]
    assert not removed & (set(decision) | set(research) | set(doc))
    assert decision["tags"] == [{"name": "topic:認証"}, {"name": "topic:方式"}]
    assert "| 優先度 | 高 |" in (records / as_str(decision["body"])).read_text(encoding="utf-8")
    research_body = (records / as_str(research["body"])).read_text(encoding="utf-8")
    assert "| 観点 | 費用・運用 |" in research_body
    assert "| 確かさ | 中 |" in research_body
    # 書き出した資料のコピーは v0.14.0 の手順 3 が削除する
    assert not (records / "release").exists()
    assert _read_version(root) == PLUGIN_VERSION
    # もう一度当てても、ワークスペースが変わらない
    after = snapshot_tree(root)
    again = _migrate(root)
    assert again.error is None, again.text
    assert snapshot_tree(root) == after


def test_normal_when_schema_copy_stale(
    tmp_path: Path, valid_settings: dict[str, object], snapshot_tree: SnapshotTree
) -> None:
    """今のバージョンのワークスペースでは手順を適用せず、プラグインのスキーマと中身が違うスキーマの複製だけを書き直す（正常系）。"""
    # 準備
    root = _create_current_workspace(tmp_path, valid_settings)
    copies = root / RECORD_DIR / "schemas"
    (copies / "docs.schema.json").write_text(
        json.dumps({"type": "object", "required": ["deliverable"]}), encoding="utf-8"
    )
    (copies / "legacy.schema.json").write_text('{"title": "前の版"}\n', encoding="utf-8")
    before = _mtimes(root)
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert (result.data["relation"], result.data["steps"], result.data["backup"]) == (
        "same",
        [],
        None,
    )
    assert result.data["source_files"] == [".mindstella/schemas/docs.schema.json"]
    assert (copies / "docs.schema.json").read_bytes() == (
        PLUGIN_SCHEMA_DIR / "docs.schema.json"
    ).read_bytes()
    assert (copies / "legacy.schema.json").read_text(encoding="utf-8") == '{"title": "前の版"}\n'
    after = _mtimes(root)
    changed = sorted(path for path in after if after[path] != before.get(path))
    assert changed == [".mindstella/schemas/docs.schema.json"]


def test_normal_when_source_config_without_write_dates(
    tmp_path: Path, valid_settings: dict[str, object]
) -> None:
    """今のバージョンのワークスペースの配信の設定の、write_dates を持たない種類の行に write_dates: false を追加する（正常系）。"""
    # 準備
    root = _create_current_workspace(tmp_path, valid_settings)
    config = _build_source_config()
    for row in as_dicts(config["documents"]):
        row.pop("write_dates", None)
        # 利用者が書き込んだ値にあたる
        if row["id"] == "terms":
            row["write_dates"] = True
    path = root / RECORD_DIR / "project-index.yaml"
    write_yaml(path, config)
    before = _mtimes(root)
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert (result.data["relation"], result.data["steps"]) == ("same", [])
    assert result.data["source_files"] == [".mindstella/project-index.yaml"]
    written = as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))
    assert {row["id"]: row["write_dates"] for row in as_dicts(written["documents"])} == {
        "decisions": False,
        "tasks": False,
        "research": False,
        "docs": False,
        "terms": True,
        "notes": False,
        "logs": False,
    }
    for row in as_dicts(written["documents"]):
        row.pop("write_dates")
    for row in as_dicts(config["documents"]):
        row.pop("write_dates", None)
    assert written == config
    after = _mtimes(root)
    changed = sorted(path for path in after if after[path] != before.get(path))
    assert changed == [".mindstella/project-index.yaml"]


# D-1 の変更履歴（HTML の本文の回と Markdown の本文の回）
MARKDOWN_BODY_HISTORY: list[dict[str, object]] = [
    {"seq": 3, "by": "ai", "at": "2026-11-02T00:00:00+00:00", "before": {"body": "docs/D-1.html"}},
    {"seq": 2, "by": "ai", "at": "2026-11-01T00:00:00+00:00", "before": {"body": "docs/D-1.md"}},
]


def test_normal_when_markdown_bodies_renamed(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """v0.14.0 の手順で、docs/ の Markdown の本文を .mark.md へ改名し、項目の body と変更履歴の before.body を書き換える（正常系）。"""
    # 準備
    root = make_workspace(
        make_item(
            "D-1",
            body="docs/D-1.md",
            updated="2026-11-02T00:00:00+00:00",
            history=MARKDOWN_BODY_HISTORY,
        ),
        make_item("A-1", body="docs/A-1.html"),
        bodies={
            "D-1.md": "# 背景\n\n本文\n",
            "A-1.html": "<p>資料</p>\n",
            "X-1.md": "どこからも指されない本文\n",
        },
        legacy_bodies=True,
    )
    records = root / RECORD_DIR
    (records / VERSION_FILE).write_text("v0.13.0\n", encoding="utf-8")
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert [
        (step["version"], step["index"], step["op"], step["destructive"])
        for step in as_dicts(result.data["steps"])
    ] == [
        ("v0.14.0", 1, "call", True),
        ("v0.14.0", 2, "call", True),
        ("v0.14.0", 3, "call", True),
        ("v0.14.0", 4, "call", True),
        ("v0.14.0", 5, "call", True),
        ("v0.14.0", 6, "call", True),
        ("v0.14.0", 7, "call", True),
        ("v0.14.0", 8, "call", True),
        ("v0.14.0", 9, "call", True),
        ("v0.14.0", 10, "call", True),
        ("v0.14.0", 11, "call", True),
        ("v0.14.0", 12, "call", True),
        ("v0.14.0", 13, "call", True),
        ("v0.14.0", 14, "call", True),
        *RULE_STEP_ROWS,
    ]
    decision = _read_decisions(root)[0]
    assert decision["body"] == "../docs/D-1.mark.md"
    assert (root / "docs" / "D-1.mark.md").read_text(encoding="utf-8") == "# 背景\n\n本文\n"
    assert not (root / "docs" / "D-1.md").exists()
    d1_row = as_dict(as_dict(as_dict(cast("object", yaml.safe_load((records / "history.yaml").read_text(encoding="utf-8"))))["items"])["D-1"])
    assert [as_dict(entry["before"])["body"] for entry in as_dicts(d1_row["history"])] == [
        "../docs/D-1.html",
        "../docs/D-1.mark.md",
    ]
    assert [entry["seq"] for entry in as_dicts(d1_row["history"])] == [3, 2]
    assert d1_row["updated"] == "2026-11-02T00:00:00+00:00"
    assert _read_docs(root)[0]["body"] == "../docs/A-1.html"
    assert (root / "docs" / "A-1.html").read_text(encoding="utf-8") == "<p>資料</p>\n"
    assert (root / "docs" / "X-1.mark.md").read_text(
        encoding="utf-8"
    ) == "どこからも指されない本文\n"
    assert not (root / "docs" / "X-1.md").exists()
    assert not (records / "docs").exists()
    # もう一度当てても、ワークスペースが変わらない
    after = snapshot_tree(root)
    again = _migrate(root)
    assert again.error is None, again.text
    assert snapshot_tree(root) == after


def test_normal_when_loc_to_quote(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_draft: MakeDraft,
    make_thread: MakeThread,
    write_comments: WriteComments,
    write_drafts: WriteDrafts,
    write_threads: WriteThreads,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
) -> None:
    """v0.14.0 の手順で、コメント・下書き・スレッドの箇所を選んだ文と前後の文字の形式へ移す（正常系）。"""
    # 準備
    option_b = {"key": "B", "content": "案 B", "cons": "数が多いと長い"}
    root = make_workspace(
        make_item("D-1", options=[option_b]),
        make_item("A-1", body="docs/A-1.md"),
        bodies={"A-1.md": "前の文。\n- **言い換えたい**文\n後ろの文。\n"},
        legacy_bodies=True,
    )
    body_loc = {"kind": "body", "start": 2, "end": 2, "text": "言い換えたい文"}
    write_comments(
        root,
        make_comment("C-1", target="A-1", loc=body_loc),
        make_comment(
            "C-2", target="D-1", loc={"kind": "value", "key": "options[B].cons", "text": "多いと"}
        ),
    )
    write_drafts(root, make_draft(target="A-1", loc=body_loc))
    write_threads(
        root,
        make_thread(
            "TH-1", target="A-1", loc={"kind": "body", "start": 9, "end": 9, "text": "消えた文"}
        ),
    )
    (root / RECORD_DIR / VERSION_FILE).write_text("v0.13.0\n", encoding="utf-8")
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert [
        (step["op"], step["destructive"])
        for step in as_dicts(result.data["steps"])
        if (step["version"], step["index"]) == ("v0.14.0", 9)
    ] == [("call", True)]
    quoted = {
        "kind": "body",
        "quote": "言い換えたい文",
        "prefix": "前の文。",
        "suffix": "後ろの文。",
    }
    comments = _read_items(root, "comments.yaml")
    assert comments[0]["loc"] == quoted
    assert comments[1]["loc"] == {
        "kind": "value",
        "key": "options[B].cons",
        "quote": "多いと",
        "prefix": "数が",
        "suffix": "長い",
    }
    assert _read_items(root, "drafts.yaml")[0]["loc"] == quoted
    assert _read_items(root, "threads.yaml")[0]["loc"] == {
        "kind": "body",
        "quote": "消えた文",
        "prefix": "",
        "suffix": "",
    }
    # ワークスペースの全ての YAML がスキーマに合う
    assert as_dict(call_tool("check", workspace=str(root)).data)["problems"] == []
    # もう一度当てても、ワークスペースが変わらない
    after = snapshot_tree(root)
    again = _migrate(root)
    assert again.error is None, again.text
    assert snapshot_tree(root) == after


def test_error_when_mark_md_exists(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """改名先が既にあるとき、手順が失敗してコピーから戻す（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", body="docs/D-1.md"),
        bodies={"D-1.md": "前の本文\n", "D-1.mark.md": "改名先の本文\n"},
        legacy_bodies=True,
    )
    records = root / RECORD_DIR
    (records / VERSION_FILE).write_text("v0.13.0\n", encoding="utf-8")
    before = snapshot_tree(root)
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error == "StepFailedError"
    assert result.text.startswith("v0.14.0 の手順 2（call）:")
    assert "docs/D-1.mark.md" in result.text
    assert snapshot_tree(root) == before
    assert _read_version(root) == "v0.13.0"


# D-1 の変更履歴（移す前の本文の回）
MOVED_BODY_HISTORY: list[dict[str, object]] = [
    {"seq": 2, "by": "ai", "at": "2026-11-01T00:00:00+00:00", "before": {"body": "docs/D-1.html"}},
]

# A-1 の本文（埋め込むファイルを直下からの相対パスで指す）
EMBEDDING_BODY = '<p>資料</p>\n<video src="../files/clip.mp4"></video>\n'


def _old_source_config() -> dict[str, object]:
    """今のバージョンより前の配信の設定（paths_base を持たず、paths が記録のフォルダからの YAML の名前）を返却する。"""
    config = _build_source_config()
    config.pop("paths_base", None)
    for row in as_dicts(config["documents"]):
        row["paths"] = [f"{row['id']}.yaml"]
    return config


def _make_root_move_workspace(
    make_workspace: MakeWorkspace, make_item: MakeItem, *, with_files: bool = True
) -> Path:
    """本文・埋め込むファイル・release/ と前のバージョンの配信の設定を記録のフォルダに持つ、v0.13.0 のワークスペースを作る。"""
    root = make_workspace(
        make_item(
            "D-1",
            body="docs/D-1.mark.md",
            updated="2026-11-02T00:00:00+00:00",
            history=MOVED_BODY_HISTORY,
        ),
        make_item("A-1", body="docs/A-1.html"),
        raw_files={
            "dev-docs.yaml": yaml.safe_dump(
                _old_source_config(), allow_unicode=True, sort_keys=False
            )
        },
        bodies={"D-1.mark.md": "# 背景\n\n本文\n", "A-1.html": EMBEDDING_BODY},
        legacy_bodies=True,
    )
    records = root / RECORD_DIR
    (records / VERSION_FILE).write_text("v0.13.0\n", encoding="utf-8")
    # 埋め込むファイルを持つワークスペースか
    if with_files:
        (records / "files").mkdir()
        (records / "files" / "clip.mp4").write_bytes(b"\x00\x01clip")
    (records / "release").mkdir()
    (records / "release" / "A-1.mark.md").write_text("書き出した資料\n", encoding="utf-8")
    return root


def test_normal_when_bodies_moved_to_root(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """v0.14.0 の手順で、本文と埋め込むファイルを直下へ移し、body・before.body と配信の設定を書き換えて release/ を削除する（正常系）。"""
    # 準備
    root = _make_root_move_workspace(make_workspace, make_item)
    records = root / RECORD_DIR
    old_config = as_dict(cast("object", yaml.safe_load((records / "dev-docs.yaml").read_text(encoding="utf-8"))))
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert (root / "docs" / "D-1.mark.md").read_text(encoding="utf-8") == "# 背景\n\n本文\n"
    assert (root / "docs" / "A-1.html").read_text(encoding="utf-8") == EMBEDDING_BODY
    assert (root / "files" / "clip.mp4").read_bytes() == b"\x00\x01clip"
    for name in ("docs", "files", "release"):
        assert not (records / name).exists()
    assert _read_decisions(root)[0]["body"] == "../docs/D-1.mark.md"
    assert _read_docs(root)[0]["body"] == "../docs/A-1.html"
    d1_row = as_dict(as_dict(as_dict(cast("object", yaml.safe_load((records / "history.yaml").read_text(encoding="utf-8"))))["items"])["D-1"])
    assert [as_dict(entry["before"])["body"] for entry in as_dicts(d1_row["history"])] == ["../docs/D-1.html"]
    assert [entry["seq"] for entry in as_dicts(d1_row["history"])] == [2]
    assert d1_row["updated"] == "2026-11-02T00:00:00+00:00"
    assert not (records / "dev-docs.yaml").exists()
    written = as_dict(cast("object", yaml.safe_load((records / "project-index.yaml").read_text(encoding="utf-8"))))
    assert written["paths_base"] == ".."
    assert {row["id"]: row["paths"] for row in as_dicts(written["documents"])} == {
        row["id"]: [f".mindstella/{row['id']}.yaml"] for row in as_dicts(old_config["documents"])
    }
    written.pop("paths_base")
    for row in [*as_dicts(written["documents"]), *as_dicts(old_config["documents"])]:
        row.pop("paths")
    assert written == old_config
    # もう一度当てても、ワークスペースが変わらない
    after = snapshot_tree(root)
    again = _migrate(root)
    assert again.error is None, again.text
    assert snapshot_tree(root) == after


@pytest.mark.parametrize(
    ("folder", "file_name", "with_files"),
    [
        pytest.param("docs", "memo.md", True, id="root-docs"),
        pytest.param("files", "memo.png", False, id="root-files-without-records-files"),
    ],
)
def test_error_when_root_docs_exists(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    folder: str,
    file_name: str,
    *,
    with_files: bool,
) -> None:
    """直下に利用者の docs/ か files/ があるとき、手順が失敗してコピーから戻す（異常系）。"""
    # 準備
    root = _make_root_move_workspace(make_workspace, make_item, with_files=with_files)
    (root / folder).mkdir()
    (root / folder / file_name).write_text("利用者のファイル\n", encoding="utf-8")
    before = snapshot_tree(root)
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error == "StepFailedError"
    assert result.text.startswith("v0.14.0 の手順 3（call）:")
    assert f"{folder}/" in result.text
    assert "改名" in result.text
    assert snapshot_tree(root) == before
    assert _read_version(root) == "v0.13.0"


@pytest.mark.parametrize(
    ("display", "expected_display"),
    [
        pytest.param({"network_look": "starlight"}, None, id="display_emptied"),
        pytest.param(
            {"network_look": "glow", "visible_kinds": ["decisions", "tasks"]},
            {"visible_kinds": ["decisions", "tasks"]},
            id="kinds_kept",
        ),
    ],
)
def test_normal_when_network_look_removed(
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    snapshot_tree: SnapshotTree,
    display: dict[str, object],
    expected_display: dict[str, object] | None,
) -> None:
    """v0.14.0 の手順で、config.yaml の display から network_look を削除し、空になった display も削除する（正常系）。"""
    # 準備
    root = make_workspace(settings={**valid_settings, "display": display}, legacy_bodies=True)
    records = root / RECORD_DIR
    (records / VERSION_FILE).write_text("v0.13.0\n", encoding="utf-8")
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    settings = as_dict(cast("object", yaml.safe_load((records / SETTINGS).read_text(encoding="utf-8"))))
    assert {key: value for key, value in settings.items() if key != "display"} == valid_settings
    assert settings.get("display") == expected_display
    v0_14_steps = [step for step in as_dicts(result.data["steps"]) if step["version"] == "v0.14.0"]
    assert (as_dict(v0_14_steps[3])["index"], as_dict(v0_14_steps[3])["op"], as_dict(v0_14_steps[3])["destructive"]) == (
        4,
        "call",
        True,
    )
    assert _read_version(root) == PLUGIN_VERSION
    # もう一度当てても、ワークスペースが変わらない
    after = snapshot_tree(root)
    again = _migrate(root)
    assert again.error is None, again.text
    assert snapshot_tree(root) == after


def test_normal_when_preview_port_removed(
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    snapshot_tree: SnapshotTree,
) -> None:
    """v0.14.0 の手順で、config.yaml からプレビューの配信の設定 preview を削除する（正常系）。"""
    # 準備
    root = make_workspace(
        settings={**valid_settings, "preview": {"port": FIXED_PREVIEW_PORT}}, legacy_bodies=True
    )
    records = root / RECORD_DIR
    (records / VERSION_FILE).write_text("v0.13.0\n", encoding="utf-8")
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    settings = cast("object", yaml.safe_load((records / SETTINGS).read_text(encoding="utf-8")))
    assert settings == valid_settings
    v0_14_steps = [step for step in as_dicts(result.data["steps"]) if step["version"] == "v0.14.0"]
    assert (as_dict(v0_14_steps[4])["index"], as_dict(v0_14_steps[4])["op"], as_dict(v0_14_steps[4])["destructive"]) == (
        5,
        "call",
        True,
    )
    # もう一度当てても、ワークスペースが変わらない
    after = snapshot_tree(root)
    again = _migrate(root)
    assert again.error is None, again.text
    assert snapshot_tree(root) == after


def test_normal_when_confirmed_removed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    valid_settings: dict[str, object],
    snapshot_tree: SnapshotTree,
) -> None:
    """v0.14.0 の手順で、history.yaml の confirmed と config.yaml の confirm_on_comment を削除する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        make_item("D-2"),
        settings={**valid_settings, "confirm_on_comment": False},
        legacy_bodies=True,
    )
    records = root / RECORD_DIR
    (records / VERSION_FILE).write_text("v0.13.0\n", encoding="utf-8")
    history_path = records / "history.yaml"
    rows = as_dict(cast("object", yaml.safe_load(history_path.read_text(encoding="utf-8"))))["items"]
    d1 = {key: as_dict(as_dict(rows)["D-1"])[key] for key in ("created", "updated", "history") if key in as_dict(as_dict(rows)["D-1"])}
    rows = {key: value for key, value in as_dict(rows).items() if key != "D-2"}
    write_yaml(
        history_path,
        {"items": {**rows, "D-1": {**as_dict(rows["D-1"]), "confirmed": True}, "D-2": {"confirmed": True}}},
    )
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    after_rows = as_dict(as_dict(cast("object", yaml.safe_load(history_path.read_text(encoding="utf-8"))))["items"])
    assert "confirmed" not in as_dict(after_rows["D-1"])
    assert {key: as_dict(after_rows["D-1"])[key] for key in d1} == d1
    assert "D-2" not in after_rows
    settings = cast("object", yaml.safe_load((records / SETTINGS).read_text(encoding="utf-8")))
    assert settings == valid_settings
    v0_14_steps = [step for step in as_dicts(result.data["steps"]) if step["version"] == "v0.14.0"]
    assert (as_dict(v0_14_steps[5])["index"], as_dict(v0_14_steps[5])["op"], as_dict(v0_14_steps[5])["destructive"]) == (
        6,
        "call",
        True,
    )
    # もう一度当てても、ワークスペースが変わらない
    after = snapshot_tree(root)
    again = _migrate(root)
    assert again.error is None, again.text
    assert snapshot_tree(root) == after


# v0.14.0 の steps.yaml の rename_source_config の番号（1 始まり）
RENAME_SOURCE_CONFIG_INDEX = 7

# v0.14.0 の steps.yaml の choice_notes_to_threads の番号（1 始まり）
CHOICE_NOTES_TO_THREADS_INDEX = 8

# v0.14.0 の steps.yaml の loc_to_quote の番号（1 始まり）
LOC_TO_QUOTE_INDEX = 9

# v0.14.0 の steps.yaml の rename_type_keys の番号（1 始まり）
RENAME_TYPE_KEYS_INDEX = 10

# v0.14.0 の steps.yaml の removed_kinds_to_plural の番号（1 始まり）
REMOVED_KINDS_TO_PLURAL_INDEX = 11

# v0.14.0 の steps.yaml の reset_unsupported_mdmark_version の番号（1 始まり）
RESET_UNSUPPORTED_MDMARK_VERSION_INDEX = 12

# v0.14.0 の steps.yaml の remove_transcription_action の番号（1 始まり）
REMOVE_TRANSCRIPTION_ACTION_INDEX = 13

# v0.14.0 の steps.yaml の raise_mdmark_version_with_fill の番号（1 始まり）
RAISE_MDMARK_VERSION_WITH_FILL_INDEX = 14

# v0.14.0 の steps.yaml の、向け先の値を workspace-rule へ書き換える 4 つの手順のうち、最初の番号（1 始まり）
RULE_STEPS_INDEX = 15

# v0.14.0 の steps.yaml の move_workspace_rule_to_local の番号（1 始まり）
MOVE_WORKSPACE_RULE_TO_LOCAL_INDEX = 19

# v0.14.0 の steps.yaml の 15〜24 件目（ルールの向け先の値とファイルの移し替え）の、バージョン・番号・操作・破壊的か
RULE_STEP_ROWS = (
    ("v0.14.0", 15, "map_values", False),
    ("v0.14.0", 16, "map_values", False),
    ("v0.14.0", 17, "map_values", False),
    ("v0.14.0", 18, "map_values", False),
    ("v0.14.0", 19, "call", True),
    ("v0.14.0", 20, "map_values", False),
    ("v0.14.0", 21, "map_values", False),
    ("v0.14.0", 22, "map_values", False),
    ("v0.14.0", 23, "map_values", False),
    ("v0.14.0", 24, "call", False),
)

# 上の手順の、バージョン・番号・操作
RULE_STEPS = tuple(row[:3] for row in RULE_STEP_ROWS)


def _make_renamed_config_workspace(tmp_path: Path, valid_settings: dict[str, object]) -> Path:
    """配信の設定を旧名 `dev-docs.yaml` で持ち、v0.14.0 の手順を 6 つ当て終えたワークスペースを作る。"""
    root = _create_current_workspace(tmp_path, valid_settings)
    records = root / RECORD_DIR
    write_yaml(records / "dev-docs.yaml", _build_source_config())
    # 後から同じバージョンに追加した手順（7 つ目の rename_source_config）だけが残る
    (records / VERSION_FILE).write_text(f"{PLUGIN_VERSION}\n6\n", encoding="utf-8")
    return root


def test_normal_when_source_config_renamed(
    tmp_path: Path, valid_settings: dict[str, object], snapshot_tree: SnapshotTree
) -> None:
    """v0.14.0 の手順 rename_source_config で、配信の設定を中身を変えずに project-index.yaml へ改名する（正常系）。"""
    # 準備
    root = _make_renamed_config_workspace(tmp_path, valid_settings)
    records = root / RECORD_DIR
    before_config = (records / "dev-docs.yaml").read_bytes()
    before = snapshot_tree(root)
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    # v0.14.0 の 7 つ目の手順（rename_source_config）と、その後に並ぶ 8〜24 個目の手順を当てる
    assert [(step["version"], step["index"], step["op"]) for step in as_dicts(result.data["steps"])] == [
        (PLUGIN_VERSION, RENAME_SOURCE_CONFIG_INDEX, "call"),
        (PLUGIN_VERSION, CHOICE_NOTES_TO_THREADS_INDEX, "call"),
        (PLUGIN_VERSION, LOC_TO_QUOTE_INDEX, "call"),
        (PLUGIN_VERSION, RENAME_TYPE_KEYS_INDEX, "call"),
        (PLUGIN_VERSION, REMOVED_KINDS_TO_PLURAL_INDEX, "call"),
        (PLUGIN_VERSION, RESET_UNSUPPORTED_MDMARK_VERSION_INDEX, "call"),
        (PLUGIN_VERSION, REMOVE_TRANSCRIPTION_ACTION_INDEX, "call"),
        (PLUGIN_VERSION, RAISE_MDMARK_VERSION_WITH_FILL_INDEX, "call"),
        *RULE_STEPS,
    ]
    assert (records / "project-index.yaml").read_bytes() == before_config
    assert not (records / "dev-docs.yaml").exists()
    after = snapshot_tree(root)
    unchanged = {
        path: content
        for path, content in before.items()
        if not path.endswith((VERSION_FILE, "dev-docs.yaml"))
    }
    assert {path: after[path] for path in unchanged} == unchanged


def test_error_when_both_source_configs_exist(
    tmp_path: Path, valid_settings: dict[str, object], snapshot_tree: SnapshotTree
) -> None:
    """旧名と新しい名前の配信の設定が両方あると、どちらも改名せずに StepFailedError で終わる（異常系）。"""
    # 準備
    root = _make_renamed_config_workspace(tmp_path, valid_settings)
    write_yaml(root / RECORD_DIR / "project-index.yaml", _build_source_config())
    before = snapshot_tree(root)
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error == "StepFailedError"
    assert "dev-docs.yaml" in result.text
    assert "project-index.yaml" in result.text
    assert snapshot_tree(root) == before


def test_normal_when_choice_notes_moved_to_threads(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """v0.14.0 の手順 choice_notes_to_threads で、送信済みの一言をスレッドの書き込みに、レビュー中の一言を新規スレッドの書き込みに移す（正常系）。"""
    # 準備
    options = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]
    noted_at = "2026-11-27T09:00:00+00:00"
    chosen_at = "2026-11-27T10:00:00+00:00"
    pending_at = "2026-11-28T09:00:00+00:00"
    root = make_workspace(
        make_item(
            "D-1",
            options=options,
            user_choice={"key": "B", "note": "費用を優先する", "at": noted_at},
        ),
        make_item("D-2", options=options, user_choice={"key": "A", "at": chosen_at}),
        make_item("D-3", options=options),
    )
    write_threads(root, make_thread("TH-1"))
    records = root / RECORD_DIR
    write_yaml(
        records / "comments.yaml",
        {
            "seq": 1,
            "items": [
                {
                    "id": "C-1",
                    "target": "D-3",
                    "choice": {"key": "A"},
                    "body": "後で決める",
                    "created": pending_at,
                }
            ],
        },
    )
    # v0.14.0 の手順を 7 つ当て終えた状態にする
    (records / VERSION_FILE).write_text(
        f"{PLUGIN_VERSION}\n{CHOICE_NOTES_TO_THREADS_INDEX - 1}\n", encoding="utf-8"
    )
    before = {item["id"]: item for item in _read_decisions(root)}
    history_before = (records / "history.yaml").read_bytes()
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert [(step["version"], step["index"], step["op"]) for step in as_dicts(result.data["steps"])] == [
        (PLUGIN_VERSION, CHOICE_NOTES_TO_THREADS_INDEX, "call"),
        (PLUGIN_VERSION, LOC_TO_QUOTE_INDEX, "call"),
        (PLUGIN_VERSION, RENAME_TYPE_KEYS_INDEX, "call"),
        (PLUGIN_VERSION, REMOVED_KINDS_TO_PLURAL_INDEX, "call"),
        (PLUGIN_VERSION, RESET_UNSUPPORTED_MDMARK_VERSION_INDEX, "call"),
        (PLUGIN_VERSION, REMOVE_TRANSCRIPTION_ACTION_INDEX, "call"),
        (PLUGIN_VERSION, RAISE_MDMARK_VERSION_WITH_FILL_INDEX, "call"),
        *RULE_STEPS,
    ]
    decisions = {item["id"]: item for item in _read_decisions(root)}
    assert decisions["D-1"]["user_choice"] == {"key": "B", "at": noted_at}
    assert decisions["D-2"]["user_choice"] == before["D-2"]["user_choice"]
    # 更新の日時と変更履歴を持つ history.yaml は書き換えない
    assert (records / "history.yaml").read_bytes() == history_before
    threads = _read_items(root, "threads.yaml")
    assert [thread["id"] for thread in threads] == ["TH-1", "TH-2"]
    moved = threads[1]
    assert (moved["target"], moved["status"]) == ("D-1", "open")
    assert moved["posts"] == [
        {
            "id": "TH-2-1",
            "author": "user",
            "body": "費用を優先する",
            "created": noted_at,
            "read": False,
            "taken": None,
            "seen": True,
        }
    ]
    assert [thread for thread in threads if thread.get("target") == "D-2"] == []
    comments = as_dict(cast("object", yaml.safe_load((records / "comments.yaml").read_text(encoding="utf-8"))))
    assert comments["items"] == [
        {"id": "C-1", "target": "D-3", "choice": {"key": "A"}, "created": pending_at},
        {"id": "C-2", "target": "D-3", "body": "後で決める", "created": pending_at},
    ]
    assert call_tool("check", workspace=str(root)).data == {
        "ok": True,
        "problems": [],
        "warnings": [],
    }


def _renamed_key(item: dict[str, object], old: str, new: str) -> dict[str, object]:
    """キー old を同じ位置で new にした項目を返却する。"""
    return {(old if key == new else key): value for key, value in item.items()}


def test_normal_when_type_keys_renamed(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool
) -> None:
    """v0.14.0 の手順 rename_type_keys で、タスク・資料の項目と変更履歴・保存待ちの編集のキー kind を改名する（正常系）。"""
    # 準備
    changed_at = "2026-11-01T00:00:00+00:00"
    task = make_item(
        "T-1",
        task_type="作業",
        history=[{"seq": 1, "at": changed_at, "by": "ai", "before": {"task_type": "調査"}}],
    )
    root = make_workspace(
        _renamed_key(task, "kind", "task_type"),
        _renamed_key(make_item("A-1", doc_type="図"), "kind", "doc_type"),
        bodies={"A-1.mark.md": "# A-1\n"},
    )
    records = root / RECORD_DIR
    history_path = records / "history.yaml"
    history = as_dict(cast("object", yaml.safe_load(history_path.read_text(encoding="utf-8"))))
    as_dict(as_list(as_dict(as_dict(history["items"])["T-1"])["history"])[0])["before"] = {"kind": "調査"}
    write_yaml(history_path, history)
    write_yaml(
        records / "edits.yaml",
        {
            "seq": 1,
            "new_seq": 0,
            "items": [
                {
                    "id": "E-1",
                    "target": "T-1",
                    "op": "set",
                    "key": "kind",
                    "value": "検証",
                    "created": changed_at,
                }
            ],
        },
    )
    # v0.14.0 の手順を 9 つ当て終えた状態にする
    (records / VERSION_FILE).write_text(
        f"{PLUGIN_VERSION}\n{RENAME_TYPE_KEYS_INDEX - 1}\n", encoding="utf-8"
    )
    updated_before = {item_id: as_dict(row)["updated"] for item_id, row in as_dict(history["items"]).items()}
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert [
        (step["version"], step["index"], step["op"], step["destructive"])
        for step in as_dicts(result.data["steps"])
    ] == [
        (PLUGIN_VERSION, RENAME_TYPE_KEYS_INDEX, "call", True),
        (PLUGIN_VERSION, REMOVED_KINDS_TO_PLURAL_INDEX, "call", True),
        (PLUGIN_VERSION, RESET_UNSUPPORTED_MDMARK_VERSION_INDEX, "call", True),
        (PLUGIN_VERSION, REMOVE_TRANSCRIPTION_ACTION_INDEX, "call", True),
        (PLUGIN_VERSION, RAISE_MDMARK_VERSION_WITH_FILL_INDEX, "call", True),
        *RULE_STEP_ROWS,
    ]
    [saved_task] = _read_items(root, "tasks.yaml")
    [saved_doc] = _read_docs(root)
    assert (saved_task["task_type"], "kind" in saved_task) == ("作業", False)
    assert (saved_doc["doc_type"], "kind" in saved_doc) == ("図", False)
    saved_history = as_dict(as_dict(cast("object", yaml.safe_load(history_path.read_text(encoding="utf-8"))))["items"])
    assert as_dict(as_list(as_dict(saved_history["T-1"])["history"])[0])["before"] == {"task_type": "調査"}
    edits = as_dicts(as_dict(cast("object", yaml.safe_load((records / "edits.yaml").read_text(encoding="utf-8"))))["items"])
    assert [(edit["target"], edit["key"]) for edit in edits] == [("T-1", "task_type")]
    assert {item_id: as_dict(row)["updated"] for item_id, row in saved_history.items()} == updated_before
    assert call_tool("check", workspace=str(root)).data == {
        "ok": True,
        "problems": [],
        "warnings": [],
    }


def test_normal_when_removed_kinds_plural(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool
) -> None:
    """v0.14.0 の手順 removed_kinds_to_plural で、changes.yaml の削除した項目の種類を複数形にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    records = root / RECORD_DIR
    removed_at = "2026-11-01T00:00:00+00:00"
    write_yaml(
        records / "changes.yaml",
        {
            "last_seq": 3,
            "sets": [
                {
                    "id": "V-1",
                    "at": removed_at,
                    "summary": "重複を消す",
                    "until_seq": 2,
                    "added": [],
                    "changed": [],
                    "removed": [
                        {
                            "id": "D-3",
                            "kind": "decision",
                            "title": "D-3の題",
                            "seq": 1,
                            "added_seq": 0,
                        },
                        {
                            "id": "R-1",
                            "kind": "research",
                            "title": "R-1の題",
                            "seq": 2,
                            "added_seq": 0,
                        },
                    ],
                }
            ],
            "pending": {
                "added": [],
                "changed": [],
                "removed": [
                    {"id": "N-2", "kind": "note", "title": "N-2の題", "seq": 3, "added_seq": 0}
                ],
            },
        },
    )
    # v0.14.0 の手順を 10 個当て終えた状態にする
    (records / VERSION_FILE).write_text(
        f"{PLUGIN_VERSION}\n{REMOVED_KINDS_TO_PLURAL_INDEX - 1}\n", encoding="utf-8"
    )
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert [
        (step["version"], step["index"], step["op"], step["destructive"])
        for step in as_dicts(result.data["steps"])
    ] == [
        (PLUGIN_VERSION, REMOVED_KINDS_TO_PLURAL_INDEX, "call", True),
        (PLUGIN_VERSION, RESET_UNSUPPORTED_MDMARK_VERSION_INDEX, "call", True),
        (PLUGIN_VERSION, REMOVE_TRANSCRIPTION_ACTION_INDEX, "call", True),
        (PLUGIN_VERSION, RAISE_MDMARK_VERSION_WITH_FILL_INDEX, "call", True),
        *RULE_STEP_ROWS,
    ]
    changes = as_dict(cast("object", yaml.safe_load((records / "changes.yaml").read_text(encoding="utf-8"))))
    removed = [*as_dicts(as_dict(changes["pending"])["removed"]), *as_dicts(as_dicts(changes["sets"])[0]["removed"])]
    assert [(row["id"], row["kind"]) for row in removed] == [
        ("N-2", "notes"),
        ("D-3", "decisions"),
        ("R-1", "research"),
    ]
    assert call_tool("check", workspace=str(root)).data == {
        "ok": True,
        "problems": [],
        "warnings": [],
    }


def _make_outside_records_workspace(make_workspace: MakeWorkspace, make_item: MakeItem) -> Path:
    """v0.14.0 の手順を 11 個当て終え、files/ と記録でないフォルダ poc/（10 個のファイル）を持つ、git の外のワークスペースを作る。"""
    root = make_workspace(make_item("D-1"))
    (root / "files").mkdir()
    (root / "files" / "clip.mp4").write_bytes(b"\x00\x01\x02")
    (root / "poc").mkdir()
    for number in range(10):
        (root / "poc" / f"note-{number}.txt").write_text(f"{number}\n", encoding="utf-8")
    (root / RECORD_DIR / VERSION_FILE).write_text(
        f"{PLUGIN_VERSION}\n{RESET_UNSUPPORTED_MDMARK_VERSION_INDEX - 1}\n", encoding="utf-8"
    )
    return root


def _outside_records(root: Path, snapshot_tree: SnapshotTree) -> dict[str, object]:
    """files/・poc/ の中身と更新日時を返却する。"""
    return {
        name: (snapshot_tree(root / name), _mtimes(root / name)) for name in ("files", "poc")
    }


def test_normal_when_backup_limited_to_records(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """git の外のワークスペースは、.mindstella/ と docs/ のみを隣のフォルダへ複製する（正常系）。"""
    # 準備
    root = _make_outside_records_workspace(make_workspace, make_item)
    outside_before = _outside_records(root, snapshot_tree)
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    backup = as_dict(result.data["backup"])
    copied = Path(as_str(backup["ref"]))
    assert backup["kind"] == "copy"
    assert sorted(path.name for path in copied.iterdir()) == [".mindstella", "docs"]
    assert _outside_records(root, snapshot_tree) == outside_before
    assert _read_version(root) == PLUGIN_VERSION


def test_error_when_backup_limited_step_fails(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """git の外のワークスペースの手順が失敗すると、複製した範囲のみを戻し、files/ と poc/ を削除しない（異常系）。"""
    # 準備
    root = _make_outside_records_workspace(make_workspace, make_item)
    (root / RECORD_DIR / SETTINGS).write_text(BROKEN_SETTINGS, encoding="utf-8")
    records_before = {name: snapshot_tree(root / name) for name in (RECORD_DIR, "docs")}
    outside_before = _outside_records(root, snapshot_tree)
    # 実行
    result = _migrate(root)
    # 検証
    assert result.error == "StepFailedError"
    assert result.text.startswith(f"{PLUGIN_VERSION} の手順 {RESET_UNSUPPORTED_MDMARK_VERSION_INDEX}（call）: ")
    assert SETTINGS in result.text
    assert {name: snapshot_tree(root / name) for name in (RECORD_DIR, "docs")} == records_before
    assert _outside_records(root, snapshot_tree) == outside_before


def test_normal_when_unsupported_mdmark_tag_reset(
    make_workspace: MakeWorkspace, make_item: MakeItem, valid_settings: dict[str, object]
) -> None:
    """v0.14.0 の手順で、v0.15.0 以前の mdmark のタグを latest へ書き換え、書き換える前のタグを not_carried に返却する（正常系）。"""
    # 準備
    mdmark_map = {"kinds": {"llm": {"label": "LLM"}}}
    root = make_workspace(make_item("D-1"), settings={**valid_settings, "mdmark": {"version": "v0.15.0", "map": mdmark_map}})
    records = root / RECORD_DIR
    (records / VERSION_FILE).write_text(
        f"v0.14.0\n{RESET_UNSUPPORTED_MDMARK_VERSION_INDEX - 1}\n", encoding="utf-8"
    )
    before = as_dict(cast("object", yaml.safe_load((records / SETTINGS).read_text(encoding="utf-8"))))
    # 実行
    result = _migrate(root, "v0.14.0")
    again = _migrate(root, "v0.14.0")
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert [
        (step["version"], step["index"], step["op"])
        for step in as_dicts(result.data["steps"])
    ] == [
        ("v0.14.0", RESET_UNSUPPORTED_MDMARK_VERSION_INDEX, "call"),
        ("v0.14.0", REMOVE_TRANSCRIPTION_ACTION_INDEX, "call"),
        ("v0.14.0", RAISE_MDMARK_VERSION_WITH_FILL_INDEX, "call"),
        *RULE_STEPS,
    ]
    after = as_dict(cast("object", yaml.safe_load((records / SETTINGS).read_text(encoding="utf-8"))))
    assert after["mdmark"] == {"version": "latest", "map": mdmark_map}
    assert {key: value for key, value in after.items() if key != "mdmark"} == {
        key: value for key, value in before.items() if key != "mdmark"
    }
    assert result.data["not_carried"] == [{"item": "config.yaml", "key": "mdmark.version", "value": "v0.15.0"}]
    assert again.error is None, again.text
    assert again.data is not None
    assert again.data["not_carried"] == []
    assert as_dict(cast("object", yaml.safe_load((records / SETTINGS).read_text(encoding="utf-8")))) == after


def test_normal_when_mdmark_tag_without_fill_raised(
    make_workspace: MakeWorkspace, make_item: MakeItem, valid_settings: dict[str, object]
) -> None:
    """v0.14.0 の手順で、v0.16.0 の mdmark のタグを v0.17.0 へ書き換え、書き換える前のタグを not_carried に返却する（正常系）。"""
    # 準備
    mdmark_map = {"kinds": {"llm": {"label": "LLM"}}}
    root = make_workspace(make_item("D-1"), settings={**valid_settings, "mdmark": {"version": "v0.16.0", "map": mdmark_map}})
    (root / RECORD_DIR / VERSION_FILE).write_text(
        f"v0.14.0\n{RAISE_MDMARK_VERSION_WITH_FILL_INDEX - 1}\n", encoding="utf-8"
    )
    before = _read_record(root, SETTINGS)
    # 実行
    result = _migrate(root, "v0.14.0")
    after = _read_record(root, SETTINGS)
    again = _migrate(root, "v0.14.0")
    # 検証
    assert result.error is None, result.text
    assert result.data is not None
    assert [
        (step["version"], step["index"], step["op"], step["destructive"])
        for step in as_dicts(result.data["steps"])
    ] == [
        ("v0.14.0", RAISE_MDMARK_VERSION_WITH_FILL_INDEX, "call", True),
        *RULE_STEP_ROWS,
    ]
    assert after == {**before, "mdmark": {"version": "v0.17.0", "map": mdmark_map}}
    assert result.data["not_carried"] == [{"item": "config.yaml", "key": "mdmark.version", "value": "v0.16.0"}]
    # 検証（もう一度当てても変わらない）
    assert again.error is None, again.text
    assert again.data is not None
    assert again.data["not_carried"] == []
    assert _read_record(root, SETTINGS) == after


# 題名を変える設定の編集の後の値
EDITED_SUMMARY = "音声入力の見直し"


def _make_transcription_workspace(
    make_workspace: MakeWorkspace, name: str, settings: dict[str, object], transcription: dict[str, object]
) -> Path:
    """config.yaml の transcription を差し替え、v0.14.0 の手順を 12 個当て終えたワークスペースを作る。"""
    root = make_workspace(name=name, settings={**settings, "transcription": transcription})
    (root / RECORD_DIR / VERSION_FILE).write_text(
        f"{PLUGIN_VERSION}\n{REMOVE_TRANSCRIPTION_ACTION_INDEX - 1}\n", encoding="utf-8"
    )
    return root


def _read_record(root: Path, file_name: str) -> dict[str, object]:
    """記録のフォルダの YAML を 1 つ読み込む。"""
    return as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / file_name).read_text(encoding="utf-8"))))


def _assert_transcription_action_step(result: MigrateResult) -> None:
    """当てた手順が、v0.14.0 の 13〜24 件目の 12 件であることを確認する。"""
    assert result.error is None, result.text
    assert result.data is not None
    assert [
        (step["version"], step["index"], step["op"], step["destructive"])
        for step in as_dicts(result.data["steps"])
    ] == [
        ("v0.14.0", REMOVE_TRANSCRIPTION_ACTION_INDEX, "call", True),
        ("v0.14.0", RAISE_MDMARK_VERSION_WITH_FILL_INDEX, "call", True),
        *RULE_STEP_ROWS,
    ]


def test_normal_when_transcription_action_removed(
    make_workspace: MakeWorkspace,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    valid_settings: dict[str, object],
    serve_preview: Callable[[Path], str],
    snapshot_tree: SnapshotTree,
) -> None:
    """v0.14.0 の手順 remove_transcription_action で、設定と保存待ちの編集から transcription.action を削除する（正常系）。"""
    # 準備（A: プリセットを持たない。B: プリセットを持つ）
    only_action = _make_transcription_workspace(make_workspace, "only-action", valid_settings, {"action": "send"})
    write_edits(
        only_action,
        make_edit("E-1", op="setting", target="settings", key="transcription", value={"action": "insert"}, before={"action": "send"}, base=None),
        make_edit("E-2", op="setting", target="settings", key="summary", value=EDITED_SUMMARY, before=valid_settings["summary"], base=None),
    )
    with_preset = _make_transcription_workspace(make_workspace, "with-preset", valid_settings, {"action": "insert", "preset": "開発"})
    write_edits(
        with_preset,
        make_edit(
            "E-1",
            op="setting",
            target="settings",
            key="transcription",
            value={"action": "insert", "preset": "一般"},
            before={"action": "insert", "preset": "開発"},
            base=None,
        ),
    )
    settings_before = _read_record(only_action, SETTINGS)
    # 実行
    only_action_result = _migrate(only_action)
    with_preset_result = _migrate(with_preset)
    # 検証（当てた手順）
    _assert_transcription_action_step(only_action_result)
    _assert_transcription_action_step(with_preset_result)
    # 検証（A は transcription と、挙動だけを変える編集を削除し、ほかを残す）
    assert _read_record(only_action, SETTINGS) == {
        key: value for key, value in settings_before.items() if key != "transcription"
    }
    kept = _read_record(only_action, "edits.yaml")
    assert [(edit["id"], edit["key"], edit["value"]) for edit in as_dicts(kept["items"])] == [("E-2", "summary", EDITED_SUMMARY)]
    assert kept["seq"] == 2
    # 検証（B はプリセットを残す）
    assert _read_record(with_preset, SETTINGS)["transcription"] == {"preset": "開発"}
    [edit] = as_dicts(_read_record(with_preset, "edits.yaml")["items"])
    assert (edit["value"], edit["before"]) == ({"preset": "一般"}, {"preset": "開発"})
    # 実行（もう一度当てる）
    migrated = (snapshot_tree(only_action), snapshot_tree(with_preset))
    again = (_migrate(only_action), _migrate(with_preset))
    # 検証（どちらのワークスペースも変わらない）
    assert [result.error for result in again] == [None, None]
    assert (snapshot_tree(only_action), snapshot_tree(with_preset)) == migrated
    # 実行（B の保存待ちの編集をまとめて保存する）
    saved = post_json(serve_preview(with_preset), "/api/edits/save", {})
    # 検証
    assert saved.status == 200, saved.text
    assert _read_record(with_preset, SETTINGS)["transcription"] == {"preset": "一般"}


def _step_rows(result: MigrateResult) -> list[tuple[object, ...]]:
    """当てた手順の、バージョン・番号・操作・破壊的かを返却する。"""
    assert result.error is None, result.text
    assert result.data is not None
    return [
        (step["version"], step["index"], step["op"], step["destructive"])
        for step in as_dicts(result.data["steps"])
    ]


def _without_targets(record: dict[str, object]) -> dict[str, object]:
    """記録の YAML から、項目の target を除いた内容を返却する。"""
    items = [{key: value for key, value in item.items() if key != "target"} for item in as_dicts(record["items"])]
    return {**record, "items": items}


def _set_applied_steps(root: Path, count: int) -> None:
    """バージョンのファイルを、v0.14.0 の手順を count 個当て終えた状態にする。"""
    (root / RECORD_DIR / VERSION_FILE).write_text(f"v0.14.0\n{count}\n", encoding="utf-8")


def _kept_files(result: MigrateResult) -> list[dict[str, object]]:
    """移し替えの結果の、変えずに残したファイルの報告を返却する。"""
    assert result.error is None, result.text
    assert result.data is not None
    return as_dicts(result.data["kept_files"])


@pytest.mark.parametrize(
    ("applied", "old_target"),
    [pytest.param(14, "local-rule", id="local-rule"), pytest.param(18, "workspace-rule", id="workspace-rule")],
)
def test_normal_when_rule_target_renamed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_draft: MakeDraft,
    make_edit: MakeEdit,
    make_thread: MakeThread,
    write_comments: WriteComments,
    write_drafts: WriteDrafts,
    write_edits: WriteEdits,
    write_threads: WriteThreads,
    snapshot_tree: SnapshotTree,
    applied: int,
    old_target: str,
) -> None:
    """v0.14.0 の手順の map_values で、コメント・下書き・保存待ちの編集・スレッドの target の local-rule と workspace-rule を、どちらも local-rule にする（正常系）。"""
    # 準備（A: 4 つのファイルに、前の値の 1 件と D-1 の 1 件を持つ。B: 4 つのファイルを持たない）
    with_records = make_workspace(make_item("D-1"), name="with-records")
    write_comments(with_records, make_comment("C-1", target=old_target), make_comment("C-2"))
    write_drafts(with_records, make_draft(target=old_target), make_draft())
    write_edits(
        with_records,
        make_edit("E-1", target=old_target, key="body", value="# 新しい本文\n", before="# ローカルルール\n", base=None),
        make_edit("E-2"),
    )
    write_threads(with_records, make_thread("TH-1", target=old_target), make_thread("TH-2", target="D-1"))
    without_records = make_workspace(make_item("D-1"), name="without-records")
    _set_applied_steps(with_records, applied)
    _set_applied_steps(without_records, applied)
    names = ("comments.yaml", "drafts.yaml", "edits.yaml", "threads.yaml")
    before = {name: _read_record(with_records, name) for name in names}
    # 実行
    results = (_migrate(with_records, "v0.14.0"), _migrate(without_records, "v0.14.0"))
    # 検証（当てた手順）
    expected_steps = [row for row in RULE_STEP_ROWS if row[1] > applied]
    assert [_step_rows(result) for result in results] == [expected_steps, expected_steps]
    assert [_kept_files(result) for result in results] == [[], []]
    # 検証（A は前の値の target だけが変わり、D-1 の target とほかのキーは変わらない）
    after = {name: _read_record(with_records, name) for name in names}
    assert {name: [item["target"] for item in as_dicts(after[name]["items"])] for name in names} == {
        "comments.yaml": ["local-rule", "D-1"],
        "drafts.yaml": ["local-rule", "D-1"],
        "edits.yaml": ["local-rule", "D-1"],
        "threads.yaml": ["local-rule", "D-1"],
    }
    assert {name: _without_targets(after[name]) for name in names} == {
        name: _without_targets(before[name]) for name in names
    }
    # 検証（B に 4 つのファイルを作らない）
    assert [name for name in names if (without_records / RECORD_DIR / name).exists()] == []
    # 実行（もう一度当てる）
    migrated = (snapshot_tree(with_records), snapshot_tree(without_records))
    again = (_migrate(with_records, "v0.14.0"), _migrate(without_records, "v0.14.0"))
    # 検証（どちらのワークスペースも変わらない）
    assert [result.error for result in again] == [None, None]
    assert (snapshot_tree(with_records), snapshot_tree(without_records)) == migrated


def _backed_up_file(root: Path, backup: dict[str, object], name: str) -> bytes:
    """移し替えの前に取ったコピー（git のコミットか複製）から、ワークスペースの直下のファイルの中身を返却する。"""
    ref = as_str(backup["ref"])
    if backup["kind"] == "git":
        completed = subprocess.run(["git", "show", f"{ref}:./{name}"], cwd=root, capture_output=True, check=True)
        return completed.stdout
    [copied] = Path(ref).rglob(name)
    return copied.read_bytes()


def _commit_all(root: Path) -> None:
    """ワークスペースを git の作業ツリーにして、全てのファイルをコミットする。"""
    _init_git(root)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "最初")


def _leave_outside_git(_root: Path) -> None:
    """ワークスペースを git の外のままにする。"""


@pytest.mark.parametrize(
    ("prepare", "backup_kind"),
    [pytest.param(_commit_all, "git", id="git"), pytest.param(_leave_outside_git, "copy", id="copy")],
)
@pytest.mark.parametrize(
    "body",
    [
        pytest.param(
            "# ワークスペースルール\r\n\r\n| 対象 | 決まり | 出典 |\r\n| --- | --- | --- |\r\n| 図 | 左から右へ描く | S-1 |\r\n",
            id="workspace-rule-heading",
        ),
        pytest.param(
            "@~/rules/home.md\r\n\r\n# ローカルルール\r\n\r\n| 対象 | 決まり | 出典 |\r\n| --- | --- | --- |\r\n",
            id="local-rule-heading-after-import",
        ),
        pytest.param("@/rules/shared.md\r\n@~/rules/home.md\r\n", id="imports-only"),
    ],
)
def test_normal_when_claude_md_moved_to_local_rule(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    body: str,
    prepare: Callable[[Path], None],
    backup_kind: str,
) -> None:
    """MindStella の決まりのファイルの CLAUDE.md を、中身を変えずに CLAUDE.local.md へ改名する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    _set_applied_steps(root, MOVE_WORKSPACE_RULE_TO_LOCAL_INDEX - 1)
    content = body.encode("utf-8")
    (root / WORKSPACE_RULE_FILE).write_bytes(content)
    prepare(root)
    # 実行
    result = _migrate(root, "v0.14.0")
    moved = (root / LOCAL_RULE_FILE).read_bytes()
    again = _migrate(root, "v0.14.0")
    # 検証
    assert _kept_files(result) == []
    assert _step_rows(result)[0] == ("v0.14.0", MOVE_WORKSPACE_RULE_TO_LOCAL_INDEX, "call", True)
    assert moved == content
    assert not (root / WORKSPACE_RULE_FILE).exists()
    assert result.data is not None
    backup = as_dict(result.data["backup"])
    assert backup["kind"] == backup_kind
    assert _backed_up_file(root, backup, WORKSPACE_RULE_FILE) == content
    assert again.error is None, again.text
    assert (root / LOCAL_RULE_FILE).read_bytes() == content


# MindStella の決まりのファイルの中身
RULE_FILE_BODY = "# ワークスペースルール\n\n| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n"


def _place_description(root: Path, _outside: Path) -> None:
    """CLAUDE.md をリポジトリの説明にする。"""
    (root / WORKSPACE_RULE_FILE).write_text("# 家計簿アプリ\n\n支出を記録する。\n", encoding="utf-8")


def _place_description_with_heading(root: Path, _outside: Path) -> None:
    """CLAUDE.md を、説明の後ろに決まりの見出しを持つファイルにする。"""
    (root / WORKSPACE_RULE_FILE).write_text(f"# 家計簿アプリ\n\n{RULE_FILE_BODY}", encoding="utf-8")


def _place_not_utf8(root: Path, _outside: Path) -> None:
    """CLAUDE.md を UTF-8 でない中身にする。"""
    (root / WORKSPACE_RULE_FILE).write_bytes(b"\xff\xfe\x00broken")


def _place_other_link(root: Path, outside: Path) -> None:
    """CLAUDE.md を、決まりの見出しで始まるほかのファイルを指すリンクにする。"""
    (outside / "rules.md").write_text(RULE_FILE_BODY, encoding="utf-8")
    (root / WORKSPACE_RULE_FILE).symlink_to(outside / "rules.md")


def _place_both(root: Path, _outside: Path) -> None:
    """決まりのファイルの CLAUDE.md と CLAUDE.local.md の両方を配置する。"""
    (root / WORKSPACE_RULE_FILE).write_text(RULE_FILE_BODY, encoding="utf-8")
    (root / LOCAL_RULE_FILE).write_text("# ローカルルール\n", encoding="utf-8")


def _place_original_link(root: Path, outside: Path) -> None:
    """CLAUDE.md を原本を指すリンクにする。"""
    link_original(root, outside)


def _rule_file_states(root: Path, outside: Path) -> list[object]:
    """2 つのルールのファイルの有無・リンクの向き先・中身と、リンクの向き先のフォルダの中身を返却する。"""
    paths = [root / WORKSPACE_RULE_FILE, root / LOCAL_RULE_FILE]
    links = [str(path.readlink()) if path.is_symlink() else None for path in paths]
    bodies = [path.read_bytes() if path.exists() else None for path in paths]
    outside_bodies = {str(path): path.read_bytes() for path in sorted(outside.rglob("*")) if path.is_file()}
    return [links, bodies, outside_bodies]


@pytest.mark.parametrize(
    ("place", "reasons"),
    [
        pytest.param(_place_description, ["決まりのファイルでないため"], id="description"),
        pytest.param(_place_description_with_heading, ["決まりのファイルでないため"], id="heading-after-description"),
        pytest.param(_place_not_utf8, ["参照できないため"], id="not-utf8"),
        pytest.param(_place_other_link, ["ほかのファイルを指すリンクのため"], id="other-link"),
        pytest.param(_place_both, ["CLAUDE.local.md が既にあるため"], id="both"),
        pytest.param(_place_original_link, [], id="original-link"),
    ],
)
def test_normal_when_claude_md_kept(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    place: Callable[[Path, Path], None],
    reasons: list[str],
) -> None:
    """決まりのファイルでない CLAUDE.md・リンク・CLAUDE.local.md がある場合は変更せず、原本を指すリンクを除いて報告する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    _set_applied_steps(root, MOVE_WORKSPACE_RULE_TO_LOCAL_INDEX - 1)
    outside = tmp_path / "outside"
    outside.mkdir()
    place(root, outside)
    before = _rule_file_states(root, outside)
    # 実行
    result = _migrate(root, "v0.14.0")
    # 検証
    kept = _kept_files(result)
    assert [entry["path"] for entry in kept] == ["CLAUDE.md"] * len(reasons)
    assert all(reason in as_str(entry["reason"]) for entry, reason in zip(kept, reasons, strict=True))
    assert _rule_file_states(root, outside) == before


@pytest.mark.parametrize(
    ("raw_files", "count"),
    [
        pytest.param({"rules.yaml": "rules:\n  - content: 案は 3 つまで\n"}, 1, id="one-rule"),
        pytest.param({"rules.yaml": "rules: [\n"}, 1, id="unreadable"),
        pytest.param({"rules.yaml": "rules: []\n"}, 0, id="no-rules"),
        pytest.param({"rules.yaml": ""}, 0, id="empty"),
        pytest.param({}, 0, id="missing"),
    ],
)
def test_normal_when_old_rules_reported(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    raw_files: dict[str, str],
    count: int,
) -> None:
    """.mindstella/rules.yaml に決まりが残っていれば報告し、ファイルは変えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), raw_files=raw_files)
    _set_applied_steps(root, MOVE_WORKSPACE_RULE_TO_LOCAL_INDEX - 1)
    name = f"{RECORD_DIR}/rules.yaml"
    before = snapshot_tree(root).get(name)
    # 実行
    result = _migrate(root, "v0.14.0")
    # 検証
    kept = _kept_files(result)
    assert [entry["path"] for entry in kept] == [name] * count
    assert all("session-prompts.md" in as_str(entry["reason"]) for entry in kept)
    assert all("turn-prompts.md" in as_str(entry["reason"]) for entry in kept)
    assert snapshot_tree(root).get(name) == before
