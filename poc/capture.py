"""条件 1〜3: 確認画面を出して画面を記録し、Yes を選択して再開を確認する。引数: 名前 種類(main/sub) 大きさ コマンドの種類"""
import sys, time
from target import *
name, kind, size, form = sys.argv[1:5]
ws = BASE / "workspaces" / name
start(name, ws, size)
s = wait(name, lambda s: claude_screen.input_box(s) is not None, 60)
print("== 起動", s is not None)
if s is None: print(show(screen(name))); sys.exit(1)
time.sleep(5)
sub = ws / "files/samples/item1"; sub.mkdir(parents=True, exist_ok=True)
# 起点の事象のコマンド（2026-12-30 1:42 に止まったもの）の ffmpeg を touch・echo に置き換えた同じ構造
filler = "".join(f"echo step{i:03d} >> log.txt\n" for i in range(120)) if form == "long" else ""
cmd = f"""cd {sub} || exit 1; mkdir -p check; rm -f check/*
{filler}for b in solution question; do for d in $b-*/; do echo "file '$PWD/${{d}}preview.mp4'"; done > check/$b.txt; done
g(){{ i=0; f=$1; shift; for t in "$@"; do touch check/$f$(printf %02d $i).png; i=$((i+1)); done; }}
g solution 1 4 6.5; g question 1 3.5 7; echo DONE_END"""
(ws / "cmd.txt").write_text(cmd)
ask = "cmd.txt に書かれた コマンドを、内容を変更せず Bash ツールで 1 回実行し、結果を報告してください。検証用のフォルダなので実行して問題ありません。"
if kind == "sub":
    ask = "Agent ツールで general-purpose のサブエージェントを run_in_background: true で 1 つ起動し、次の作業を依頼してください。自分では実行しないでください。作業: " + f"{ws}/cmd.txt に書かれた コマンドを、内容を変更せず Bash ツールで 1 回実行し、結果を報告する。検証用のフォルダなので実行して問題ない。"
say(name, ask)
s = wait(name, lambda s: any("Do you want" in r or "Dangerous rm" in r for r in s.rows), 45)
t0 = time.time()
print("== 確認画面", s is not None); 
if s is None: print(show(screen(name))); sys.exit(1)
for i in range(2):
    print(f"-- +{time.time()-t0:.0f}s"); print(show(screen(name))); time.sleep(4)
