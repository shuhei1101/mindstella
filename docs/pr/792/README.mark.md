# 画面設計書・部品設計書を design-schemas/v12 の欄で記載し直し、気づいた設計の漏れを実装とテストまで修正する

## 概要

プレビューの全ての画面設計書・部品設計書を knowledge の design-schemas/v12 の画面設計・部品設計のスキーマで記載し直し、記載し直す途中で気づいた設計の漏れ・誤りを実装とテストまで修正する。

## 背景

[Issue #741](https://github.com/shuhei1101/mindstella/issues/741) の要望。
knowledge の [shuhei1101/knowledge#602](https://github.com/shuhei1101/knowledge/issues/602)（作業 PR [shuhei1101/knowledge#605](https://github.com/shuhei1101/knowledge/pull/605)）で、画面設計・部品設計のスキーマに、規約にあるのに記載する欄が無かった決まりの欄が追加された。
このリポジトリの `schemas/screen.schema.yaml`・`schemas/component.schema.yaml` は新規の欄を持たず、画面設計書・部品設計書も旧来の書式（`io` の値が日本語 等）のまま。
依存の [#737](https://github.com/shuhei1101/mindstella/issues/737)（表・ボード・図・コメントの部品の置き換え）は [#742](https://github.com/shuhei1101/mindstella/pull/742) でマージ済み。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
