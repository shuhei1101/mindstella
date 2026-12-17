// PoC: 表の見出しの要素の計算済みのスタイルを、幅 390 で取り出す
import { readFileSync } from "node:fs";

import { chromium } from "playwright";

const [port, injectFile] = process.argv.slice(2);
const PROPS = ["font-family", "font-size", "font-weight", "line-height", "letter-spacing", "font-feature-settings", "font-variation-settings", "-webkit-font-smoothing", "text-rendering", "padding", "width", "height", "color", "white-space", "word-break", "font-kerning", "text-size-adjust", "-webkit-text-size-adjust"];
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
await page.goto(`http://127.0.0.1:${port}/iframe.html?id=poc-markdowncompare--fixed&viewMode=story`, { waitUntil: "networkidle" });
await page.waitForSelector("[data-testid=poc-body] th", { timeout: 60000 });
if (injectFile !== undefined) {
  const css = readFileSync(injectFile, "utf8");
  await page.evaluate((content) => {
    const style = document.createElement("style");
    style.textContent = content;
    document.head.prepend(style);
  }, css);
}
const out = await page.evaluate((props) => {
  const th = document.querySelector("[data-testid=poc-body] th");
  const nodes = [document.documentElement, document.body, th, ...th.querySelectorAll("*")];
  return nodes.map((el) => {
    const cs = getComputedStyle(el);
    return [el.tagName + "." + (el.getAttribute("class") ?? ""), Object.fromEntries(props.map((p) => [p, cs.getPropertyValue(p)])), el.getBoundingClientRect().toJSON()];
  });
}, PROPS);
console.log(JSON.stringify(out, null, 1));
await browser.close();
