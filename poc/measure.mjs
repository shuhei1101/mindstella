// PoC: 組み立てた配る書き出し（file://）と PoC の Storybook で、#1・#2・#4・#5・#6 を測る
import { chromium } from "playwright";

const EXPORT_URL = "file:///tmp/mindstella-poc/assembled.html";
const results = {};
const browser = await chromium.launch();

const open = async (url, { viewport = { width: 1280, height: 800 } } = {}) => {
  const page = await browser.newPage({ viewport });
  const requests = [];
  page.on("request", (request) => {
    const url = request.url();
    if (!url.startsWith("file:") && !url.startsWith("data:") && !url.startsWith("blob:")) requests.push(url);
  });
  await page.goto(url, { waitUntil: "load" });
  return { page, requests };
};

const resolveColor = (page, expression) =>
  page.evaluate((value) => {
    const probe = document.createElement("div");
    probe.style.color = value;
    document.body.append(probe);
    const color = getComputedStyle(probe).color;
    probe.remove();
    return color;
  }, expression);

// #1 配る書き出し
{
  const { page, requests } = await open(EXPORT_URL);
  await page.waitForSelector("[data-testid=poc-body] .mdmark h2", { timeout: 60000 });
  await page.waitForTimeout(1500);
  const probeBg = await page.evaluate(() => getComputedStyle(document.querySelector("[data-testid=probe]")).backgroundColor);
  const markColor = await resolveColor(page, "var(--mantine-color-mark)");
  const plainBg = await page.evaluate(() => getComputedStyle(document.querySelector("[data-testid=voice-open]")).backgroundColor);
  const h2Color = await page.evaluate(() => getComputedStyle(document.querySelector("[data-testid=poc-body] .mdmark h2")).color);
  const textColor = await resolveColor(page, "var(--mdmark-color-heading, var(--mantine-color-text))");
  const embedded = await page.evaluate(() => ({ mdmarkCss: document.querySelector("#mindmap-mdmark-css") !== null, mdmarkJs: document.querySelector("#mindmap-mdmark") !== null, mantineLayer: [...document.styleSheets].some((sheet) => [...sheet.cssRules].some((rule) => rule.constructor.name === "CSSLayerBlockRule" && rule.name === "mantine")) }));
  // 機構を外した入力: @layer mantine より前の layer に入れた同じ性質の宣言は Mantine に負ける
  await page.evaluate(() => {
    const style = document.createElement("style");
    style.textContent = "@layer poc-low { [data-testid=voice-open] { background-color: rgb(1, 2, 3); } }";
    document.head.prepend(style);
  });
  const negLow = await page.evaluate(() => getComputedStyle(document.querySelector("[data-testid=voice-open]")).backgroundColor);
  results["#1"] = { requests, probeBg, markColor, plainBg, h2Color, textColor, embedded, negLowLayerBg: negLow };
  await page.close();
}

// #4 明暗
{
  const { page } = await open(EXPORT_URL);
  await page.waitForSelector("[data-testid=poc-body] .mdmark h2", { timeout: 60000 });
  const read = () =>
    page.evaluate(() => ({
      dataTheme: document.documentElement.dataset["theme"],
      mantine: document.documentElement.getAttribute("data-mantine-color-scheme"),
      bodyBg: getComputedStyle(document.body).backgroundColor,
      mdText: getComputedStyle(document.querySelector("[data-testid=poc-body] .mdmark p")).color,
    }));
  const before = await read();
  await page.click("[data-testid=theme-toggle]");
  await page.waitForTimeout(300);
  const after = await read();
  await page.click("[data-testid=theme-toggle]");
  await page.waitForTimeout(300);
  const back = await read();
  results["#4"] = { before, after, back };
  await page.close();
}

// #5 録音の取り消しの確認
const voiceCheck = async (url) => {
  const { page } = await open(url);
  await page.waitForSelector("[data-testid=voice-open]");
  await page.click("[data-testid=voice-open]");
  await page.waitForSelector("[role=dialog]");
  await page.waitForTimeout(400);
  const attrs = await page.evaluate(() => {
    const dialog = document.querySelector("[role=dialog]");
    const by = (attr) => (dialog.getAttribute(attr) ?? "").split(" ").map((id) => document.getElementById(id)?.textContent ?? "").join(" ");
    return { role: dialog.getAttribute("role"), modal: dialog.getAttribute("aria-modal"), label: by("aria-labelledby"), description: by("aria-describedby"), focused: document.activeElement?.textContent };
  });
  const snapshot = await page.locator("[role=dialog]").ariaSnapshot();
  await page.mouse.click(5, 5);
  await page.waitForTimeout(400);
  const openAfterOutside = await page.locator("[role=dialog]").count();
  await page.keyboard.press("Escape");
  await page.waitForTimeout(600);
  const afterEsc = await page.evaluate(() => ({ open: document.querySelectorAll("[role=dialog]").length, focused: document.activeElement?.getAttribute("data-testid"), result: document.querySelector("[data-testid=voice-result]")?.textContent }));
  await page.close();
  return { attrs, snapshot, openAfterOutside, afterEsc };
};
results["#5"] = await voiceCheck(EXPORT_URL);
results["#5-neg-buttons-in-body"] = await voiceCheck(`${EXPORT_URL}?buttons-in-body`);

// #6 確認ダイアログ
{
  const run = async (action) => {
    const { page } = await open(EXPORT_URL);
    await page.waitForSelector("[data-testid=confirm-open]");
    await page.click("[data-testid=confirm-open]");
    await page.waitForSelector("[role=dialog]");
    await page.waitForTimeout(400);
    const info = await page.evaluate(() => {
      const dialog = document.querySelector("[role=dialog]");
      const by = (attr) => (dialog.getAttribute(attr) ?? "").split(" ").map((id) => document.getElementById(id)?.textContent ?? "").join(" ");
      return { role: dialog.getAttribute("role"), modal: dialog.getAttribute("aria-modal"), label: by("aria-labelledby"), description: by("aria-describedby"), focused: document.activeElement?.textContent, confirmBg: getComputedStyle([...dialog.querySelectorAll("button")].find((b) => b.textContent === "削除")).backgroundColor };
    });
    await page.mouse.click(5, 5);
    await page.waitForTimeout(400);
    const openAfterOutside = await page.locator("[role=dialog]").count();
    if (action === "confirm") await page.getByRole("button", { name: "削除" }).click();
    if (action === "cancel") await page.getByRole("button", { name: "キャンセル" }).click();
    if (action === "escape") await page.keyboard.press("Escape");
    await page.waitForTimeout(600);
    const result = await page.locator("[data-testid=confirm-result]").textContent();
    await page.close();
    return { info, openAfterOutside, result };
  };
  results["#6"] = { confirm: await run("confirm"), cancel: await run("cancel"), escape: await run("escape") };
}

// #2 PoC の Storybook と SPA のビルドで、ブレークポイントの切り替え
{
  const display = async (url, width) => {
    const { page } = await open(url, { viewport: { width, height: 800 } });
    await page.waitForSelector("[data-testid=bp]", { state: "attached", timeout: 60000 });
    const value = await page.evaluate(() => getComputedStyle(document.querySelector("[data-testid=bp]")).display);
    await page.close();
    return value;
  };
  const story = "http://127.0.0.1:6108/iframe.html?id=poc-probe--breakpoint&viewMode=story";
  results["#2"] = {
    storybook: { 720: await display(story, 720), 721: await display(story, 721) },
    export: { 720: await display(EXPORT_URL, 720), 721: await display(EXPORT_URL, 721) },
  };
}

await browser.close();
console.log(JSON.stringify(results, null, 1));
