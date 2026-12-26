# 現在の Sprint の 2 件の束（適用されている CLAUDE.md を全て表示するタブ・tmux の貼り付け用のバッファーの衝突）

## 概要

利用者が、ワークスペースのセッションに適用されている CLAUDE.md を、画面のタブで全て閲覧できるようになる。
あわせて、複数のセッションの停止・起動・再起動を同時に依頼しても、全て成功するようになる。

## 背景

[#1081](https://github.com/shuhei1101/mindstella/issues/1081) の要望。現在の Sprint の 2 件（[#1080](https://github.com/shuhei1101/mindstella/issues/1080)・[#1077](https://github.com/shuhei1101/mindstella/issues/1077)）を 1 つの作業 PR で対応する。

| Issue | 必要な理由 |
| --- | --- |
| [#1080](https://github.com/shuhei1101/mindstella/issues/1080) | 画面はワークスペースの直下の `CLAUDE.md` のみを表示し、上のフォルダとユーザーの `CLAUDE.md`、`CLAUDE.local.md` を確認できない。利用者が今すぐの着手を指示した |
| [#1077](https://github.com/shuhei1101/mindstella/issues/1077) | aituber のワークスペース 5 件の停止を続けて依頼した際に、2 件が停止せず、反映作業が止まった |

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | CLAUDE.md のタブと、ワークスペースルールのボタンの移動の計画書 |
| [サーバー](./サーバー.mark.md) | 適用される CLAUDE.md の検索・返却と、tmux の貼り付けの計画書 |
| [プラグイン](./プラグイン.mark.md) | エージェントフローと注入文の計画書 |
