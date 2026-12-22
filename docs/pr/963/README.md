# 端末の負荷が高い間も、フロントの単体テストの全件実行を時間切れで fail させない

## 概要

端末の負荷が高い間も、フロントの単体テスト（TL-2、Vitest）の全件実行が時間切れで fail しないようにする。

## 背景

[Issue #961](https://github.com/shuhei1101/mindstella/issues/961) の要望。
8 コアの端末で load average が 44〜82 の間、`npx vitest run` がテストの上限 5 秒の時間切れで fail する。
[Issue #910](https://github.com/shuhei1101/mindstella/issues/910) は同じ時間切れを `preview-shell.test.tsx` の 1 件のみで対応し、全体の上限と並列数は変更していない。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
