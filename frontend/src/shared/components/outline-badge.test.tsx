import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { OutlineBadge } from "@/shared/components/outline-badge";

describe("OutlineBadge", () => {
  // 画面の文字と読み上げの文字を引数で分ける（正常系）
  test.each([
    { name: "label", props: { label: "取り下げ" }, shown: "取り下げ", spoken: null, title: null, icon: false },
    { name: "text", props: { label: "コメント 128 件", text: "99+" }, shown: "99+", spoken: "コメント 128 件", title: "コメント 128 件", icon: false },
    { name: "icon_only", props: { label: "保存待ち", icon: "layers", iconOnly: true }, shown: null, spoken: "保存待ち", title: "保存待ち", icon: true },
  ] as const)("outline_badge[$name]", ({ props, shown, spoken, title, icon }) => {
    // 実行
    const { container } = render(<OutlineBadge {...props} />);
    // 検証
    const badge = container.querySelector("[data-shape]");
    expect(badge?.getAttribute("title")).toBe(title);
    expect(badge?.querySelector("svg") !== null).toBe(icon);
    if (spoken === null) {
      expect(screen.getByText(props.label)).not.toHaveAttribute("aria-hidden");
    } else {
      // 読み上げにのみ残す文字は、画面の文字と別の要素が持つ
      expect(screen.getByText(spoken)).not.toBe(badge);
      expect(screen.getByText(spoken)).not.toHaveAttribute("aria-hidden");
    }
    if (shown !== null && spoken !== null) expect(screen.getByText(shown)).toHaveAttribute("aria-hidden", "true");
    expect(badge?.textContent).toBe(`${shown ?? ""}${spoken ?? ""}`);
  });

  // 指定した title を優先する（正常系）
  test("outline_badge_when_title", () => {
    // 実行
    render(<OutlineBadge label="MD" title="本文は Markdown" />);
    // 検証
    expect(screen.getByTitle("本文は Markdown")).toHaveTextContent("MD");
  });

  // data-* 属性を札の要素に付ける（正常系）
  test("outline_badge_when_data_attributes", () => {
    // 実行
    const { container } = render(<OutlineBadge label="オープン" className="x" dataAttributes={{ "data-state": "open", "data-compact": undefined }} />);
    // 検証
    const badge = container.querySelector("[data-shape]");
    expect(badge).toHaveAttribute("data-state", "open");
    expect(badge).toHaveClass("x");
    expect(badge).not.toHaveAttribute("data-compact");
  });
});
