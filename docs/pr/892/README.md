# 画面の UI 部品とスタイルを Mantine に置き換える

## 概要

プレビューの React の画面の UI 部品とスタイルを、knowledge の規約のとおり Mantine の部品と Mantine の仕組み（テーマ・CSS Modules）に置き換える。

## 背景

[Issue #882](https://github.com/shuhei1101/mindstella/issues/882) の要望。
[shuhei1101/knowledge#675](https://github.com/shuhei1101/knowledge/issues/675)（[PR #676](https://github.com/shuhei1101/knowledge/pull/676)）で、React の画面の UI 部品の優先順を「mdmark の部品 → Mantine → Mantine に無い部品だけ別の手段」に、スタイルを Mantine の仕組み 1 つに書き換えた。
今の画面は、[#365](https://github.com/shuhei1101/mindstella/issues/365)・[#366](https://github.com/shuhei1101/mindstella/issues/366)・[#367](https://github.com/shuhei1101/mindstella/issues/367) で入れた Tailwind・shadcn/ui（Base UI バージョン）で組んでいる。
表・ボード・図・コメントは [#737](https://github.com/shuhei1101/mindstella/issues/737) で mdmark の部品へ置き換え済み。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
