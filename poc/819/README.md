# PoC: CLAUDE.md の外部の取り込みの承認ダイアログ

| ファイル | 中身 |
| --- | --- |
| `capture.sh` | tmux のペインを 1 秒ごとに取得し、ダイアログの文言を数える |
| `approve_external_imports.py` | 借りたアカウントの `.claude.json` の `projects[{フォルダ}]` に承認済みのキーを記載する（案 A） |
| `logs/run1-no-approval-dialog.txt` | キーを記載せずに起動したときのペイン（起動から 3 秒でダイアログ） |
| `logs/run2-approved-last-pane.txt` | キーを記載して起動したときの最後のペイン |
