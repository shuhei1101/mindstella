# 最新の値を ref に記録する 6 か所の実装を、共通のフック useLatest へ置き換える

## 概要

イベントの中で最新の値を参照するための同じ実装 6 か所を、共通のフック `useLatest` の呼び出しへ置き換える。動作は変えない。

## 背景

[Issue #1056](https://github.com/shuhei1101/mindstella/issues/1056) の要望。
`useRef` と `useEffect` で値を記録する同じ実装が、フロントエンドの 6 か所に残っている。

関連する変更は次のとおり。

- [#1055](https://github.com/shuhei1101/mindstella/pull/1055): `useLatest` を追加した。既存の 6 か所の置き換えはスコープ外とした
- [#788](https://github.com/shuhei1101/mindstella/issues/788): `use-voice-input.ts` を変更する可能性がある（停止中）

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | 6 か所の置き換えの計画書 |
