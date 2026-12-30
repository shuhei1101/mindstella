#!/bin/sh
set -eu

# shellcheck source=docs/pr/1122/反映作業/gh_api.sh
. "$(dirname "$0")/../gh_api.sh"
REPO=shuhei1101/mindstella
# Web サイトの URL を GH_BODY に取得する（設定されていなければ空）
read_homepage() {
  gh_read "repos/$REPO" --jq '.homepage // ""'
}

# リポジトリの設定を読み取れるか
read_homepage || gh_fail "Web サイトの URL"
echo "Web サイトの URL（$GH_BODY）: ok"

# 管理者の権限があるか（設定の変更に要る）
gh_check_permission admin "管理者の権限"
