# 次の Sprint の 4 件の束（結合テスト（フロント）の並列実行・パネルの重なりと幅の上限・test_restart_session.py の不安定・表から用語集への登録）

## 概要

次の Sprint の未着手の 4 件（#612・#746・#748・#221）を 1 つの作業 PR で対応する。

## 背景

[Issue #751](https://github.com/shuhei1101/mindstella/issues/751) は、task-planner が次の Sprint の未着手の行をまとめた束の親。子ごとの要望と終了の条件は [要件](./要件.mark.md) に並べる。

- [#612](https://github.com/shuhei1101/mindstella/issues/612): テスト実行方法の層『結合テスト（フロント）』（TL-4）の全件を直列で実行していて、Linux 側でも 67 分かかる。常駐サーバーの fixture `mcp_server` も、pytest の並びで 1 ファイルに何度も起動し直している
- [#746](https://github.com/shuhei1101/mindstella/issues/746): 左のパネルと詳細パネルの幅の上限が表示の幅の 2/3 で、重なったときは左のパネルが常に前面に出る（[#725](https://github.com/shuhei1101/mindstella/issues/725) の後続）
- [#748](https://github.com/shuhei1101/mindstella/issues/748): 結合テスト `tests/integration/server/test_restart_session.py` が、実行ごとに違うテストで fail する（[#745](https://github.com/shuhei1101/mindstella/pull/745) のスコープ外から起票）
- [#221](https://github.com/shuhei1101/mindstella/issues/221): 資料にスキルの一覧のような表を記載すると、同じ中身を用語集にも 1 件ずつ登録し直すことになる

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 子 Issue ごとの要望と終了の条件 |
| [プレビュー](./プレビュー.mark.md) | パネルの重なりと幅の上限・結合テスト（フロント）の並列実行の計画書 |
| [サーバー](./サーバー.mark.md) | test_restart_session.py の不安定・表から用語集への登録の計画書 |
