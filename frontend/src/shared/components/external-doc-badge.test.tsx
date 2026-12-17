import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { ExternalDocBadge } from "@/shared/components/external-doc-badge";
import type { ExternalDoc } from "@/shared/core/records";

// ext の develop の docs/a.md を指す外部の文書
const EXTERNAL: ExternalDoc = { source: "ext", ref: "develop", path: "docs/a.md" };

describe("ExternalDocBadge", () => {
  // 外部の文字と配信元・ブランチを出す（正常系）
  test.each([
    { name: "truncate", wrap: undefined, wrapped: false },
    { name: "wrap", wrap: true, wrapped: true },
  ])("external_doc_badge ($name)", ({ wrap, wrapped }) => {
    // 準備
    const { container } = render(<ExternalDocBadge external={EXTERNAL} wrap={wrap} />);
    // 検証
    expect(screen.getByText("外部")).toBeInTheDocument();
    expect(container.firstElementChild?.hasAttribute("data-wrap")).toBe(wrapped);
    expect(screen.getByText("ext / develop")).toBeInTheDocument();
    expect(container.firstElementChild).toHaveAttribute("title", "外部の資料: ext / develop / docs/a.md");
  });
});
