"""照合の関数: 許可の一覧に該当した対象を除き、残りに今の判定（target_rejection）を適用する。"""
import os
from pathlib import Path
import base  # noqa: F401
from mindstella.features.dialogs.dialog_guard import CallTargets, GuardScope, TargetPath, is_critical_path, is_in_scope, target_rejection

def allowance_rejection(judged, allowed, items, targets: CallTargets, scope: GuardScope):
    """許可できなければ理由を、できれば None を返却する。allowed は {id, targets, folder} の並び。"""
    kinds = {os.path.normpath(t.path): t.kind for t in targets.paths}
    # 重要なパスは、一覧より先に全ての対象で判定する
    for path in (*judged, *(t.path for t in targets.paths), *(p for a in allowed for p in a["targets"])):
        if os.path.isabs(path) and is_critical_path(path, scope): return f"対象が重要なパスに該当する: {path}"
    places = {i["id"]: i["places"] for i in items}; covered = set()
    for a in allowed:
        if a["id"] not in places: return f"許可の一覧に無い項目: {a['id']}"
        # ファイルを対象に持たない操作は、実行するフォルダで判定する
        for path in a["targets"] or [a["folder"]]:
            if not os.path.isabs(path): return f"絶対パスではない: {path}"
            kind = kinds.get(os.path.normpath(path), "unknown") if a["targets"] else "write"
            if not any(is_in_scope(TargetPath(path=path, kind=kind), GuardScope(workspace=Path(p), home=scope.home, temp_folders=())) for p in places[a["id"]]):
                return f"許可の一覧の場所の外にある: {path}"
        covered |= {os.path.normpath(p) for p in a["targets"]}
    if not targets.resolved and not judged: return "削除の対象を確認できない"
    rest = tuple(p for p in judged if os.path.normpath(p) not in covered)
    left = CallTargets(paths=tuple(t for t in targets.paths if os.path.normpath(t.path) not in covered), resolved=True)
    return target_rejection(rest, left, scope)
