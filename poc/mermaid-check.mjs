import { chromium } from "playwright";
const browser = await chromium.launch();
for (const port of [6107, 6108]) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  const failed = [];
  page.on("requestfailed", (r) => failed.push(r.url()));
  page.on("console", (m) => { if (m.type() === "error") failed.push("console:" + m.text().slice(0, 200)); });
  await page.goto(`http://127.0.0.1:${port}/iframe.html?id=poc-markdowncompare--fixed&viewMode=story`, { waitUntil: "networkidle" });
  await page.waitForTimeout(8000);
  const info = await page.evaluate(() => ({ diagram: document.querySelector(".diagram")?.outerHTML.slice(0, 300), mermaidSvg: document.querySelectorAll(".diagram svg, .mermaid svg").length }));
  console.log(port, JSON.stringify(info), failed.slice(0, 5));
  await page.close();
}
await browser.close();
