#!/bin/bash
# 負荷をかけて計測し、集計を表示する。リポジトリの直下で実行する。
# 引数: 作業フォルダ（ビルドと出力を配置する。Git の管理外にする） 回の名前 [ストーリーの id の一部]
# 待ちの上限を計測用の値（123457 ミリ秒）に変更してビルドし、preview.tsx は元に戻す。
set -eu
here=$(cd "$(dirname "$0")" && pwd); work=$1; run=$2; only=${3:-}
preview=.storybook-react/preview.tsx
mkdir -p "$work"
if [ ! -f "$work/static/index.json" ]; then
  cp "$preview" "$work/preview.tsx.orig"
  trap 'cp "$work/preview.tsx.orig" "$preview"' EXIT
  sed -i -E 's/(STORY_WAIT_TIMEOUT_MS = )[0-9_]+/\1123457/' "$preview"
  grep -q 'STORY_WAIT_TIMEOUT_MS = 123457' "$preview"
  npx storybook build -c .storybook-react -o "$work/static" > "$work/build.log" 2>&1
  cp "$work/preview.tsx.orig" "$preview"
fi
# 空回し 22 個・計測 2 並列を、同じ 4 コアに固定する
load=()
for _ in $(seq 22); do taskset -c 0-3 timeout -k 5 3000 python3 -c "while True: pass" & load+=($!); done
trap 'kill "${load[@]}" 2>/dev/null || true' EXIT
rm -f "$work/$run".[01].jsonl
taskset -c 0-3 timeout -k 30 2800 python3 "$here/待ちの計測.py" "$work/static" 0 2 "$work/$run.0.jsonl" $only & a=$!
taskset -c 0-3 timeout -k 30 2800 python3 "$here/待ちの計測.py" "$work/static" 1 2 "$work/$run.1.jsonl" $only & b=$!
wait $a; wait $b
cat /proc/loadavg
python3 "$here/集計.py" "$work/$run".[01].jsonl
