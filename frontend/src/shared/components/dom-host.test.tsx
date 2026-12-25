import { render } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { DomHost } from "@/shared/components/dom-host";

describe("DomHost", () => {
  // 作り直す間は前の要素を残す（正常系）
  test("dom_host_when_recreated", () => {
    // 準備
    const before = document.createElement("p");
    before.textContent = "前の本文";
    let childrenInDestroy: Node[] = [];
    const destroy = vi.fn(() => { childrenInDestroy = [...host.childNodes]; });
    const { container, rerender } = render(<DomHost create={() => ({ node: before, destroy })} />);
    const host = container.firstElementChild as HTMLElement;
    const after = document.createElement("p");
    after.textContent = "変えた後の本文";
    let childrenInCreate: Node[] = [];
    // 実行
    rerender(
      <DomHost
        create={() => {
          childrenInCreate = [...host.childNodes];
          return { node: after };
        }}
      />,
    );
    // 検証
    expect(childrenInCreate).toEqual([before]);
    expect([...host.childNodes]).toEqual([after]);
    expect(childrenInDestroy).toEqual([after]);
    expect(destroy).toHaveBeenCalledTimes(1);
  });

  // create に入れ物を指定する（正常系）
  test("dom_host_when_host_passed", () => {
    // 準備
    const received: unknown[] = [];
    // 実行
    const { container } = render(
      <DomHost
        create={(host: HTMLElement) => {
          received.push(host);
          return { node: null };
        }}
      />,
    );
    // 検証
    const host = container.firstElementChild;
    expect(received).toEqual([host]);
    expect((received[0] as HTMLElement).isConnected).toBe(true);
  });
});
