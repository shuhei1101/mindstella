# ワークスペースルール

MindStella の全てのワークスペースに適用する決まり。

## 開発ルール

| 区分 | ルール | 備考 |
| --- | --- | --- |
| MindStella | 全てのワークスペースに適用する決まりを変える場合は、原本（mindstella のリポジトリの `plugins/mindstella/content/workspace-rules.md`）を直コミットで修正する。ワークスペースの `CLAUDE.md` は原本へのリンクのため、書き込まない | 原本のパスは、ワークスペースで `readlink CLAUDE.md` を実行して確認する |
| MindStella | 原本は公開のリポジトリにあるため、公開できない内容（個人情報・非公開の企画など）を記載しない。その決まりと、1 つのワークスペースのみの決まりは、直下の `CLAUDE.local.md`（ローカルルール）に記載する | |
| MindStella | サブエージェントの結果を全て受け取ってから手番を返す。サブエージェントに MindStella を操作させない | |

## 暫定ルール

| 区分 | ルール | 削除条件 |
| --- | --- | --- |

## 用語

| 区分 | 用語 | 説明 |
| --- | --- | --- |
| プロンプト | セッションプロンプト | セッションの起動・再開・`/clear`・圧縮の注入に入る、利用者が記載した文。全てのワークスペースに共通の `~/.config/mindstella/session-prompts.md` の後に、ワークスペースの `.mindstella/session-prompts.md` を結合する |
| プロンプト | ターンプロンプト | コメント・案の選択が届くたびの入力に続く、利用者が記載した文。全てのワークスペースに共通の `~/.config/mindstella/turn-prompts.md` の後に、ワークスペースの `.mindstella/turn-prompts.md` を結合する |
