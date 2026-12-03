# 録音中・文字起こし中にページが読み込み直されたときの記録を残し、読み込み直しと送信されない件の原因を特定して取り除く

## 概要

録音中・文字起こし中にページが読み込み直されたとき、次に開いた後で原因を調べられる記録を残す。
記録から原因を特定し、MindStella で取り除ける原因を取り除く。

## 背景

[#781](https://github.com/shuhei1101/mindstella/issues/781) の要望。
[#774](https://github.com/shuhei1101/mindstella/issues/774)（録音中に操作していないのにページの読み込み直しが走る）と [#776](https://github.com/shuhei1101/mindstella/issues/776)（文字起こし中に別の資料・別のタブへ移ると送信されない）は、作業 PR [#778](https://github.com/shuhei1101/mindstella/pull/778) で原因を再現できず、推定（iPad の Safari が裏に回したタブを破棄して開き直す）のままマージした。
[#778](https://github.com/shuhei1101/mindstella/pull/778) で録音を 1 秒ごとに IndexedDB へ残し、読み込み直した後に戻せるようにしたので、録音を失う困りごとは解消したが、原因は残っている。
利用者が [PR #778 の確認事項](https://github.com/shuhei1101/mindstella/pull/778#discussion_r4758853304) で、原因の特定をこの Issue に分け、次に起きたときの記録を残せるようにすると決めた（案 A）。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [プレビュー](./プレビュー.mark.md) | 読み込み直しの記録の採取・原因の特定と修正の計画書 |
| [サーバー](./サーバー.mark.md) | 画面が送信する記録の受け付けと保存の計画書 |
