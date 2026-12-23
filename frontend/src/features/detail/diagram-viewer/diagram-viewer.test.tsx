import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { DiagramViewer } from "@/features/detail/diagram-viewer/diagram-viewer";

vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

describe("DiagramViewer", () => {
  // 記法を持つ図を `<mdmark-map>` で大きく出し、詳細パネルの凡例は重ねない（正常系）
  test("diagram_viewer", async () => {
    // 実行
    render(<DiagramViewer svg="<svg><title>図の題</title></svg>" source={"flowchart LR\n  A --> B"} beforeSource={"flowchart LR\n  A"} notes={'<div class="df-notes">凡例</div>'} onClose={vi.fn()} />);
    // 検証
    const dialog = screen.getByRole("dialog", { name: "図の拡大" });
    const map = await waitFor(() => {
      const found = dialog.querySelector<HTMLElement & { source: string; options: unknown }>("mdmark-map");
      if (found === null) throw new Error("mdmark-map がまだ無い");
      return found;
    });
    expect(map.source).toBe("flowchart LR\n  A --> B");
    expect(map.options).toEqual({ wheelZoom: true, fill: true, unsupported: "mermaid", before: "flowchart LR\n  A" });
    expect(screen.getByRole("button", { name: "Raw" })).toBeInTheDocument();
    expect(dialog.querySelector(".df-notes")).toBeNull();
  });

  // 記法を持たない図は svg で大きく出す（正常系）
  test("diagram_viewer_when_no_source", () => {
    // 実行
    render(<DiagramViewer svg="<svg><title>図の題</title></svg>" onClose={vi.fn()} />);
    // 検証
    const dialog = screen.getByRole("dialog", { name: "図の拡大" });
    expect(dialog.querySelector("svg")).toHaveTextContent("図の題");
    expect(dialog.querySelector("mdmark-map")).toBeNull();
  });

  // 外側の幕を押すと閉じる（正常系）
  test("diagram_viewer_when_outside_pressed", async () => {
    // 準備
    const onClose = vi.fn();
    const { unmount } = render(<DiagramViewer svg="<svg><title>図の題</title></svg>" onClose={onClose} />);
    expect(screen.queryByRole("button", { name: "本文へ戻る" })).toBeNull();
    // 実行（外側の幕を押す）
    await userEvent.click(document.querySelector(".mantine-Modal-overlay") ?? document.body);
    // 検証
    expect(onClose).toHaveBeenCalledTimes(1);
    // 実行（開き直して Esc を押す）
    unmount();
    render(<DiagramViewer svg="<svg><title>図の題</title></svg>" onClose={onClose} />);
    await userEvent.keyboard("{Escape}");
    // 検証
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});

describe("DiagramViewer tooltips", () => {
  // 縮小・拡大のツールチップ（正常系）
  test("diagram_viewer_when_zoom_title", () => {
    // 実行
    render(<DiagramViewer svg="<svg><title>図の題</title></svg>" onClose={vi.fn()} />);
    // 検証
    for (const name of ["縮小", "拡大"]) expect(screen.getByRole("button", { name })).toHaveAttribute("data-tooltip", name);
  });
});
