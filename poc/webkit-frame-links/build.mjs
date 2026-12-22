import { readFile, writeFile, mkdir } from "node:fs/promises";
import { build } from "esbuild";
const root = new URL("../../", import.meta.url).pathname;
await mkdir(new URL("./dist/", import.meta.url), { recursive: true });
for (const variant of ["current", "c", "a"]) {
  await build({
    entryPoints: [new URL("./main.ts", import.meta.url).pathname], bundle: true, format: "iife", outfile: new URL(`./dist/${variant}.js`, import.meta.url).pathname,
    alias: { "@": `${root}frontend/src` }, loader: { ".css": "empty" }, define: { "import.meta.env": "{}" }, logLevel: "error", target: "es2023",
    banner: variant === "a" ? { js: "globalThis.POC_NO_LISTENERS = true;" } : {},
    plugins: [{ name: "patch", setup(b) {
      b.onLoad({ filter: /html-frame\.ts$/ }, async ({ path }) => {
        let text = await readFile(path, "utf8");
        const dcl = 'else doc.addEventListener("DOMContentLoaded", () => finish(doc), { once: true });';
        if (!text.includes(dcl)) throw new Error("html-frame.ts の DOMContentLoaded の行が見つかりません");
        // A・C: 解析の終わりを受け手ではなく readyState の参照で待つ
        if (variant !== "current") text = text.replace(dcl, 'else { const wait = (): void => { if (doc.readyState !== "loading") finish(doc); else requestAnimationFrame(wait); }; wait(); }');
        // A: 枠の文書に受け手を登録しない
        if (variant === "a") text = text.replaceAll("doc.addEventListener(", "((..._: unknown[]): void => undefined)(");
        return { contents: text, loader: "ts" };
      });
    } }],
  });
  const page = await readFile(new URL("./page.html", import.meta.url), "utf8");
  await writeFile(new URL(`./dist/${variant}.html`, import.meta.url), page.replace("BUNDLE", `${variant}.js`));
}
