import { render } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { PathText } from "@/shared/components/path-text";

describe("PathText", () => {
  // 全文を描き、区切りで折り返せるようにする（正常系）
  test.each([
    { emphasizeName: false, emphasized: null },
    { emphasizeName: true, emphasized: "CLAUDE.md" },
  ])("path_text ($emphasizeName)", ({ emphasizeName, emphasized }) => {
    // 実行
    const { container } = render(<PathText path="/a/b/CLAUDE.md" emphasizeName={emphasizeName} />);
    // 検証
    expect(container.textContent).toBe("/a/b/CLAUDE.md");
    expect(container.querySelectorAll("wbr")).toHaveLength(3);
    expect(container.querySelector("[data-emphasized]")?.textContent ?? null).toBe(emphasized);
  });
});
