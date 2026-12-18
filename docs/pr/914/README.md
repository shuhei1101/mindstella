# mdmark_ref.py・test_preview_serve.py の basedpyright 型違反を解消し、preview-shell 単体テストの時間切れと偽タイマーの引き継ぎを修正する

## 概要

今の Sprint の 2 件（束 #913）を 1 つの作業 PR で対応する。
develop の lint（`basedpyright`）の違反を 0 件にし、frontend の単体テストの全件実行で `preview-shell.test.tsx` が時間切れと偽のタイマーの引き継ぎで fail しないようにする。

## 背景

[Issue #913](https://github.com/shuhei1101/mindstella/issues/913) の要望（子は [#909](https://github.com/shuhei1101/mindstella/issues/909)・[#910](https://github.com/shuhei1101/mindstella/issues/910)）。

| 子 | 背景 |
| --- | --- |
| #909 | [#900](https://github.com/shuhei1101/mindstella/pull/900) で追加した `mdmark_ref.py` と `test_preview_serve.py` に `basedpyright` の違反が 6 件あり、develop から作る作業 PR の lint の層が fail する（[#906](https://github.com/shuhei1101/mindstella/pull/906) のスコープ外から起票） |
| #910 | `preview_shell_when_voice_stalled` が 5000ms の時間切れで fail し（[#892](https://github.com/shuhei1101/mindstella/pull/892) のログでは 1449ms で pass）、偽のタイマーを戻さないまま後ろのテストへ進むため、全件実行では後ろの 6 件も fail する（[#906](https://github.com/shuhei1101/mindstella/pull/906) のスコープ外から起票） |

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書（#910） |
| [サーバー](./サーバー.mark.md) | サーバーの計画書（#909） |
