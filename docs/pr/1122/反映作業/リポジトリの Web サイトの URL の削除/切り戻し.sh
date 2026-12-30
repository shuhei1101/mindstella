#!/bin/sh
set -eu

# shellcheck source=docs/pr/1122/反映作業/gh_api.sh
. "$(dirname "$0")/../gh_api.sh"
REPO=shuhei1101/mindstella
# Web サイトの URL を GH_BODY に取得する（設定されていなければ空）
read_homepage() {
  gh_read "repos/$REPO" --jq '.homepage // ""'
}
# 削除する前の URL
OLD_URL=https://shuhei1101.github.io/mindstella/

read_homepage || gh_fail "Web サイトの URL"
if [ "$GH_BODY" = "$OLD_URL" ]; then
  echo "URL の書き戻し: skipped"
  exit 0
fi
# 空でない: ほかの変更で設定された URL のため、上書きしない
if [ -n "$GH_BODY" ]; then
  echo "URL の書き戻し: failed"
  echo "別の URL が設定されています: $GH_BODY"
  exit 1
fi
gh_write read_homepage "$OLD_URL" -X PATCH "repos/$REPO" -f "homepage=$OLD_URL" || gh_fail "URL の書き戻し"
echo "URL の書き戻し: changed"
