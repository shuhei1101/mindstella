# 記録の種類と状態の一覧・常駐サーバーの既定のポートを 1 か所の定義から参照し、ずれをテストで検知する

## 概要

開発者が、記録の種類を追加・変更するときと常駐サーバーの既定のポートを変えるときに、1 か所の定義だけを変えればよくなる。定義と、定義を参照できない場所のずれは単体テストで検知する。

## 背景

束の親 [Issue #853](https://github.com/shuhei1101/mindstella/issues/853) の要望で、子は [#847](https://github.com/shuhei1101/mindstella/issues/847)（記録の種類と状態の一覧）と [#849](https://github.com/shuhei1101/mindstella/issues/849)（常駐サーバーの既定のポート）。どちらも [#846](https://github.com/shuhei1101/mindstella/pull/846) の点検で見つけた。

記録の種類・ID の頭の文字・画面の名前・状態の一覧を、Python（`kinds.py`・`store.py` ほか）・スキーマ・`frontend/openapi.yaml`・画面（`records.ts` ほか）・設計書が別々に持ち、種類の名前も単数形と複数形に分かれている。常駐サーバーの既定のポート `8784` は 4 つの Python のモジュールと `.mcp.json` が別々に持ち、project-index の既定のポートの定数と同じ `DEFAULT_PORT` の名前を使用している。どちらも一致を確認するテストは無い。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [サーバー](./サーバー.mark.md) | Python（`scripts/`）・スキーマ（`schemas/`）・移し替えの手順の計画書 |
| [プレビュー](./プレビュー.mark.md) | 画面（`frontend/`）と `frontend/openapi.yaml` の計画書 |
| [プラグイン](./プラグイン.mark.md) | `.mcp.json` の既定のポートの計画書 |
