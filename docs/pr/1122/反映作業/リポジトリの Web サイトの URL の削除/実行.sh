#!/bin/sh
set -eu

# shellcheck source=docs/pr/1122/反映作業/gh_api.sh
. "$(dirname "$0")/../gh_api.sh"
REPO=shuhei1101/mindstella
# Web サイトの URL を GH_BODY に取得する（設定されていなければ空）
read_homepage() {
  gh_read "repos/$REPO" --jq '.homepage // ""'
}
# 停止した公開サイトの URL
OLD_URL=https://shuhei1101.github.io/mindstella/

# 前提確認
if [ $# -gt 1 ] || { [ $# -eq 1 ] && [ "$1" != "--dry-run" ]; }; then
  echo "前提確認: failed"
  exit 1
fi
read_homepage || gh_fail "前提確認"
current=$GH_BODY
# 公開サイトの URL でも空でもない: ほかの変更で設定された URL のため、削除しない
if [ -n "$current" ] && [ "$current" != "$OLD_URL" ]; then
  echo "前提確認: failed"
  echo "公開サイトと異なる URL が設定されています: $current"
  exit 1
fi
echo "前提確認: ok"

# 計画（--dry-run もここを通る）
if [ -z "$current" ]; then
  echo "URL の削除: skipped"
  exit 0
fi
echo "--- repos/$REPO homepage"
echo "-$current"
echo "+"
if [ "${1:-}" = "--dry-run" ]; then
  echo "URL の削除: changed"
  exit 0
fi

# 適用
gh_write read_homepage "" -X PATCH "repos/$REPO" -f homepage= || gh_fail "URL の削除"
echo "URL の削除: changed"
