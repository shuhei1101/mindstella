# 次の Sprint の 3 件の束（見出しへの移動での画面のずれ・MCP のツールの注釈・モックのリンク切れ）

## 概要

見出しへ移動しても画面の外枠がずれないようにし、MCP のツールに注釈を付け、`docs/mock/` のスタイルシートのリンク切れを解消する。

## 背景

[Issue #1145](https://github.com/shuhei1101/mindstella/issues/1145) の要望。次の Sprint の 3 件を、1 つの作業 PR で対応する。

<!-- table: {"kind": "data"} -->

| 子 Issue | 起きていること |
| --- | --- |
| [#1143](https://github.com/shuhei1101/mindstella/issues/1143) | 本文の見出しへ移動すると、画面の外枠もスクロールされ、ヘッダーとタブが画面の外へ移動する |
| [#1142](https://github.com/shuhei1101/mindstella/issues/1142) | MCP サーバー `mindstella` のツール 38 件に、読み取りのみ・破壊的の注釈が無い |
| [#1139](https://github.com/shuhei1101/mindstella/issues/1139) | `docs/mock/` の HTML 236 件が、React への移行で削除されたスタイルシートを参照している |

<!-- /table -->

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 子 Issue ごとの終了の条件・後の工程で決める論点・変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | スクロール領域の修正と、モックの扱い |
| [サーバー](./サーバー.mark.md) | MCP のツールの注釈 |
| [反映作業](./反映作業/index.yaml) | 常駐サーバーの再起動 |
