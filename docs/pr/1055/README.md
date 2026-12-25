# 表示中の文書と関係しない記録・コメントの変更では、開いている本文を再描画しない

## 概要

プレビューで文書を開いている間に、その文書と関係しない記録・コメントが変わっても、本文と再生中の動画・音声がそのまま残るようにする。

## 背景

[Issue #1054](https://github.com/shuhei1101/mindstella/issues/1054) の要望。
今は、記録かスレッドが変わるたびに本文全体を再描画し、動画・音声の読み込みもやり直す。
iPad で動画の多い文書の操作が重い件（[mdmark#1084](https://github.com/shuhei1101/mdmark/issues/1084)）の調査で見つかった。

関連する変更は次のとおり。

- [#946](https://github.com/shuhei1101/mindstella/issues/946): 本文の再描画の条件から mermaid の状態を除外した
- [#933](https://github.com/shuhei1101/mindstella/issues/933): 再描画の後に、表とタブの状態を復元する
- [#791](https://github.com/shuhei1101/mindstella/issues/791): 再描画でスクロール位置を保つ

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | 再描画の条件と片付けの計画書 |
