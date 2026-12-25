import { render } from "@testing-library/react";
import { StrictMode } from "react";
import { describe, expect, test, vi } from "vitest";

import { useDrawnNode, type CreateNode } from "@/shared/hooks/use-drawn-node";

const Host = ({ create }: { create: CreateNode | null }) => <div data-host ref={useDrawnNode(create)} />;

/** 文言を持つ段落 */
const paragraph = (text: string): HTMLElement => {
  const node = document.createElement("p");
  node.textContent = text;
  return node;
};

describe("useDrawnNode", () => {
  // 入れ替えた後に前の要素を 1 回のみ片付ける（正常系）
  test("use_drawn_node", () => {
    // 準備
    const after = paragraph("後");
    let childrenInDestroy: Node[] = [];
    const destroyBefore = vi.fn(() => { childrenInDestroy = [...(document.querySelector("[data-host]")?.childNodes ?? [])]; });
    const destroyAfter = vi.fn();
    const { rerender } = render(<Host create={() => ({ node: paragraph("前"), destroy: destroyBefore })} />);
    // 実行
    rerender(<Host create={() => ({ node: after, destroy: destroyAfter })} />);
    // 検証
    expect(childrenInDestroy).toEqual([after]);
    expect(destroyBefore).toHaveBeenCalledTimes(1);
    expect(destroyAfter).not.toHaveBeenCalled();
  });

  // 画面から削除する時に片付ける（正常系）
  test.each([{ name: "normal", strict: false }, { name: "strict", strict: true }])("use_drawn_node_when_unmounted ($name)", ({ strict }) => {
    // 準備
    const drawn: { node: HTMLElement; destroy: ReturnType<typeof vi.fn> }[] = [];
    const create: CreateNode = () => {
      const entry = { node: paragraph(String(drawn.length)), destroy: vi.fn() };
      drawn.push(entry);
      return { node: entry.node, destroy: () => { entry.destroy(); } };
    };
    const { container, unmount } = render(strict ? <StrictMode><Host create={create} /></StrictMode> : <Host create={create} />);
    const children = [...(container.querySelector("[data-host]")?.childNodes ?? [])];
    // 実行
    unmount();
    // 検証
    expect(children).toEqual([drawn.at(-1)?.node]);
    expect(drawn.map((entry) => entry.destroy.mock.calls.length)).toEqual(drawn.map(() => 1));
  });

  // 組み立てる関数が無い間は空にする（正常系）
  test("use_drawn_node_when_null", () => {
    // 準備
    const destroy = vi.fn();
    const { container, rerender } = render(<Host create={() => ({ node: paragraph("前"), destroy })} />);
    // 実行
    rerender(<Host create={null} />);
    // 検証
    expect(container.querySelector("[data-host]")?.childNodes).toHaveLength(0);
    expect(destroy).toHaveBeenCalledTimes(1);
  });
});
