# 端末の負荷が高い間も、ストーリーの操作（play）を時間切れで fail させない

## 概要

端末の負荷が高い間も、Storybook のストーリーの操作（`play`）が待ちの上限を超えず、結合テスト（フロント）が pass するようにする。

## 背景

[Issue #1061](https://github.com/shuhei1101/mindstella/issues/1061) の要望。[#1057](https://github.com/shuhei1101/mindstella/pull/1057) の結合テストの全件実行（並列数 4、終了直後の負荷平均 40）で、`test_link_cells_label` の 2 件が fail し、単独の再実行では pass した。
単体テストの待ちの上限は [#963](https://github.com/shuhei1101/mindstella/pull/963) で設定したが、Storybook は対象外だった。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と、待ちの上限の由来 |
| [プレビュー](./プレビュー.mark.md) | Storybook の設定・ストーリーの操作・結合テストの計画書 |
