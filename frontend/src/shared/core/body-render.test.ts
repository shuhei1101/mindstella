import * as jsdiff from "diff";
import { afterEach, describe, expect, test, vi } from "vitest";

import { destroyMarkdown, renderMarkdown } from "@/shared/core/body-links";
import { decorateDiagrams, replaceChangedRanges } from "@/shared/core/body-render";
import { completeLibrary, getLibrary, releaseLibraries } from "@/testing/libraries";

vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

/** 埋め込んだ HTML の範囲を要素にして描く mdmark の `mount`。片付けた本文を記録する */
const recordDestroyed = (): string[] => {
  const destroyed: string[] = [];
  vi.spyOn(getLibrary("mdmark") as { mount: (options: { el: HTMLElement; markdown: string }) => { destroy: () => void } }, "mount").mockImplementation(({ el, markdown }) => {
    el.innerHTML = markdown.replace("<!-- html -->", '<div class="mdmark-html">').replace("<!-- /html -->", "</div>");
    return { destroy: () => { destroyed.push(markdown); } };
  });
  return destroyed;
};

/** 埋め込んだ HTML の範囲を 1 つ持つ本文 */
const rangeBody = (text: string): string => `<!-- html -->\n<p>${text}</p>\n<!-- /html -->\n`;

afterEach(() => {
  vi.restoreAllMocks();
  releaseLibraries();
});

describe("replaceChangedRanges", () => {
  // 差分へ移した比較元は本文と一緒に片付け、使用しない比較元はその場で片付ける（正常系）
  test.each([
    { name: "diff", tooLarge: false, during: 0 },
    { name: "too_large", tooLarge: true, during: 1 },
  ])("replace_changed_ranges_when_destroyed ($name)", ({ tooLarge, during }) => {
    // 準備
    if (tooLarge) completeLibrary({ name: "jsdiff", library: { ...jsdiff, diffLines: () => undefined } });
    const destroyed = recordDestroyed();
    const root = renderMarkdown({ source: rangeBody("後") });
    const count = (): number => destroyed.filter((markdown) => markdown.includes("前")).length;
    // 実行
    replaceChangedRanges({ root, before: rangeBody("前"), after: rangeBody("後") });
    const afterReplace = count();
    destroyMarkdown(root);
    // 検証
    expect(afterReplace).toBe(during);
    expect(count()).toBe(1);
    expect(destroyed.filter((markdown) => markdown.includes("後"))).toHaveLength(1);
  });
});

describe("decorateDiagrams", () => {
  // 図の原文を集めた後に比較元を片付ける（正常系）
  test("decorate_diagrams_when_destroyed", () => {
    // 準備
    const destroyed = recordDestroyed();
    const diagram = (source: string): string => `<pre><code class="language-mermaid">${source}</code></pre>`;
    const root = renderMarkdown({ source: diagram("flowchart LR") });
    // 実行
    decorateDiagrams({ root, before: diagram("flowchart LR") });
    // 検証
    expect(destroyed).toEqual([diagram("flowchart LR")]);
    expect(root.querySelector("figure.diagram")).not.toBeNull();
  });
});
