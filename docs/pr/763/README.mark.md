# MindStella のセッションのアカウントを画面から指定し直し、そのアカウントで再起動できるようにする

## 概要

利用者が、MindStella のセッションが使用中のアカウントを画面で確認し、切り替え先のアカウントを入力してそのアカウントで再起動できるようにする。

## 背景

[Issue #758](https://github.com/shuhei1101/mindstella/issues/758) の要望。
利用者は特定のアカウントを MindStella 専用にしているが、MindStella だけでは週の利用枠を使い切れない。
週の終わりが近づいたら MindStella のセッションを週の終わりがまだ先のアカウントへ移し、途中まで使ったアカウントは AI Monitor などに回したい。

今は、アカウントをセッションの作成（[#556](https://github.com/shuhei1101/mindstella/issues/556)）で指定して状態の `specified_account` に記録するだけで、起動した後に指定し直す手段が無い。
再起動はアカウントを受け取らず、別のアカウントへ移るには利用枠のしきい値・利用上限での自動の切り替え（[#588](https://github.com/shuhei1101/mindstella/issues/588)）を待つしかない。
後続は [shuhei1101/aituber#337](https://github.com/shuhei1101/aituber/issues/337)。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と後の工程で決める論点 |
| [サーバー](./サーバー.mark.md) | 再起動の API・指定したアカウントの保持と参照の計画書 |
| [プレビュー](./プレビュー.mark.md) | 使用中のアカウントと切り替えの操作の画面の計画書 |
