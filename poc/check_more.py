"""条件 1〜4 の残りの組み合わせ。引数: 名前 種類 大きさ コマンドの種類。長いコマンドは記録の全文との一致も確認する。"""
import subprocess
from dialog import *
n, kind, size, form = sys.argv[1:5]
subprocess.run([sys.executable, "poc/capture.py", n, kind, size, form], capture_output=True)
ws = BASE / "workspaces" / n; d = parse(screen(n)); p = pending(ws, d)
print(n, kind, size, form, "| 見出し", d.tool, "| サブエージェント", d.agent, "| 画面外の行", d.hidden_lines, "| 秒読み", d.countdown, "| 全文の一致", p and p["command"].strip() == (ws / "cmd.txt").read_text().strip(), "| 選択", select_yes(n, d.fingerprint))
time.sleep(8); print("  作成されたファイル", len(list(ws.rglob("check/*"))))
