# 反映作業の疎通確認で、常駐サーバーが前提の commit を含むコードで動いているかを確認する

## 概要

反映作業の疎通確認が、MindStella の常駐サーバーがインストールしたプラグインと同じコードで動いているかを確認し、古いコードなら `failed` で止めて起動し直しを促せるようになる。

## 背景

[Issue #831](https://github.com/shuhei1101/mindstella/issues/831) の要望。

- [#827](https://github.com/shuhei1101/mindstella/pull/827) のマージの前の反映作業『本物のclaude-balancerで取り込みの確認』が、確認の工程で止まった（[tester の報告](https://github.com/shuhei1101/mindstella/issues/826#issuecomment-7598173971)）
- 常駐サーバーが [#819](https://github.com/shuhei1101/mindstella/pull/819) を含まないコードで動いていたが、疎通確認のスクリプトは `GET {MINDSTELLA_URL}/_admin/status` の 200 だけを確認していた
- SessionStart のフック（`ensure_server.py --hook`）は同じ違いを案内していたが、終了コード 0 で、スクリプトから判定に使用できない
- 関連: [#546](https://github.com/shuhei1101/mindstella/issues/546)（`server restart` の後の確認）・[#652](https://github.com/shuhei1101/mindstella/issues/652)（develop から配る間の反映作業の時期）

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と未確定の論点 |
| [サーバー](./サーバー.mark.md) | 常駐サーバーの起動の確認・起動のコマンドの計画書 |
