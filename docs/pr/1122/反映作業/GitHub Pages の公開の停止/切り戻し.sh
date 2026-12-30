#!/bin/sh
set -eu

# shellcheck source=docs/pr/1122/反映作業/gh_api.sh
. "$(dirname "$0")/../gh_api.sh"
REPO=shuhei1101/mindstella
# 公開の状態を GH_BODY に取得する（公開中は「ブランチ:フォルダ」、停止済みは none）
read_pages() {
  if gh_read "repos/$REPO/pages" --jq '.source.branch + ":" + .source.path'; then return 0; fi
  [ "$status" = "404" ] || return 1
  GH_BODY=none
}

# 除外の設定が develop に無い（マージの後）: 内部の設計書が公開されるため、再開しない
gh_read "repos/$REPO/contents/docs/_config.yml?ref=develop" --jq .name || gh_fail "除外の設定の確認"
echo "除外の設定の確認: ok"

# 既に公開中か
read_pages || gh_fail "公開の再開"
if [ "$GH_BODY" = "develop:/docs" ]; then
  echo "公開の再開: skipped"
  exit 0
fi

# 停止する前の配信元（develop の docs/）で公開を再開する
gh_write read_pages develop:/docs -X POST "repos/$REPO/pages" -f 'source[branch]=develop' -f 'source[path]=/docs' || gh_fail "公開の再開"
echo "公開の再開: changed"
