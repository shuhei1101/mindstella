# 常駐サーバー再起動後の画面 URL の 404 と、jsDelivr の上限による mdmark の取得失敗を修正する

## 概要

常駐サーバーが起動し直した後も、前に示したワークスペースの画面の URL をそのまま開けるようにする。
配る書き出し・画面・Storybook が、jsDelivr の 50 MB の上限に掛からず mdmark の配布物を取得できるようにする。

## 背景

束の親 [Issue #899](https://github.com/shuhei1101/mindstella/issues/899) の要望で、子 Issue 2 件を対応する。

- [#890](https://github.com/shuhei1101/mindstella/issues/890): 常駐サーバーは配っているワークスペースの一覧をメモリにのみ持ち、起動し直すと全ての `/w/{workspace}/` が 404「配っていないワークスペースです」になる。作成時の URL を持ち続けて管理画面に出す別のツールから開くと、404 になる。
- [#896](https://github.com/shuhei1101/mindstella/issues/896): jsDelivr が mdmark の配布物（`gh/shuhei1101/mdmark@{ref}/dist/`）を 50 MB の上限の 403 で返却し、配る書き出しが `DownloadFailedError` で止まり、画面が本文を描けない。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | サーバーの計画書 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
