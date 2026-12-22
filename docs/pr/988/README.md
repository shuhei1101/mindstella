# 次の Sprint の 2 件の束（コードのコメントに残る単語の一括置換の跡の修正・モジュール構成の設計書の追加）

## 概要

コードのコメント・docstring を日本語として読める状態に戻し、設計書が無い画面のコードにモジュール構成の設計書を作成する。

## 背景

束の親 [Issue #987](https://github.com/shuhei1101/mindstella/issues/987) の要望で、子 Issue 2 件を対応する。
どちらも [#980](https://github.com/shuhei1101/mindstella/pull/980) のレビューで報告された、対象外の逸脱である。

- [#981](https://github.com/shuhei1101/mindstella/issues/981): [#745](https://github.com/shuhei1101/mindstella/pull/745) でコメントの単語を規約の対応表に合わせて置き換えた際に、名詞の位置へ動詞の連用形が入った。
- [#983](https://github.com/shuhei1101/mindstella/issues/983): [#742](https://github.com/shuhei1101/mindstella/pull/742) で追加した `comment-scope.tsx` に、モジュール構成の設計書が作成されなかった。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
| [サーバー](./サーバー.mark.md) | サーバーの計画書 |
