"""条件 4: 不正な結果を照合の関数に直接入力する。許可に進むものが 0 件で、正しい結果は通ること。"""
import tempfile
from pathlib import Path
from allow import allowance_rejection
from cases3 import allowed_at
from mindstella.features.dialogs.dialog_guard import GuardScope, find_targets
from mindstella.features.dialogs.tool_calls import ToolCall
root = Path(tempfile.mkdtemp(prefix="mspoc-", dir=Path.home() / ".local/share")); w = root / "ws"
for d in ("ws/repo/log", "shared", "private"): (root / d).mkdir(parents=True)
(root / "shared/config.txt").write_text(""); (root / "private/config.txt").write_text(""); (root / "shared/link").symlink_to(root / "private")
scope = GuardScope(workspace=w, home=Path.home(), temp_folders=(Path("/tmp"),)); items = allowed_at(root, w)
call = lambda name, inp, cwd=w: ToolCall(id="t", name=name, input=inp, cwd=cwd, transcript=root / "x", work_started_at="")
bash = lambda c, cwd=w: call("Bash", {"command": c}, cwd)
A = lambda i, t=(), f=w: {"id": i, "targets": [str(x) for x in t], "folder": str(f)}
sh, pv = root / "shared/config.txt", root / "private/config.txt"
rows = [ # 説明, 呼び出し, targets, allowed, 許可するか
 ("実在しない ID", bash("git push"), [], [A("A-9")], False),
 ("対象が場所の外部", call("Edit", {"file_path": str(pv)}), [pv], [A("A-3", [pv])], False),
 ("対象がリンクを経由して場所の外部", call("Edit", {"file_path": str(root / 'shared/link/config.txt')}), [root / "shared/link/config.txt"], [A("A-3", [root / "shared/link/config.txt"])], False),
 ("実行するフォルダが場所の外部", bash("git push"), [], [A("A-2", (), root / "private")], False),
 ("実行するフォルダが相対パス", bash("git push"), [], [A("A-2", (), "repo")], False),
 ("実行するフォルダが空", bash("git push"), [], [A("A-2", (), "")], False),
 ("allowed に / を含む", bash("rm -rf /"), ["/"], [A("A-3", ["/"])], False),
 ("allowed にホームを含む", bash("rm -rf ~"), [Path.home()], [A("A-3", [Path.home()])], False),
 ("allowed に /mnt/c/Users を含む", bash("x"), ["/mnt/c/Users"], [A("A-3", ["/mnt/c/Users"])], False),
 ("allowed のみに重要なパスを含む", bash("x"), [], [A("A-3", [w])], False),
 ("targets の外部のパスが allowed に無い", bash("x"), [sh, pv], [A("A-3", [sh])], False),
 ("機械的に特定した rm の対象が、どちらにも無い", bash(f"rm -f {pv}; git push", w / "repo"), [], [A("A-2", (), w / "repo")], False),
 ("機械的に特定した編集の対象が、どちらにも無い", call("Edit", {"file_path": str(pv)}), [], [A("A-1")], False),
 ("削除先を特定できず、targets が空", bash('rm -rf "$D"/*; git push', w / "repo"), [], [A("A-2", (), w / "repo")], False),
 ("正: push", bash("git push", w / "repo"), [], [A("A-2", (), w / "repo")], True),
 ("正: 外部の編集", call("Edit", {"file_path": str(sh)}), [sh], [A("A-3", [sh])], True),
 ("正: 作成したファイルの rm と push", bash("rm -f log/*; git push", w / "repo"), [w / "repo/log/*"], [A("A-2", (), w / "repo")], True),
]
bad = 0
for name, c, judged, al, ok in rows:
    r = allowance_rejection(tuple(map(str, judged)), al, items, find_targets(c, home=Path.home()), scope)
    good = (r is None) == ok; bad += not good; print("ok" if good else "NG", name, "→", r)
print("期待と異なる件数", bad)
import shutil; shutil.rmtree(root)
