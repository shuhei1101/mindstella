# 結合テスト test_open_latest のスクロールの位置の確認を、位置が止まるまで待つ確認にする

## 概要

結合テスト `test_open_latest` が、並列の全件実行でも最新の書き込みへのスクロールの位置を誤って fail しないようにする。

## 背景

[Issue #861](https://github.com/shuhei1101/mindstella/issues/861) の不具合。結合テスト（フロント）（TL-4）を並列数 4 で全件実行したとき、`tests/integration/preview/test_spa_thread_screen.py::test_open_latest[chromium]` が `assert placed` で fail した（1743 件中この 1 件だけ。同じ commit で単独実行すると 3 回とも pass）。
最新の書き込みにフォーカスが当たった直後に、書き込みの一覧のスクロールの位置を 1 回だけ評価しており、スクロールが止まる前に評価されている。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書（結合テストの修正） |
