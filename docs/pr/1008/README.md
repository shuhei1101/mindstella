# 左右に並べる差分表示の記載を今の画面に合わせ、結合テスト 2 件を Ubuntu のシステムの Python でも pass させる

## 概要

削除済みの左右に並べる差分表示を前提にした記載を今の画面に合わせ、常駐サーバーの起動の結合テスト 2 件を、Ubuntu のシステムの Python の仮想環境でも pass させる。

## 背景

[Issue #1007](https://github.com/shuhei1101/mindstella/issues/1007) の要望で、次の 2 件をまとめて対応する。

- [#1002](https://github.com/shuhei1101/mindstella/issues/1002): [#667](https://github.com/shuhei1101/mindstella/pull/667) で本文の差分の切り替えを「描いた結果」と「原文の差分」に置き換えた後も、置き換え前の記載が設計書などに残っている
- [#995](https://github.com/shuhei1101/mindstella/issues/995): システムの Python が標準ライブラリのフォルダに `sitecustomize.py` を持つため、テストが仮想環境に配置した `sitecustomize.py` が読み込まれない

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
| [サーバー](./サーバー.mark.md) | サーバーの計画書 |
