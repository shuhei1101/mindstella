// 使い方: node run.mjs [結果の JSON] [ブラウザーの絞り込み] [構成の絞り込み]
import { createServer } from "node:http";
import { readFile, writeFile } from "node:fs/promises";
import { chromium, webkit } from "playwright";

const DIST = new URL("./dist/", import.meta.url);
const referers = [];
const server = createServer(async (req, res) => {
  const { pathname } = new URL(req.url, "http://x");
  if (pathname === "/slow.png") return; // 応答しない画像
  if (pathname === "/ext") {
    referers.push(req.headers.referer ?? null);
    res.setHeader("content-type", "text/html; charset=utf-8");
    return res.end('<title>no-script</title><script>document.title = `script opener=${window.opener === null ? "null" : "set"}`</script>');
  }
  try {
    const body = await readFile(new URL(`.${pathname}`, DIST));
    res.setHeader("content-type", pathname.endsWith(".js") ? "text/javascript" : "text/html; charset=utf-8");
    res.end(body);
  } catch { res.statusCode = 404; res.end(); }
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const port = server.address().port;
const EXT = `http://127.0.0.1:${port}/ext`;
const GIF = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";
const source = ({ base = "", image = "" } = {}) => `<!doctype html><html><head>${base}<style>body{margin:0;font:16px/2 sans-serif}a{color:rgb(1,2,3)}</style></head><body>
<p id="intro" data-line="1" data-line-end="1">最初の段落の文をなぞって選ぶ。<a id="ext" href="${EXT}">外部のリンク</a>を含む文の続き。</p>
<p data-line="2" data-line-end="2"><a id="tself" href="${EXT}" target="_self">自分</a> <a id="ttop" href="${EXT}" target="_top">最上位</a> <a id="mail" href="mailto:a@example.com">メール</a> <svg width="80" height="24"><a id="svg" href="${EXT}"><rect id="rect" width="80" height="24" fill="teal"/></a></svg> <svg width="80" height="24"><a id="svghash" href="#usage"><rect id="recthash" width="80" height="24" fill="navy"/></a></svg> <img id="map" src="${GIF}" width="80" height="24" usemap="#m" alt=""><map name="m"><area id="area" shape="rect" coords="0,0,40,24" href="${EXT}" alt="x"><area id="areahash" shape="rect" coords="40,0,80,24" href="#usage" alt="y"></map></p>
<p data-line="3" data-line-end="3"><a id="hash" href="#usage">使い方へ</a> <a id="hashja" href="#%E4%BD%BF%E3%81%84%E6%96%B9">日本語へ</a> <a id="hashblank" href="#usage" target="_blank">別タブ指定</a> <a id="hashmiss" href="#nothing">無い場所</a></p>
<p data-line="4" data-line-end="4"><a id="rel" href="other.html">相対</a> <a id="js" href="javascript:document.body.dataset.ran='js'">js</a> <a id="data" href="data:text/html,x">data</a> <a id="file" href="file:///etc/hostname">file</a></p>
<p id="second" data-line="7" data-line-end="7">次の段落の文を選ぶ。<a id="hash2" href="#usage">本文の中の見出しへ</a>と続く文。</p>
<script>document.body.dataset.ran='script'</script><img src="data:x" onerror="document.body.dataset.ran='onerror'" alt="">${image}
<div style="height:900px"></div><h2 id="usage" data-line="5" data-line-end="5">使い方の見出し</h2><div style="height:900px"></div><h2 id="使い方" data-line="6" data-line-end="6">日本語の見出し</h2><div style="height:900px"></div></body></html>`;

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
/** 1 つの確認ごとに画面を開き直す */
const open = async ({ context, proto, variant, mode, anchor, src, marks }) => {
  const page = await context.newPage();
  await page.goto(proto === "file" ? new URL(`./${variant}.html`, DIST).href : `http://localhost:${port}/${variant}.html`);
  await page.evaluate((arg) => poc.setup(arg), { mode, anchor, source: src ?? source(), marks });
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
  return page;
};
const snapshot = (page) => page.evaluate(() => {
  const frame = document.querySelector("#frame"); let same = false; let ran = null;
  try { same = frame.contentDocument === pocDoc && frame.contentDocument.getElementById("intro") !== null; ran = frame.contentDocument.body.dataset.ran ?? null; } catch { /* 別オリジンへ移った */ }
  return { same, ran, url: location.href, history: history.length, top: document.querySelector(".panel-body").scrollTop };
});
/** 要素の中央の、親の画面の座標 */
const point = (page, id) => page.evaluate((target) => {
  const frame = document.querySelector("#frame"); const o = frame.getBoundingClientRect(); const doc = frame.contentDocument;
  if (target.startsWith("area")) { const r = doc.getElementById("map").getBoundingClientRect(); return { x: o.left + r.left + (target === "area" ? 20 : 60), y: o.top + r.top + 12 }; }
  const r = doc.getElementById({ svg: "rect", svghash: "recthash" }[target] ?? target).getBoundingClientRect();
  return { x: o.left + r.left + r.width / 2, y: o.top + r.top + r.height / 2 };
}, id);
const press = async (page, id, how) => {
  if (how === "enter") {
    await page.evaluate((target) => { const d = document.querySelector("#frame").contentDocument; const el = d.getElementById(target); (d.querySelector(`[data-poc-for="${target}"] summary`) ?? el.closest("summary") ?? el).focus(); }, id);
    return page.keyboard.press("Enter", { delay: 60 });
  }
  const { x, y } = await point(page, id);
  if (how === "tap") return page.touchscreen.tap(x, y);
  const mod = { ctrl: "Control", shift: "Shift", meta: "Meta" }[how];
  if (mod) await page.keyboard.down(mod);
  await page.mouse.move(x, y);
  await page.mouse.click(x, y, { button: how === "middle" ? "middle" : "left", delay: how === "fast" ? 0 : 60 });
  if (mod) await page.keyboard.up(mod);
};
const link = async (env, id, how, expect) => {
  const context = await env.browser.newContext({ viewport: { width: 1000, height: 700 }, hasTouch: how === "tap" });
  const popups = [];
  try {
    const page = await open({ ...env, context });
    context.on("page", (popup) => popups.push(popup));
    const before = await snapshot(page);
    const times = expect.repeat ? 2 : 1; const tops = [];
    for (let i = 0; i < times; i += 1) {
      if (i > 0) await page.evaluate(() => { document.querySelector(".panel-body").scrollTop = 0; });
      await press(page, id, how); await wait(500);
      tops.push(await page.evaluate(() => { const f = document.querySelector("#frame"); try { return { usage: Math.round(f.getBoundingClientRect().top + f.contentDocument.getElementById("usage").getBoundingClientRect().top), ja: Math.round(f.getBoundingClientRect().top + f.contentDocument.getElementById("使い方").getBoundingClientRect().top), scroll: document.querySelector(".panel-body").scrollTop }; } catch { return null; } }).catch(() => null));
    }
    if (expect.popup) for (const popup of popups) await popup.waitForLoadState("load", { timeout: 4000 }).catch(() => undefined);
    const after = await snapshot(page).catch(() => ({ same: false, url: page.url(), history: -1 }));
    const titles = await Promise.all(popups.map((popup) => popup.title().catch(() => "?")));
    const fails = [];
    if (!after.same) fails.push("枠の文書が移った");
    if (after.url !== before.url) fails.push("親の URL が変わった");
    if (after.history !== before.history) fails.push(`履歴 ${before.history}→${after.history}`);
    if (expect.popup !== undefined && popups.length !== expect.popup) fails.push(`タブ ${popups.length}`);
    if (expect.popup === 1 && popups.length === 1 && titles[0] !== "script opener=null") fails.push(`開いた先 ${titles[0]}`);
    if (expect.to) for (const top of tops) if (top === null || Math.abs(top[expect.to]) > 1) fails.push(`位置 ${top?.[expect.to]}`);
    if (expect.still && after.top !== 0) fails.push(`スクロール ${after.top}`);
    if (after.ran) fails.push(`スクリプト ${after.ran}`);
    return { ok: fails.length === 0, detail: fails.join("・"), popups: popups.length };
  } finally { await context.close().catch(() => undefined); }
};
/** ドラッグの操作。Chromium の Playwright の mouse は、押したままの移動で枠の中の評価を待って止まるため、CDP で直接送信する */
const dragger = async (env, context, page) => {
  if (env.browser.browserType().name() !== "chromium") return { move: (x, y) => page.mouse.move(x, y, { steps: 4 }), down: () => page.mouse.down(), up: () => page.mouse.up() };
  const cdp = await context.newCDPSession(page); let at = { x: 0, y: 0 }; let buttons = 0;
  const send = (type, extra = {}) => cdp.send("Input.dispatchMouseEvent", { type, ...at, buttons, ...extra });
  return {
    move: async (x, y) => { const from = at; for (let i = 1; i <= 4; i += 1) { at = { x: from.x + ((x - from.x) * i) / 4, y: from.y + ((y - from.y) * i) / 4 }; await send("mouseMoved", { button: buttons ? "left" : "none" }); } },
    down: async () => { buttons = 1; await send("mousePressed", { button: "left", clickCount: 1 }); },
    up: async () => { buttons = 0; await send("mouseReleased", { button: "left", clickCount: 1 }); },
  };
};
const select = async (env, kind) => {
  const context = await env.browser.newContext({ viewport: { width: 1000, height: 700 } });
  const popups = []; context.on("page", (p) => popups.push(p));
  try {
    const page = await open({ ...env, context });
    popups.length = 0; const mouse = await dragger(env, context, page);
    const hash = kind.endsWith("hash"); const box = await page.evaluate(({ row, anchor }) => { const f = document.querySelector("#frame"); const o = f.getBoundingClientRect(); const r = f.contentDocument.getElementById(row).getBoundingClientRect(); const a = f.contentDocument.getElementById(anchor).getBoundingClientRect(); return { x: o.left + r.left, y: o.top + r.top + r.height / 2, ax: o.left + a.left, aw: a.width }; }, hash ? { row: "second", anchor: "hash2" } : { row: "intro", anchor: "ext" });
    const count = () => page.evaluate(() => ({ selects: poc.log.selects.map((s) => s.text), clears: poc.log.clears, width: poc.log.selects.at(-1)?.width ?? 0 }));
    if (kind === "keyboard") {
      await mouse.move(box.x + 4, box.y); await mouse.down(); await mouse.move(box.x + 70, box.y); await mouse.up(); await wait(400);
      const s = await count(); await page.keyboard.press("Shift+ArrowRight"); await wait(400);
      const e = await count(); const n = e.selects.length - s.selects.length;
      return { ok: n === 1 && s.selects.length > 0 && e.selects.at(-1).length === s.selects.at(-1).length + 1, detail: `通知 ${n} 回・「${e.selects.at(-1) ?? ""}」` };
    }
    const startX = kind === "inhash" ? box.ax + 4 : box.x + 4; const midX = kind === "inhash" ? box.ax + 40 : box.x + 70;
    const endX = kind === "inhash" ? box.ax + 70 : kind === "overlink" || kind === "overhash" ? box.ax + box.aw - 8 : box.x + 130;
    await mouse.move(startX, box.y); await mouse.down();
    await mouse.move(midX, box.y); await wait(700);
    await mouse.move(endX, box.y); await wait(300);
    const during = await count();
    const up = await page.evaluate(() => performance.now()); await mouse.up(); await wait(500);
    const done = await count();
    const latency = await page.evaluate((t) => (poc.log.selects[0]?.at ?? NaN) - t, up);
    const text = done.selects.at(-1) ?? "";
    await mouse.move(box.x + 500, box.y + 6); await mouse.down(); await wait(60); await mouse.up(); await wait(400);
    const cleared = await count(); const snap = await snapshot(page);
    const fails = [];
    if (during.selects.length !== 0) fails.push(`途中の通知 ${during.selects.length}`);
    if (done.selects.length !== 1) fails.push(`離した後の通知 ${done.selects.length}`);
    if (!text.startsWith(kind === "inhash" ? "本文" : hash ? "次の段落" : "最初の段落") || done.width <= 0) fails.push(`文字「${text}」`);
    if (cleared.clears !== 1) fails.push(`解除 ${cleared.clears}`);
    if (popups.length !== 0) fails.push(`タブ ${popups.length}`);
    if (!snap.same || snap.top !== 0) fails.push("移った");
    return { ok: fails.length === 0, detail: fails.join("・") || `「${text}」 離してから ${latency.toFixed(0)}ms` };
  } finally { await context.close().catch(() => undefined); }
};
/** 要素の多い本文での、参照 1 回の時間 */
const load = async (env, links) => {
  const context = await env.browser.newContext();
  try {
    const rows = Array.from({ length: 5000 }, (_, i) => `<p data-line="${i + 10}">行 ${i} の <b>文</b> と ${i < links ? `<a href="#usage">見出し</a>` : "<i>語</i>"}</p>`).join("");
    const page = await open({ ...env, context, src: source({ image: rows }) });
    await wait(1500);
    const r = await page.evaluate(() => ({ polls: poc.log.polls, ms: poc.log.pollMs }));
    return { ok: true, detail: r.polls === 0 ? "参照なし" : `1 回 ${(r.ms / r.polls).toFixed(3)}ms（${r.polls} 回・要素 約 20,000・# のリンク ${links}）` };
  } finally { await context.close().catch(() => undefined); }
};
const existing = async (env) => {
  const context = await env.browser.newContext({ viewport: { width: 1000, height: 700 } });
  try {
    const started = Date.now();
    const page = await open({ ...env, context, src: source({ image: `<img src="http://127.0.0.1:${port}/slow.png" width="10" height="10" alt="">` }), marks: { added: [1], changed: [4] } });
    const r = await page.evaluate(() => { const f = document.querySelector("#frame"); const d = f.contentDocument; poc.highlightFrameQuote({ frame: f, loc: { kind: "body", quote: "使い方の見出し", prefix: "", suffix: "" }, scroller: document.querySelector(".panel-body") }); return { height: d.documentElement.scrollHeight, rendered: f.hasAttribute("data-rendered"), fitted: f.clientHeight > 2000 && f.clientHeight === d.documentElement.scrollHeight, add: d.querySelector('[data-df="add"]')?.id, chg: d.querySelectorAll('[data-df="chg"]').length, hit: d.querySelector("[data-loc-hit]")?.id, scroll: document.querySelector(".panel-body").scrollTop, ran: d.body.dataset.ran ?? null }; });
    const ok = r.rendered && r.fitted && r.add === "intro" && r.chg === 1 && r.hit === "usage" && r.scroll > 300 && r.ran === null;
    await wait(1000);
    const cost = await page.evaluate(() => (poc.log.polls === 0 ? null : { polls: poc.log.polls, avgMs: poc.log.pollMs / poc.log.polls }));
    return { ok, detail: `${JSON.stringify(r)}${cost ? ` 参照 1 回 ${cost.avgMs.toFixed(3)}ms` : ""}`, ms: Date.now() - started };
  } finally { await context.close().catch(() => undefined); }
};
const BASE = `<base href="https://example.com/x/">`;
const CHECKS = [
  ...["click", "fast", "middle", "enter", "ctrl", "shift", "meta", "tap"].map((how) => [`1 外部 ${how}`, (e) => link(e, "ext", how, { popup: 1 })]),
  ...["svg", "area", "tself", "ttop"].map((id) => [`2 ${id}`, (e) => link(e, id, "click", { popup: 1 })]),
  ["2 mailto", (e) => link(e, "mail", "click", {})],
  ...["click", "fast", "enter", "tap"].map((how) => [`4・5 # ${how}`, (e) => link(e, "hash", how, { popup: 0, to: "usage" })]),
  ["4 # 2 回", (e) => link(e, "hash", "click", { popup: 0, to: "usage", repeat: true })],
  ["4 # 日本語", (e) => link(e, "hashja", "click", { popup: 0, to: "ja" })],
  ["4 # svg", (e) => link(e, "svghash", "click", { popup: 0, to: "usage" })],
  ...["svghash", "areahash"].flatMap((id) => ["fast", "enter", "tap"].map((how) => [`4 # ${id} ${how}`, (e) => link(e, id, how, { popup: 0, to: "usage" })])),
  ...["svghash", "areahash"].flatMap((id) => ["middle", "ctrl", "shift", "meta"].map((how) => [`6 # ${id} ${how}`, (e) => link(e, id, how, { popup: 0 })])),
  ["4 # area", (e) => link(e, "areahash", "click", { popup: 0, to: "usage" })],
  ...["middle", "ctrl", "shift", "meta"].map((how) => [`6 # ${how}`, (e) => link(e, "hash", how, { popup: 0 })]),
  ...["click", "enter", "ctrl"].map((how) => [`7 # target ${how}`, (e) => link(e, "hashblank", how, { popup: 0, ...(how === "ctrl" ? {} : { to: "usage" }) })]),
  ...["click", "enter", "middle"].map((how) => [`7 # base ${how}`, (e) => link({ ...e, src: source({ base: BASE }) }, "hash", how, { popup: 0, ...(how === "middle" ? {} : { to: "usage" }) })]),
  ["7 # 要素なし", (e) => link(e, "hashmiss", "click", { popup: 0, still: true })],
  ...["rel", "js", "data", "file"].map((id) => [`8 ${id}`, (e) => link(e, id, "click", { popup: 0, still: true })]),
  ["9・10 ドラッグ", (e) => select(e, "plain")], ["10 キーボード", (e) => select(e, "keyboard")], ["11 リンクを含む", (e) => select(e, "overlink")], ["11 # を含む", (e) => select(e, "overhash")], ...[100, 5000].map((links) => [`参照の負荷 ${links}`, (e) => load(e, links)]),
  ["12・13 既存の処理", existing],
];
const ANCHORS = ["keep", "srcdoc", "active", "nested", "summary", "overlay", "label"];
const configs = [];
for (const [name, type] of [["webkit", webkit], ["chromium", chromium]]) for (const proto of ["http", "file"]) {
  configs.push({ name, type, proto, label: "今の方法", variant: "current", mode: "current", anchor: "keep" });
  if (name === "webkit") { configs.push({ name, type, proto, label: "B", variant: "current", mode: "csp", anchor: "keep" }); for (const anchor of ANCHORS) configs.push({ name, type, proto, label: `C ${anchor}`, variant: "c", mode: "rewrite", anchor }); }
  else { configs.push({ name, type, proto, label: "C", variant: "c", mode: "rewrite", anchor: "keep" }); for (const anchor of ANCHORS) configs.push({ name, type, proto, label: `A ${anchor}`, variant: "a", mode: "rewrite", anchor }); }
}
const [, , out = "result.json", only = "", label = "", checkFilter = "", workers = "8"] = process.argv;
const picked = CHECKS.filter(([check]) => new RegExp(checkFilter).test(check));
const browsers = { webkit: await webkit.launch(), chromium: await chromium.launch() };
const versions = Object.fromEntries(Object.entries(browsers).map(([k, b]) => [k, b.version()]));
const results = [];
const jobs = configs.filter((c) => c.name.includes(only) && new RegExp(label).test(c.label)).flatMap((c) => picked.map(([check, run]) => ({ c, check, run })));
let done = 0;
await Promise.all(Array.from({ length: Number(workers) }, async () => {
  for (let job = jobs.shift(); job; job = jobs.shift()) {
    const { c, check, run } = job;
    const at = Date.now();
    const r = await run({ browser: browsers[c.name], proto: c.proto, variant: c.variant, mode: c.mode, anchor: c.anchor }).catch((error) => ({ ok: false, detail: `エラー ${String(error.message).split("\n")[0]}` }));
    results.push({ browser: c.name, proto: c.proto, config: c.label, check, sec: (Date.now() - at) / 1000, ...r });
    done += 1; if (done % 25 === 0) console.log(`${done} 件`);
  }
}));
results.sort((a, b) => CHECKS.findIndex(([n]) => n === a.check) - CHECKS.findIndex(([n]) => n === b.check));
await writeFile(out, JSON.stringify({ versions, referers: [...new Set(referers)], results }, null, 1));
for (const c of [...new Set(results.map((r) => `${r.browser} ${r.proto} ${r.config}`))].sort()) {
  const mine = results.filter((r) => `${r.browser} ${r.proto} ${r.config}` === c);
  console.log(`\n## ${c}: ${mine.filter((r) => r.ok).length}/${mine.length}`);
  for (const r of mine.filter((x) => !x.ok)) console.log(`- ${r.check}: ${r.detail}`);
}
console.log(versions, [...new Set(referers)]);
await Promise.all(Object.values(browsers).map((b) => b.close())); server.close(); server.closeAllConnections();
