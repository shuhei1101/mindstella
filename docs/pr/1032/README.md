# 現在の Sprint の 6 件の束（ローカルルールのペインの重なり順・左のパネルの後ろの inert・ドロワーと左のパネルの排他・編集の取り消し後のフォーカス・ID のツールチップの Esc・必須の表示）

## 概要

プレビューの利用者が、左のパネル・絞り込みのドロワー・ローカルルールのペインを重ねて開いた場合も、前面の部品だけをキーボードとマウスで操作できるようにする。
編集を取り消した後のフォーカスと、ID のツールチップを閉じる Esc の動作を設計書に合わせ、必須の表示を規約の `*` に統一する。

## 背景

束の親 [Issue #1031](https://github.com/shuhei1101/mindstella/issues/1031) の要望で、子 Issue 6 件に対応する。

- [#1027](https://github.com/shuhei1101/mindstella/issues/1027)・[#1025](https://github.com/shuhei1101/mindstella/issues/1025)・[#1026](https://github.com/shuhei1101/mindstella/issues/1026): [#1024](https://github.com/shuhei1101/mindstella/pull/1024) のレビューで見つかった、対象外の不具合と設計書からの逸脱
- [#1029](https://github.com/shuhei1101/mindstella/issues/1029)・[#1030](https://github.com/shuhei1101/mindstella/issues/1030): [#1024](https://github.com/shuhei1101/mindstella/pull/1024) の作業中に見つかった、develop にある不具合
- [#1028](https://github.com/shuhei1101/mindstella/issues/1028): [shuhei1101/knowledge#789](https://github.com/shuhei1101/knowledge/issues/789) の作業中に見つかった、規約『必須フィールド表示』からの逸脱

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | 重なり順・inert・排他・フォーカス・Esc・必須の表示の計画書 |
