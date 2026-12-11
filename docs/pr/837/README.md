# ほかのリポジトリの文書をワークスペースの資料として登録し、お気に入り・コメント・直コミットでの修正をできるようにする

## 概要

利用者が、ほかの project-index の配信元の特定のブランチの文書をワークスペースの資料として登録し、MindStella の画面で参照・お気に入り・コメントでき、コメントを受けた AI が直コミットで修正できるようになる。

## 背景

束 [#836](https://github.com/shuhei1101/mindstella/issues/836) の子 [#813](https://github.com/shuhei1101/mindstella/issues/813) の要望。
aituber の台本を aituber のリポジトリの Markdown で持つことにし（[shuhei1101/aituber#479](https://github.com/shuhei1101/aituber/issues/479)）、台本作成と動画作成の両方のワークスペースから同じ台本を参照・修正したい。
今の資料の画面はそのワークスペースの資料だけを表示し、ワークスペースの外部の文書へは画面からコメントできない。
同じ束の子 [#227](https://github.com/shuhei1101/mindstella/issues/227) は、ユーザーが close を指示しているためスコープ外にしている（[要件](./要件.mark.md)）。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [サーバー](./サーバー.mark.md) | 常駐サーバーの計画書 |
| [プレビュー](./プレビュー.mark.md) | React の画面の計画書 |
