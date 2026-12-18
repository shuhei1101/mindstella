#!/usr/bin/env bash
# 検証用の配布物を作る。A: 配布物のみの npm パッケージ（npm pack）。B: 配布物のみの orphan ブランチ（bare リポジトリ）
# 使い方: prepare.sh {mdmark のクローン} {作業フォルダ}
set -euo pipefail

MDMARK="$1"
WORK="$2"
rm -rf "$WORK"
mkdir -p "$WORK/src" "$WORK/npm" "$WORK/gh"

git -C "$MDMARK" fetch -q origin develop
DEVELOP_SHA="$(git -C "$MDMARK" rev-parse origin/develop)"
git -C "$MDMARK" archive origin/develop dist LICENSE | tar -x -C "$WORK/src"

# 配布物の CSS が持つバージョン表記（例 v0.15.0+develop.f303255）から、npm のプレリリースのバージョンを作る
STAMP="$(grep -o 'mdmark-version:"[^"]*"' "$WORK/src/dist/index.css" | head -1 | sed 's/.*:"v\{0,1\}\([^"]*\)"/\1/')"
VERSION="${STAMP/+/-}"
echo "develop の SHA: $DEVELOP_SHA"
echo "配布物のバージョン表記: $STAMP → npm のバージョン: $VERSION"

# 測る: develop のツリー全体と dist のみ
echo "develop のツリー: $(git -C "$MDMARK" archive origin/develop | wc -c) バイト"
echo "develop の dist: $(git -C "$MDMARK" archive origin/develop dist | wc -c) バイト"

# A: 配布物のみの npm パッケージ
PKG="$WORK/pkg"
mkdir -p "$PKG"
cp -r "$WORK/src/dist" "$WORK/src/LICENSE" "$PKG/"
cat > "$PKG/package.json" <<EOF
{"name": "mdmark", "version": "$VERSION", "license": "MIT", "type": "module", "files": ["dist", "LICENSE"]}
EOF
(cd "$WORK/npm" && npm pack -q "$PKG" >/dev/null)
TGZ="$(ls "$WORK/npm"/*.tgz)"
echo "A: npm pack の tarball: $(stat -c %s "$TGZ") バイト"
mkdir -p "$WORK/npm/mdmark@$VERSION"
tar -xzf "$TGZ" -C "$WORK/npm/mdmark@$VERSION" --strip-components=1

# B: 配布物のみの orphan ブランチ
BARE="$WORK/bare.git"
git init -q --bare "$BARE"
CLONE="$WORK/clone"
git init -q "$CLONE"
git -C "$CLONE" checkout -q --orphan dist
cp -r "$WORK/src/dist" "$WORK/src/LICENSE" "$CLONE/"
git -C "$CLONE" add -A
git -C "$CLONE" -c user.name=poc -c user.email=poc@example.invalid commit -q -m "配布物（develop $DEVELOP_SHA）"
git -C "$CLONE" push -q "$BARE" dist
DIST_SHA="$(git -C "$BARE" rev-parse dist)"
echo "B: orphan ブランチの git archive: $(git -C "$BARE" archive dist | wc -c) バイト（SHA $DIST_SHA）"
mkdir -p "$WORK/gh/shuhei1101/mdmark@$DIST_SHA"
git -C "$BARE" archive dist | tar -x -C "$WORK/gh/shuhei1101/mdmark@$DIST_SHA"

# 偽の npm registry と GitHub API の応答
mkdir -p "$WORK/api"
printf '{"name":"mdmark","dist-tags":{"develop":"%s"}}' "$VERSION" > "$WORK/api/registry-mdmark.json"
printf '{"name":"dist","commit":{"sha":"%s"}}' "$DIST_SHA" > "$WORK/api/github-branch-dist.json"
