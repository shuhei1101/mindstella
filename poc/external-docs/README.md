# 外部の資料の本文と変更の取得の PoC

1. `setup.sh` で一時の配信元を作る
2. 端末の設定を `settings.yaml.bak-{日時}` にバックアップし、mindstella の `project_index.add_source` で配信元 `poc-external-docs`（`direct_commit.write_api_kinds: [docs]`）を登録する
3. `PYTHONPATH=../../plugins/mindstella/skills/mindmap/scripts python3 verify.py`
4. `project_index.delete_source` で登録を削除し、バックアップと `diff` で一致することを確認する

`logs/run2.log` が成功条件の結果。`logs/run1-expected_version-missing.log` は直コミットが通らなかった回で、直コミット・変更の検知・反映までの時間・複数のワークスペースの確認が、直コミットが無いときに不合格になることの対照。
