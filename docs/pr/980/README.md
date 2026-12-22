# 次の Sprint の 2 件の束（書き換えの通知の再接続後の状態のバー・テストの関連が指すコードの管理用の YAML の行）

## 概要

利用者がプレビューを開いている間に接続が切れても、再接続の後に、MindStella のセッションの状態のバーと重なった ID の通知が今の状態で表示されるようにする。あわせて、テストの関連が指すコードの行を管理用の YAML に追加する。

## 背景

束の親 [Issue #979](https://github.com/shuhei1101/mindstella/issues/979) の要望で、子 Issue 2 件を対応する。

- [#973](https://github.com/shuhei1101/mindstella/issues/973): [#971](https://github.com/shuhei1101/mindstella/pull/971) の現状調査で見つけた不具合。画面は再接続の時点で記録のみを再取得し、サーバーは切断の間の変化を通知しない。
- [#935](https://github.com/shuhei1101/mindstella/issues/935): [ai-monitor#3699](https://github.com/shuhei1101/ai-monitor/issues/3699) の、索引に無い ID を指す関連を配布先ごとに解消する作業。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
| [サーバー](./サーバー.mark.md) | サーバーの計画書 |
