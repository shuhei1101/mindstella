// CSS Modules を postcss-preset-mantine と postcss-simple-vars で変換する。画面幅の区切りの変数は breakpoints.json の 1 か所から作る
import { readFileSync } from "node:fs";

import postcssPresetMantine from "postcss-preset-mantine";
import postcssSimpleVars from "postcss-simple-vars";

const breakpoints = JSON.parse(readFileSync(new URL("./frontend/src/shared/styles/breakpoints.json", import.meta.url), "utf8"));

export default {
  plugins: [
    postcssPresetMantine(),
    postcssSimpleVars({
      variables: Object.fromEntries(Object.entries(breakpoints).map(([key, value]) => [`mantine-breakpoint-${key}`, value])),
    }),
  ],
};
