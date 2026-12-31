#!/bin/sh
# 利用者のコマンドの代わりに、環境変数と入力を保存してから ~/.claude/statusline.py を実行する
cat > "$1.json"
printf 'COLUMNS=%s\nLINES=%s\nCLAUDE_CONFIG_DIR=%s\n' "$COLUMNS" "$LINES" "$CLAUDE_CONFIG_DIR" > "$1.env"
python3 ~/.claude/statusline.py < "$1.json"
