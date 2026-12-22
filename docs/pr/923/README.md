# 次の Sprint の 6 件の束（資料と外部のタブの移動・backup.py の定数・案のカードの省略の検出・並列の全件実行の 2 テスト・lucide-react のアイコン・タブの並び順）

## 概要

利用者がプレビューで、詳細パネルで資料を開いたままでも「資料」「外部」のタブへ移れ、よく使用する画面のタブを先頭で選べるようにし、画面のアイコンを lucide-react に置き換える。あわせて、移し替える前のコピーのコミットメッセージ・案のカードの画面の検出・結合テスト 2 件の不安定を修正する。

## 背景

束の親 [Issue #922](https://github.com/shuhei1101/mindstella/issues/922) の要望で、子 Issue 6 件を対応する。

- [#917](https://github.com/shuhei1101/mindstella/issues/917)・[#907](https://github.com/shuhei1101/mindstella/issues/907): [#906](https://github.com/shuhei1101/mindstella/pull/906) で「外部」タブを追加した後、詳細パネルで資料を開いている間は「資料」と「外部」の片方へ移れない。タブは 9 個になり、利用者がよく使用する資料のタブが 5 番目にあって、狭い幅では横にスクロールしないと表示されない。
- [#893](https://github.com/shuhei1101/mindstella/issues/893): [#892](https://github.com/shuhei1101/mindstella/pull/892)（Mantine への置き換え）のスコープ外。knowledge の規約がアイコンの既定にする lucide-react ではなく、自前の線のアイコンを使用している。
- [#920](https://github.com/shuhei1101/mindstella/issues/920)・[#919](https://github.com/shuhei1101/mindstella/issues/919)・[#921](https://github.com/shuhei1101/mindstella/issues/921): [#916](https://github.com/shuhei1101/mindstella/pull/916) のスコープ外。`backup.py` の定数とモジュール構成の値の食い違い、案のカードの `clipped-text-without-full-text` の検出、TL-4 の並列の全件実行での 2 テストの失敗。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
| [サーバー](./サーバー.mark.md) | サーバーの計画書 |
