# 次の Sprint の画面の修正 3 件の束（ボードのスクロール・表の見出し行に重なるタグ・選んだ語の検索のボタンの付け替え）

## 概要

利用者がプレビューで、ボードを縦・横にスクロールでき、一覧の表をスクロールしてもタグが見出し行に重ならず、本文・項目の値で選んだ文字列から検索を開けるようにする。

## 背景

束の親 [Issue #801](https://github.com/shuhei1101/mindstella/issues/801) の要望で、子 Issue 3 件を対応する。

- [#799](https://github.com/shuhei1101/mindstella/issues/799): [#742](https://github.com/shuhei1101/mindstella/pull/742) でボードを mdmark の `<mdmark-view>` に置き換えた後、ボードの表示でスクロールできない。
- [#800](https://github.com/shuhei1101/mindstella/issues/800): 資料の一覧の表で、タグが上端に留まる見出し行の上に重なる。
- [#796](https://github.com/shuhei1101/mindstella/issues/796): [#795](https://github.com/shuhei1101/mindstella/pull/795) は、mdmark の選んだ箇所のボタン（[shuhei1101/mdmark#888](https://github.com/shuhei1101/mdmark/issues/888)）が入る前に、テスト用の差し替えで検索のボタンを作った。mdmark v0.16.0 にこの機能が入った。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
