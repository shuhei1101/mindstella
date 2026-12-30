#!/bin/sh
set -eu

# shellcheck source=docs/pr/1122/反映作業/gh_api.sh
. "$(dirname "$0")/../gh_api.sh"
REPO=shuhei1101/mindstella
# Web サイトの URL を GH_BODY に取得する（設定されていなければ空）
read_homepage() {
  gh_read "repos/$REPO" --jq '.homepage // ""'
}

read_homepage || gh_fail "Web サイトの URL"
if [ -z "$GH_BODY" ]; then
  echo "Web サイトの URL（空）: ok"
else
  echo "Web サイトの URL（$GH_BODY）: failed"
  exit 1
fi
