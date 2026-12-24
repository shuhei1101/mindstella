import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { Table, type TableProps } from "@/shared/components/table";
import { sampleRecordLookup } from "@/testing/record-lookup";

const props = (patch: Partial<TableProps> = {}): TableProps => ({
  kind: "decisions",
  lookup: sampleRecordLookup,
  columns: [
    { key: "id", label: "ID", fixed: true },
    { key: "title", label: "タイトル", fixed: true },
    { key: "status", label: "状態" },
  ],
  rows: [{ id: "D-1", title: "題", status: "未決定" }],
  onSort: vi.fn(),
  onFilter: vi.fn(),
  onPin: vi.fn(),
  onHiddenColumnsChange: vi.fn(),
  onResetColumns: vi.fn(),
  onOpenItem: vi.fn(),
  ...patch,
});

/** 監視している要素を持ち、通知をテストから起こせる ResizeObserver に差し替え、作られた監視の並びを返却する */
const stubResizeObserver = (): { targets: Set<Element>; notify: () => void }[] => {
  const observers: { targets: Set<Element>; notify: () => void }[] = [];
  vi.stubGlobal(
    "ResizeObserver",
    class implements ResizeObserver {
      private readonly targets = new Set<Element>();
      constructor(callback: ResizeObserverCallback) {
        observers.push({ targets: this.targets, notify: () => { if (this.targets.size > 0) callback([], this); } });
      }
      observe(target: Element): void { this.targets.add(target); }
      unobserve(target: Element): void { this.targets.delete(target); }
      disconnect(): void { this.targets.clear(); }
    },
  );
  return observers;
};

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Table", () => {
  // 見出しで並べ替える（正常系）
  test("table_when_sort", async () => {
    // 準備
    const onSort = vi.fn();
    render(<Table {...props({ onSort })} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: /状態.*並べ替え/ }));
    // 検証
    expect(onSort).toHaveBeenCalledWith("status");
  });

  // 列を隠す（正常系）
  test("table_when_hidden_column", () => {
    // 実行
    render(<Table {...props({ hiddenColumns: ["status"] })} />);
    // 検証
    expect(screen.queryByRole("columnheader", { name: /状態/ })).not.toBeInTheDocument();
  });

  // 列をピン留めする（正常系）
  test("table_when_pin", async () => {
    // 準備
    const onPin = vi.fn();
    render(<Table {...props({ onPin })} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "タイトルまで固定" }));
    // 検証
    expect(onPin).toHaveBeenCalledWith("title");
  });

  // 開いたときに今の並びを引き渡す（正常系）
  test("table_when_open_order", async () => {
    // 準備
    const onOpenItem = vi.fn();
    const rows = [
      { id: "D-1", title: "ち", status: "未決定" },
      { id: "D-2", title: "あ", status: "決定" },
      { id: "D-3", title: "か", status: "未決定" },
      { id: "D-4", title: "さ", status: "未決定" },
    ];
    render(<Table {...props({ rows, sort: { key: "title", dir: "asc" }, filters: { status: ["未決定"] }, onOpenItem })} />);
    // 実行
    await userEvent.click(screen.getByRole("button", { name: "さ" }));
    // 検証
    expect(onOpenItem).toHaveBeenCalledWith({ id: "D-4", order: ["D-3", "D-4", "D-1"] });
  });

  // chosen に含む行だけに案の選択のマーカーを出し、コメントのマーカーより前に並べる（正常系）
  test("table_when_chosen", () => {
    // 準備
    const rows = [
      { id: "D-1", title: "選んだ題", status: "未決定" },
      { id: "D-2", title: "選んでいない題", status: "未決定" },
    ];
    // 実行
    render(<Table {...props({ rows, comments: { "D-1": 2 }, chosen: new Set(["D-1"]) })} />);
    // 検証
    const [mark, ...rest] = screen.getAllByText("案を選択済み");
    expect(rest).toHaveLength(0);
    expect(mark?.closest("tr")?.textContent).toContain("選んだ題");
    expect(((mark?.compareDocumentPosition(screen.getByText("2")) ?? 0) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0).toBe(true);
  });

  // 開いている項目の行だけを強調し aria-current を付ける（正常系）
  test("table_when_selected", () => {
    // 実行
    const { container } = render(<Table {...props({ rows: [{ id: "D-1", title: "題", status: "未決定" }, { id: "D-2", title: "二", status: "未決定" }], selectedId: "D-2" })} />);
    // 検証
    expect(container.querySelector('tr[data-id="D-2"]')).toHaveAttribute("data-selected");
    expect(container.querySelector('tr[data-id="D-1"]')).not.toHaveAttribute("data-selected");
    expect(container.querySelector('button[data-id="D-2"]')).toHaveAttribute("aria-current", "true");
    expect(container.querySelector('button[data-id="D-1"]')).not.toHaveAttribute("aria-current");
  });

  // 列の幅が変わったら、固定した列の位置を合わせ直す（正常系）
  test("table_when_column_resized", () => {
    // 準備
    const observers = stubResizeObserver();
    let idWidth = 100;
    vi.spyOn(HTMLTableCellElement.prototype, "getBoundingClientRect").mockImplementation(() => new DOMRect(0, 0, idWidth, 20));
    render(<Table {...props({ pinTo: "title" })} />);
    const lefts = (): string[] => [...document.querySelectorAll<HTMLElement>('[data-pinned="edge"]')].map((cell) => cell.style.left);
    const before = lefts();
    // 実行
    idWidth = 160;
    act(() => { for (const observer of observers) observer.notify(); });
    // 検証
    expect(before).toEqual(["100px", "100px"]);
    expect(lefts()).toEqual(["160px", "160px"]);
  });

  // 列の数が同じまま入れ替わっても、監視するセルを登録し直す（正常系）
  test("table_when_pinned_columns_replaced", () => {
    // 準備
    const observers = stubResizeObserver();
    const columns = [
      { key: "id", label: "ID" },
      { key: "title", label: "タイトル" },
      { key: "status", label: "状態" },
      { key: "tags", label: "タグ" },
    ];
    const watched = (): string[] => observers.flatMap((observer) => [...observer.targets]).filter((target) => target instanceof HTMLTableCellElement).map((cell) => cell.querySelector("[data-sort]")?.getAttribute("data-sort") ?? "");
    const { rerender } = render(<Table {...props({ columns, pinTo: "status", hiddenColumns: ["tags", "id"] })} />);
    const before = watched();
    // 実行
    rerender(<Table {...props({ columns, pinTo: "status", hiddenColumns: ["tags", "title"] })} />);
    // 検証
    expect(before).toEqual(["title", "status"]);
    expect(watched()).toEqual(["id", "status"]);
  });
});

describe("Table tooltips", () => {
  // 列の固定のツールチップ（正常系）
  test("table_when_pin_title", () => {
    // 実行
    render(<Table {...props({ pinTo: "title" })} />);
    // 検証
    for (const { name, pressed } of [{ name: "状態まで固定", pressed: "false" }, { name: "タイトルまで固定", pressed: "true" }]) {
      const pin = screen.getByRole("button", { name });
      expect(pin).toHaveAttribute("aria-pressed", pressed);
      expect(pin).toHaveAttribute("data-tooltip", name);
    }
  });
});
