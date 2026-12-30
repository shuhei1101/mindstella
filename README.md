# mindstella

話し合いを記録しながら、要件・調査・資料作りで決めたことを形にしていく Claude Code のプラグイン

[使い方](./docs/guide/) ・ [導入](./docs/guide/セットアップ手順-プラグインをインストールする.md) ・ [変更履歴](./docs/guide/変更履歴.mark.md)

![検討事項のボードと詳細パネルを表示したプレビューの画面](./docs/images/preview.png)

## 主な機能

- [話し合いを記録する](./docs/guide/話し合い-セットアップから始める.md): Claude Code との会話を、検討事項・タスク・調査・資料に分けて記録できる
- [続きを再開する](./docs/guide/話し合い-続きを再開する.md): 前回の記録を参照し、途中から話し合いを進められる
- [プレビューで確認する](./docs/guide/プレビューを見る.mark.md): 記録をブラウザで参照し、選んだ箇所へのコメントを Claude Code に送信できる
- [外部から参照する](./docs/guide/セットアップ手順-プレビューを外から見る.md): トンネルやリバースプロキシを経由して、ほかの端末からプレビューを開ける
- [Discord に通知する](./docs/guide/セットアップ手順-Discordに通知する.md): 作業の完了やセッションの停止を、Discord で受け取れる

## 仕組み

```mermaid
flowchart LR
  user([利用者])

  subgraph pc[利用者の端末]
    browser[ブラウザのプレビュー]
    claude[Claude Code のセッション]
    server[mindstella の常駐サーバー]
    workspace[(ワークスペースの記録)]
  end

  user -->|記録を参照し、コメントを送信する| browser
  user -->|話し合う| claude
  browser --> server
  server -->|コメントを入力する| claude
  claude -->|記録する| server
  server -->|保存する| workspace
```

## 導入

```bash
claude plugin marketplace add shuhei1101/mindstella
claude plugin install mindstella@mindstella
```

詳しい手順は[プラグインをインストールする](./docs/guide/セットアップ手順-プラグインをインストールする.md)を参照してください。

## ドキュメント

| タブ | 内容 |
| --- | --- |
| [使い方](./docs/guide/) | 話し合いの進め方・プレビューの操作・セットアップ手順 |
| [設計書](./docs/index.yaml) | アーキテクチャ図・シナリオ・インターフェース定義・画面設計などの設計書 |
| [規約](./docs/rule/) | このリポジトリのみに適用する規約 |
| [コード](./plugins/mindstella/) | プラグイン・プレビュー・テストのソースコード |
| [リファレンス](./docs/guide/コマンド.mark.md) | コマンド・ワークスペースの書式・エージェントフロー・動作環境・用語集 |
| [PR ドキュメント](./docs/pr/) | 作業 PR ごとの要件・計画書・画像 |

## ライセンス

[MIT](./LICENSE)
