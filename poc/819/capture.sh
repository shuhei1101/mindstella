#!/usr/bin/env bash
# 引数: tmux のセッション名・出力のフォルダ・秒数
# 1 秒ごとにペインを取得し、外部の取り込みの承認ダイアログの文言が出たら時刻を記録する
name=$1; out=$2; secs=${3:-90}
mkdir -p "$out"
for i in $(seq 1 "$secs"); do
  if tmux list-panes -a -F '#{session_name} #{pane_id}' 2>/dev/null | grep -q "^$name "; then
    tmux capture-pane -p -t "$name" > "$out/pane-$(printf %03d "$i").txt" 2>/dev/null
    if grep -qiE "external|import|外部" "$out/pane-$(printf %03d "$i").txt"; then echo "$i dialog-like" >> "$out/hits.txt"; fi
  fi
  sleep 1
done
echo done > "$out/done"
