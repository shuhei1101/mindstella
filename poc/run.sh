#!/bin/bash
# 引数の「場面:大きさ」を 6 件ずつ並列に実行し、終わったセッションを閉じる
O=~/.local/share/mindstella-poc/out; S=~/.local/share/mindstella-poc/tmux.sock
printf '%s\n' "$@" | xargs -P8 -I{} sh -c 'n={}; f='$O'/$(echo $n|tr : -).txt; timeout -k 30 150 python3 poc/screens.py ${n%%:*} ${n##*:} > $f 2>&1; tmux -S '$S' kill-session -t "$(echo $n|tr : -)"'
