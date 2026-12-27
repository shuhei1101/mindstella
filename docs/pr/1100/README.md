# 次の Sprint の 5 件の束（スクロール領域への Tab での移動・記録を書き換えた直後の取得の時間・files.yml の関連・lint の import の並び・公開ドキュメントのリンク切れ）

## 概要

利用者が、プレビューのスクロール領域をキーボードのみで操作でき、項目が多いワークスペースでも記録の書き換えを 1 秒以内に画面で確認できるようになる。
あわせて、文書の関連・lint の違反・公開ドキュメントのリンク切れを修正する。

## 背景

[#1099](https://github.com/shuhei1101/mindstella/issues/1099) の要望。次の Sprint の 5 件を 1 つの作業 PR で対応する。

| Issue | 必要な理由 |
| --- | --- |
| [#1093](https://github.com/shuhei1101/mindstella/issues/1093) | スクロール領域の中に Tab で移動できる要素が無い場合、キーボードのみで操作する利用者が続きを参照できない（WCAG 2.1 の 2.1.1 の違反） |
| [#1079](https://github.com/shuhei1101/mindstella/issues/1079) | 資料・タスク・調査を 1,000 件ずつ持つワークスペースで、書き換え直後の記録の取得のみに約 1.1 秒かかり、非機能要件の 1 秒を超える |
| [#1087](https://github.com/shuhei1101/mindstella/issues/1087) | project-index の検査に、該当する文書の無い関連が 1 件残っている |
| [#1089](https://github.com/shuhei1101/mindstella/issues/1089) | develop で lint の全件実行が失敗する |
| [#1094](https://github.com/shuhei1101/mindstella/issues/1094) | 公開ドキュメントのリンク 3 か所が、削除済みの見出しを指している |

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | スクロール領域への Tab での移動と、管理用の YAML の関連の計画書 |
| [サーバー](./サーバー.mark.md) | 記録の取得の時間と、lint の違反の計画書 |
