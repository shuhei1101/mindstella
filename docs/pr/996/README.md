# 単語の一括置換で意味が変わったコメント・docstring・設計書の記述を、動作に合う単語に修正する

## 概要

単語の一括置換で意味が変わったコメント・docstring・設計書の記述を、コードの動作に合う単語に修正する。

## 背景

[Issue #992](https://github.com/shuhei1101/mindstella/issues/992) の要望で、[#988](https://github.com/shuhei1101/mindstella/pull/988) の作業中に見つけた対象外の逸脱である。
[#745](https://github.com/shuhei1101/mindstella/pull/745) でコメントの単語を規約の対応表に合わせて置き換えた際に、文としては読めるが動作と違う意味の記述が残った。
設計書とガイドにも、[#640](https://github.com/shuhei1101/mindstella/pull/640) の置き換えなどで入った同じ型の記述がある。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
| [サーバー](./サーバー.mark.md) | サーバーの計画書 |
