#!/bin/bash
# 負荷をかけて、play を持つ全てのストーリーの確認と test_link_cells_label を繰り返し実行する。
# 引数: 対象のソースの直下（ビルドの出力 storybook-react-static を配置済み） 回数 ログ
# pytest は PATH の仮想環境のものを使用する。テストと空回し 22 個を、同じ 4 コアに固定する
set -u
cd "$1"; times=$2; log=$3
load=()
for _ in $(seq 22); do taskset -c 0-3 timeout -k 5 5400 python3 -c "while True: pass" & load+=($!); done
trap 'kill "${load[@]}" 2>/dev/null' EXIT
cmd=(pytest tests/integration/storybook_react/test_story_plays.py tests/integration/storybook_react/test_workspace_settings_screen_stories.py -n 2 --dist load -v)
for n in $(seq "$times"); do
  { echo "## $n 回目 $(date +%T) load average: $(cut -d' ' -f1-3 /proc/loadavg)"; echo "\$ taskset -c 0-3 ${cmd[*]}"; } >> "$log"
  taskset -c 0-3 timeout -k 30 1800 "${cmd[@]}" >> "$log" 2>&1
  echo "exit code: $? $(date +%T) load average: $(cut -d' ' -f1-3 /proc/loadavg)" >> "$log"
done
echo "完了" >> "$log"
