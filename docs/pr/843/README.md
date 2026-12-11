# 次の Sprint の束（検証の一時の常駐サーバーの隔離・反映作業の疎通確認の決まり）

## 概要

検証や反映作業で一時の状態のフォルダで起動した常駐サーバーが、本物のワークスペースを配信・変更しないようにし、反映作業の疎通確認で実行が使用するクライアントの呼び出しと結果の読み取りまで実行する決まりを AI Monitor へ起票する。

## 背景

[#842](https://github.com/shuhei1101/mindstella/issues/842) の束（子: [#841](https://github.com/shuhei1101/mindstella/issues/841)・[#840](https://github.com/shuhei1101/mindstella/issues/840)・[#839](https://github.com/shuhei1101/mindstella/issues/839)）。
作業 PR [#837](https://github.com/shuhei1101/mindstella/pull/837) のマージの前の反映作業「本物の配信元で外部の資料の確認」が、一時の常駐サーバーによる本物のワークスペースの配信（#840）と、疎通確認で実行していなかったクライアントの呼び出し（#839）で止まった。
#841 の打ち切りの秒数は #837 で 60 秒に修正済みのため、束から除外する（`requirements.yaml` のスコープ外）。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | サーバーの計画書 |
