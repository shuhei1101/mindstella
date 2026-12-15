# 外部の資料に、Markdown・HTML でない文書（プロンプトの YAML など）を変換の結果で登録して表示できるようにする

## 概要

MindStella のセッションが、ほかの配信元の YAML の文書（プロンプトテンプレートなど）を外部の資料として登録でき、利用者がプレビューで Markdown として参照できるようになる。

## 背景

[Issue #865](https://github.com/shuhei1101/mindstella/issues/865) の要望。
外部の資料の登録（`register_external_doc`。[#836](https://github.com/shuhei1101/mindstella/issues/836) の作業 [#837](https://github.com/shuhei1101/mindstella/pull/837) で追加）は `path` に `.md`・`.html` を求め、本文に project-index の文書の取得の `body`（文字列）を前提にしている。
aituber のプロンプトテンプレート（`content/prompts/node/script-extraction.yaml`）は、文書の取得の `body` が `null` で、変換の結果を `markdown` で返却するため、登録すると `ArgumentError` で断られる。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | 常駐サーバーの計画書 |
| [プレビュー](./プレビュー.mark.md) | React の画面の計画書 |
