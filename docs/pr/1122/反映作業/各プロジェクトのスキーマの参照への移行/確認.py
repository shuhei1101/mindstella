"""配布先の配信元の設定ファイル（project-index.yaml / dev-docs.yaml）がコピーを指さず、コピーが無いことを読むだけで確かめる。"""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import SCHEMA_LINE, SOURCE_CONFIGS, COPIES, copies, fail, parse_args, source_config  # noqa: E402

args = parse_args(sys.argv[1:])
if args is None:
    fail("前提確認", "第 1 引数に配布先のリポジトリの直下を渡してください")
root, _ = args
config = source_config(root)
if config is None:
    fail("配信元の設定ファイル", f"{' / '.join(SOURCE_CONFIGS)} が {root} にありません")
remaining = [
    line.strip()
    for line in config.read_text(encoding="utf-8").splitlines()
    if (m := SCHEMA_LINE.match(line)) and COPIES.get(m.group("name"))
]
if remaining:
    fail(f"{config.name} の参照", "\n".join(remaining))
print(f"{config.name} の参照: ok")
left = copies(root)
if left:
    fail("コピー", "\n".join(str(p) for p in left))
print("コピー: ok")
