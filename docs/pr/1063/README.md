# 録音中に本文の `{autoplay}` の動画・音声が再生を始めないことを、mdmark の対応後の配布物で確認する

## 概要

録音中と一時停止の間に、本文へ `{autoplay}` を記載した動画・音声が画面に入っても再生を始めないことを、mdmark の対応後の配布物で確認する。

## 背景

[Issue #1060](https://github.com/shuhei1101/mindstella/issues/1060) の要望。
録音中の再生は、iPad の Safari で録音が途切れる原因になる。
mdmark v0.17.2 は、本文の自動再生に利用側の指定 `mediaAutoplay` を適用しないため、[#1059](https://github.com/shuhei1101/mindstella/pull/1059) では制約のみを記載した。
mdmark 側の対応は、[shuhei1101/mdmark#1093](https://github.com/shuhei1101/mdmark/pull/1093) で develop に入った。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | 設計書・結合テスト・テスト用の配布物の計画書 |
