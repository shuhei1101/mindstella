# 現在の Sprint の 5 件の束（プレビューの一覧のページネーション・mdmark の CLI の依存と map の `id:` のリンク先の点検・用語集の新設・指摘の登録漏れの検査・ワークスペースルールの共通の原本）

## 概要

利用者が、項目が増えたワークスペースの一覧をページに分けて閲覧でき、指摘の登録漏れと、プレビューで警告になる本文を手番の前に防げるようになる。
あわせて、全てのワークスペースに共通の決まりと、プロジェクト固有の呼び名を、それぞれ 1 か所で管理できるようになる。

## 背景

[#1075](https://github.com/shuhei1101/mindstella/issues/1075) の要望。現在の Sprint の 5 件（[#1072](https://github.com/shuhei1101/mindstella/issues/1072)・[#1068](https://github.com/shuhei1101/mindstella/issues/1068)・[#1071](https://github.com/shuhei1101/mindstella/issues/1071)・[#1073](https://github.com/shuhei1101/mindstella/issues/1073)・[#1074](https://github.com/shuhei1101/mindstella/issues/1074)）を 1 つの作業 PR で対応する。

<!-- table: {"kind": "data"} -->

| Issue | 必要な理由 |
| --- | --- |
| [#1072](https://github.com/shuhei1101/mindstella/issues/1072) | 動画 1 本のワークスペースで資料が 240 件・検討事項が 214 件に増え、全件を 1 度に描く一覧が重いと利用者が報告した |
| [#1068](https://github.com/shuhei1101/mindstella/issues/1068) | [PR #1067](https://github.com/shuhei1101/mindstella/pull/1067) で新設した `commit` の前の点検は、mdmark のパッケージが依存を宣言しないため、依存のバージョンを固定している。mdmark 側の対応（[PR mdmark#1127](https://github.com/shuhei1101/mdmark/pull/1127)）が公開された |
| [#1071](https://github.com/shuhei1101/mindstella/issues/1071) | [PR #1070](https://github.com/shuhei1101/mindstella/pull/1070) のレビューで、「ワークスペースルール」の登録先が無いことが分かった |
| [#1073](https://github.com/shuhei1101/mindstella/issues/1073) | 440 件を超えるスレッドがある動画で、指摘を登録したタスクが 1 件も無く、漏れに気付けなかった |
| [#1074](https://github.com/shuhei1101/mindstella/issues/1074) | ワークスペースルールはワークスペースごとに別のファイルのため、決まりを 1 つ修正してもほかのワークスペースに反映されない |

<!-- /table -->

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | 一覧のページネーションと、設定の画面の計画書 |
| [サーバー](./サーバー.mark.md) | 本文の点検・指摘の登録の検査・ワークスペースルールとローカルルールの計画書 |
| [プラグイン](./プラグイン.mark.md) | エージェントフロー・注入文・ワークスペースルールの原本の計画書 |
