// PoC: Storybook のストーリーの本文の領域を、幅ごとに撮る（#3）。引数: ポート 出力の接頭辞 [CSS を注入するファイル]
import { readFileSync } from "node:fs";

import { chromium } from "playwright";

const [port, prefix, injectFile] = process.argv.slice(2);
const VIEWPORTS = [
  { width: 1280, height: 800 },
  { width: 390, height: 844 },
];
const url = `http://127.0.0.1:${port}/iframe.html?id=poc-markdowncompare--fixed&viewMode=story`;

const browser = await chromium.launch();
for (const viewport of VIEWPORTS) {
  const page = await browser.newPage({ viewport });
  await page.goto(url, { waitUntil: "networkidle" });
  await page.waitForSelector("[data-testid=poc-body] .mdmark", { timeout: 60000 });
  await page.waitForSelector("[data-testid=poc-body] svg", { timeout: 60000 });
  if (injectFile !== undefined) {
    const css = readFileSync(injectFile, "utf8");
    // 先頭に置き、@layer の宣言の順を mantine より前にする
    await page.evaluate((content) => {
      const style = document.createElement("style");
      style.textContent = content;
      document.head.prepend(style);
    }, css);
  }
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(1000);
  const meta = await page.evaluate(() => document.querySelector('meta[name="mindstella-mdmark-ref"]')?.getAttribute("content"));
  const path = `${prefix}-${viewport.width}.png`;
  await page.locator("[data-testid=poc-body]").screenshot({ path });
  console.log(`${path} mdmark-ref=${meta}`);
  await page.close();
}
await browser.close();
