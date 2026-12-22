# 次の Sprint の 6 件の束（配信元の再読み込みの 422・規約のページの項目の表示・不採用のバッジ・採用後の資料の状態・常駐サーバーのログの容量・プレビューの操作の重さ）

## 概要

端末の設定に `on_conflict` があっても既存のワークスペースを開け、検討事項が決まると確認を依頼した資料が完成になり、プレビューを以前と同じ速さで操作できるようにする。あわせて、未決定の案に出る「不採用」のバッジ・規約のページの項目の表示・常駐サーバーのログの容量を修正する。

## 背景

束の親 [Issue #936](https://github.com/shuhei1101/mindstella/issues/936) の要望で、子 Issue 6 件を対応する。

- [#687](https://github.com/shuhei1101/mindstella/issues/687): project-index は端末の設定の API で `direct_commit.on_conflict` を拒否するが、配信元の再読み込みは端末の設定の行を加工せずに送信する。
- [#887](https://github.com/shuhei1101/mindstella/issues/887): [#885](https://github.com/shuhei1101/mindstella/pull/885) で追加した規約の配信は、knowledge のスキーマが `items` の描き方を持たないバージョンを参照する。[#706](https://github.com/shuhei1101/knowledge/issues/706) の対応は、タグ `design-schemas/v14.1.0` に含まれる。
- [#926](https://github.com/shuhei1101/mindstella/issues/926): AI は未決定の検討事項でも全ての案に `adopted: false` を記載し、画面はその値だけで「不採用」を出す。
- [#931](https://github.com/shuhei1101/mindstella/issues/931): 案の採用は検討事項だけを書き換え、関連の資料の状態を変える手順が無い。
- [#934](https://github.com/shuhei1101/mindstella/issues/934): 常駐サーバーのログが 1.4 GB まで増えた。
- [#918](https://github.com/shuhei1101/mindstella/issues/918): [#892](https://github.com/shuhei1101/mindstella/pull/892)（Mantine への置き換え）・[#900](https://github.com/shuhei1101/mindstella/pull/900)・[#906](https://github.com/shuhei1101/mindstella/pull/906)（外部タブ）の後に、利用者がプレビューの重さを報告した。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | サーバーの計画書（エージェントフロー・配信の設定を含む） |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
