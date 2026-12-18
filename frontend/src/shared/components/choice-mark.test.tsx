import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { ChoiceMark } from "@/shared/components/choice-mark";

describe("ChoiceMark", () => {
  // チェックのピルを読み上げ名つきで描く（正常系）
  test("choice_mark", () => {
    // 実行
    const { container } = render(<ChoiceMark />);
    // 検証
    expect(screen.getByText("案を選択済み")).toHaveClass("mantine-VisuallyHidden-root");
    expect(screen.getByTitle("案を選択済み")).toBeInTheDocument();
    expect(container.textContent).toBe("案を選択済み");
  });
});
