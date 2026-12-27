import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { ClaudeMdRow } from "@/features/settings/claude-md/components/claude-md-row";
import type { ClaudeMdFile } from "@/shared/api/generated/model";
import { claudeMdFileOf } from "@/testing/msw/claude-md";

const PATH = "/a/b/CLAUDE.md";
const file = (patch: Partial<ClaudeMdFile>): ClaudeMdFile => claudeMdFileOf({ id: "3f9a1c0b7e42", scope: "ancestor", path: PATH, ...patch });
const unreadable = (reason: NonNullable<ClaudeMdFile["reason"]>): ClaudeMdFile => file({ status: "unreadable", writable: false, reason });

describe("ClaudeMdRow", () => {
  // ファイルの状態ごとの表示（正常系）
  test.each([
    { name: "file", one: file({}), depth: 0, expected: PATH },
    { name: "link", one: file({ real_path: "/x/rules.md" }), depth: 0, expected: `${PATH}リンク先/x/rules.md` },
    { name: "imported", one: file({ imported_by: "user" }), depth: 2, expected: `取り込み${PATH}` },
    { name: "missing", one: file({ status: "missing" }), depth: 0, expected: `${PATH}未作成` },
    { name: "broken_link", one: unreadable("broken_link"), depth: 0, expected: `${PATH}リンク先のファイルがありません。` },
    { name: "permission", one: unreadable("permission"), depth: 0, expected: `${PATH}ファイルを参照する権限がありません。` },
    { name: "not_utf8", one: unreadable("not_utf8"), depth: 0, expected: `${PATH}文字コードが UTF-8 ではないため、読み込めません。` },
    { name: "not_file", one: unreadable("not_file"), depth: 0, expected: `${PATH}通常のファイルではないため、読み込めません。` },
  ])("claude_md_row ($name)", ({ one, depth, expected }) => {
    // 実行
    render(<ClaudeMdRow row={{ file: one, depth }} selected={false} pending={null} onOpen={vi.fn()} />);
    // 検証
    const row = screen.getByRole("button");
    expect(row.textContent).toBe(expected);
    expect(row.dataset["depth"]).toBe(String(depth));
    expect(row).not.toHaveAttribute("aria-current");
  });

  // 開いている行を示し、押すと onOpen を呼ぶ（正常系）
  test("claude_md_row_when_selected", async () => {
    // 準備
    const onOpen = vi.fn();
    render(<ClaudeMdRow row={{ file: file({}), depth: 0 }} selected pending={null} onOpen={onOpen} />);
    // 実行
    await userEvent.click(screen.getByRole("button"));
    // 検証
    expect(screen.getByRole("button")).toHaveAttribute("aria-current", "true");
    expect(onOpen.mock.calls).toEqual([["3f9a1c0b7e42"]]);
  });
});
