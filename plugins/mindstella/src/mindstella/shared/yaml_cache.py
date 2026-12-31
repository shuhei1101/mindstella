"""配信しているワークスペースの YAML を読み込んだ値を、ファイルの中身ごとに保持し、同じ中身を再度読み込まずに返却する。"""

from __future__ import annotations

import hashlib
import pickle
import threading
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# 1 つのファイルについて保持する中身の数（今と前回）
KEEP_CONTENTS = 2

# 中身の要約のバイト数
_DIGEST_SIZE = 16


class YamlCache:
    """保持の対象のフォルダの直下の YAML について、読み込んだ値を直列化して持つ。返却するたびに復元するため、受け取った側が書き換えても影響しない。"""

    def __init__(self) -> None:
        """保持の対象のフォルダが無いところから始める。"""
        # 保持の対象のフォルダ → ファイル名 →（要約, 直列化した値）の並び（新しい順）
        self._held: dict[Path, dict[str, list[tuple[str, bytes]]]] = {}
        # `_held` を触る間のみ取る鍵（読み込み・直列化・復元の間は取らない）
        self._guard = threading.Lock()

    def hold(self, folder: Path) -> None:
        """フォルダを保持の対象にする（既に対象なら何もしない）。"""
        with self._guard:
            self._held.setdefault(folder, {})

    def release(self, folder: Path) -> None:
        """フォルダを保持の対象から除外し、保持した値を破棄する（対象でなければ何もしない）。"""
        with self._guard:
            self._held.pop(folder, None)

    def load(self, text: str, parse: Callable[[str], object], *, path: Path | None = None) -> object:
        """同じ中身の値を保持していれば復元して返却し、無ければ `parse` で読み込む。`path` が保持の対象のフォルダの直下なら、読み込んだ値を保持する。"""
        with self._guard:
            holding = bool(self._held)
        # 保持の対象が無い: 要約を求めずに読み込む
        if not holding:
            return parse(text)
        digest = hashlib.blake2b(text.encode("utf-8"), digest_size=_DIGEST_SIZE).hexdigest()
        with self._guard:
            packed = self._find(digest, path)
        if packed is not None:
            # 復元するのは、このプロセスの中で直列化した値のみ
            return cast("object", pickle.loads(packed))  # noqa: S301
        value = parse(text)
        if path is not None:
            self._keep(path, digest, value)
        return value

    def _find(self, digest: str, path: Path | None) -> bytes | None:
        """同じ要約の直列化した値を、保持している全てのファイルから検索する（鍵は呼ぶ側が取る）。`path` の並びにあれば先頭へ移す。"""
        contents = None if path is None else self._held.get(path.parent, {}).get(path.name)
        # 今の中身として読み込んだファイルの並びにある: 先頭へ移し、次に破棄する対象から外す
        for index, (held_digest, packed) in enumerate(contents or []):
            if contents is not None and held_digest == digest:
                contents.insert(0, contents.pop(index))
                return packed
        # ほかのファイルか、ファイルを指定しない参照: 並びを変えない
        for files in self._held.values():
            for held in files.values():
                for held_digest, packed in held:
                    if held_digest == digest:
                        return packed
        return None

    def _keep(self, path: Path, digest: str, value: object) -> None:
        """直列化した値を、そのファイルの並びの先頭に追加し、古いものを破棄する。"""
        with self._guard:
            holding = path.parent in self._held
        # 保持の対象でないフォルダ: 直列化しない
        if not holding:
            return
        packed = pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL)
        with self._guard:
            files = self._held.get(path.parent)
            # 読み込む間にフォルダが対象から除外された
            if files is None:
                return
            contents = files.setdefault(path.name, [])
            # 読み込む間に、ほかの呼び出しが同じ中身を追加した
            if any(held_digest == digest for held_digest, _ in contents):
                return
            contents.insert(0, (digest, packed))
            del contents[KEEP_CONTENTS:]
