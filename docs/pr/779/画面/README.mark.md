# PoC の画面

PoC の画面はプレビューの SPA の中で描くパネルで、HTML はこのフォルダに配置しない。

| 項目 | 内容 |
| --- | --- |
| 開く URL（iPad） | `https://poc-778.shuhdev.com/w/mindstella-poc-778-voice-c57d1a/?poc=voice` |
| 開く URL（崩れの検出・撮影） | `http://127.0.0.1:45637/w/mindstella-poc-778-voice-c57d1a/?poc=voice` |
| パネルのソース | `frontend/src/app/poc-voice-panel.tsx` |
| 保存と記録のソース | `frontend/src/shared/core/poc-voice-persist.ts` |
| サーバー | PoC の worktree の `plugins/mindstella/skills/mindmap/scripts/server.py`（ポート 45637・tmux のセッション `mindstella-poc-778`・`XDG_STATE_HOME=/tmp/poc-778-state`） |
| 検証のワークスペース | `/home/shuhei2441/repo/tmp/poc-778-voice`（記録は話し合いのフォルダ 5d36fdfa のコピー） |
| 崩れの検出 | 1280x800・390x844 とも 0 件 |
