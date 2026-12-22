# 次の Sprint の 7 件の束（HTML の本文のコメントの箇所へのスクロール・WebKit での本文のリンク・確認ダイアログの閉じ方・モーダルのフォーカスの戻し先・レビュー中のボタンのつぶれ・一覧で場所を表示した後の移動・mdmark v0.16.0 への追従）

## 概要

利用者がプレビューで、HTML の本文に付けたコメントの箇所をスクロールせずに参照し、WebKit でも本文のリンクを新規のタブで開き、「一覧で場所を表示する」の後にキーで前後の項目へ移動できるようにする。あわせて、確認ダイアログの閉じ方・モーダルを閉じた後のフォーカス・レビュー中のボタンの表示を修正し、mdmark v0.16.0 の配布物へ追従する。

## 背景

束の親 [Issue #964](https://github.com/shuhei1101/mindstella/issues/964) の要望で、子 Issue 7 件を対応する。

- [#959](https://github.com/shuhei1101/mindstella/issues/959)・[#952](https://github.com/shuhei1101/mindstella/issues/952): [#949](https://github.com/shuhei1101/mindstella/pull/949) の設計とレビューで見つかった、HTML の本文の枠の不具合。
- [#947](https://github.com/shuhei1101/mindstella/issues/947)・[#953](https://github.com/shuhei1101/mindstella/issues/953)・[#955](https://github.com/shuhei1101/mindstella/issues/955): [#943](https://github.com/shuhei1101/mindstella/pull/943) の設計とレビューで見つかった、画面設計と規約からの逸脱。
- [#932](https://github.com/shuhei1101/mindstella/issues/932): 動画制作のワークスペースを使用した利用者の指摘。「一覧で場所を表示する」を押しても行が選択されず、キーで前後の項目へ移動できない。
- [#950](https://github.com/shuhei1101/mindstella/issues/950): mdmark v0.16.0 のリリースに伴う追従。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
| [サーバー](./サーバー.mark.md) | サーバーの計画書 |
