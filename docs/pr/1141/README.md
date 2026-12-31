# 次の Sprint の 5 件の束（文字起こしの利用可否の確認の上限・Google Fonts の応答の遅れ・MCP サーバーの設計書と説明文の移行・開発ドキュメントのタブ）

## 概要

外部のサービスの停止・遅延で常駐サーバーと画面が止まらないようにし、MCP サーバーの説明文・設計書と開発ドキュメントのタブを knowledge の規約に合わせる。

## 背景

[Issue #1140](https://github.com/shuhei1101/mindstella/issues/1140) の要望。次の Sprint の 5 件を、1 つの作業 PR で対応する。

<!-- table: {"kind": "data"} -->

| 子 Issue | 起きていること |
| --- | --- |
| [#1134](https://github.com/shuhei1101/mindstella/issues/1134) | 待ち受けの無いポートへの接続が拒否されない環境で、利用可否の確認がスレッドを最大 90 秒占有する |
| [#1135](https://github.com/shuhei1101/mindstella/issues/1135) | 書体の CSS の応答が遅れると、画面が表示されず、結合テストも時間切れになる |
| [#1129](https://github.com/shuhei1101/mindstella/issues/1129) | MCP の説明文が Python のコードに直接記載されている |
| [#656](https://github.com/shuhei1101/mindstella/issues/656) | MCP サーバーの設計書が無く、エージェントフローが独自のスキーマに従っている |
| [#1133](https://github.com/shuhei1101/mindstella/issues/1133) | 開発ドキュメントのタブが 7 つあり、規約の 5 つに一致しない |

<!-- /table -->

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 子 Issue ごとの終了の条件・後の工程で決める論点・変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | 接続の待ちの上限・説明文の移行・MCP サーバーの設計書・配信の設定 |
| [プレビュー](./プレビュー.mark.md) | 書体の読み込みと、結合テストの差し替え |
| [プラグイン](./プラグイン.mark.md) | エージェントフローの書式・リポジトリの README |
| [反映作業](./反映作業/index.yaml) | 常駐サーバーの再起動 |
