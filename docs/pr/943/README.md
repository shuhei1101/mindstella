# 次の Sprint の 2 件の束（ルール索引の直コミット・画面の同じ構造の部品の共通化）

## 概要

ルール索引のエントリを `write_docs`・`delete_docs` で develop へ直コミットできるようにし、プレビューの画面で同じ構造を持つ部品を共通部品にまとめる。

## 背景

束の親 [Issue #942](https://github.com/shuhei1101/mindstella/issues/942) の要望で、子 Issue 2 件を対応する。

- [#940](https://github.com/shuhei1101/mindstella/issues/940): [shuhei1101/rule-inject#197](https://github.com/shuhei1101/rule-inject/issues/197) で、ルール索引のエントリの直コミットは project-index の書き込みで提供すると決まった。このリポジトリの `project-index.yaml` には、索引の配信と直コミットの設定が無い。
- [#897](https://github.com/shuhei1101/mindstella/issues/897): [#892](https://github.com/shuhei1101/mindstella/pull/892) で画面の部品を Mantine と CSS Modules に置き換え、部品の共通化は範囲外とした。確認のダイアログ・切り替え・マーカー・札が、同じ構造を部品ごとに実装している。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
