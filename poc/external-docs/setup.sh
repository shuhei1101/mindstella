#!/usr/bin/env bash
# PoC 用の一時の Git の配信元（origin のベアリポジトリ・main・確認用のブランチ・ワークツリー）を作る
set -euo pipefail
T=/home/shuhei2441/repo/tmp/poc-external-docs
rm -rf "$T"; mkdir -p "$T"; cd "$T"
git init -q --bare -b main origin.git
git clone -q origin.git repo; cd repo
git checkout -q -b main
mkdir -p docs schemas
cat > schemas/files.schema.json <<'J'
{"$schema":"https://json-schema.org/draft/2020-12/schema","type":"object","required":["files"],"properties":{"files":{"type":"array","items":{"type":"object","required":["path","name","description"],"additionalProperties":false,"properties":{"path":{"type":"string"},"name":{"type":"string"},"description":{"type":"string"}}}}}}
J
cat > docs/files.yml <<'Y'
files:
  - path: guide.md
    name: 確認用のガイド
    description: PoC で外部の資料として登録する確認用の文書。
Y
printf '# 確認用のガイド\n\nmain の本文。\n' > docs/guide.md
cat > project-index.yaml <<'Y'
version: '3'
name: poc-external-docs
description: PoC 用の一時の配信元
default_ref: main
worktrees: [".claude/worktrees/*"]
direct_commit:
  branch: main
  branches: ["poc-*"]
  kinds:
    - id: docs
documents:
  - id: docs
    title: 文書
    paths: [docs/files.yml]
    records: files
    body_file: path
    schema: schemas/files.schema.json
    metadata:
      name: name
      description: description
Y
printf '.claude/\n' > .gitignore
git add -A; git -c user.name=poc -c user.email=poc@example.invalid commit -qm main; git push -q origin main
# poc-external: 直コミットを許可しワークツリーあり / other-branch: branches[] の外 / poc-noworktree: ワークツリーなし
for b in poc-external other-branch poc-noworktree; do
  git checkout -q -b "$b" main
  printf "# 確認用のガイド\n\n%s の本文。\n" "$b" > docs/guide.md
  git -c user.name=poc -c user.email=poc@example.invalid commit -qam "$b"; git push -q origin "$b"
done
git checkout -q main
git worktree add -q .claude/worktrees/poc-external poc-external
git worktree add -q .claude/worktrees/other-branch other-branch
