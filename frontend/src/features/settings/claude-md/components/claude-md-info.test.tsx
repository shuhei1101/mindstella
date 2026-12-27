import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { ClaudeMdInfo } from "@/features/settings/claude-md/components/claude-md-info";
import type { ClaudeMdFile } from "@/shared/api/generated/model";
import { useOverflows } from "@/shared/hooks/use-overflows";
import { claudeMdFileOf } from "@/testing/msw/claude-md";

vi.mock("@/shared/hooks/use-overflows", () => ({ useOverflows: vi.fn() }));

const workspace = (patch: Partial<ClaudeMdFile>): ClaudeMdFile => claudeMdFileOf({ id: "workspace", scope: "workspace", path: "/w/ws/CLAUDE.md", ...patch });
const local = (patch: Partial<ClaudeMdFile> = {}): ClaudeMdFile => claudeMdFileOf({ id: "local", scope: "workspace", path: "/w/ws/CLAUDE.local.md", ...patch });
const ancestor = (patch: Partial<ClaudeMdFile> = {}): ClaudeMdFile => claudeMdFileOf({ id: "3f9a1c0b7e42", scope: "ancestor", path: "/w/CLAUDE.md", ...patch });

const ALL_WORKSPACES = "全てのワークスペースに適用する決まりです。";
const THIS_WORKSPACE = "このワークスペースのみに適用する決まりです。AI も毎ターン追記・修正します。";
const OTHERS_TOO = "変更は、ほかのワークスペースにも適用されます。";
const NOT_COMMITTED = "保存した変更は、Git にコミットされません。";
const NOT_WRITABLE = "書き込む権限がないため、画面から編集できません。";
const NOTES = [ALL_WORKSPACES, THIS_WORKSPACE, OTHERS_TOO, NOT_WRITABLE, NOT_COMMITTED];

/** 表示した補足の文 */
const shownNotes = (): string[] => NOTES.filter((note) => document.body.textContent.includes(note));

beforeEach(() => {
  vi.mocked(useOverflows).mockReturnValue(false);
});

describe("ClaudeMdInfo", () => {
  // ファイルの状態ごとの補足を表示する（正常系）
  test.each([
    { name: "original", file: workspace({ real_path: "/ms/workspace-rules.md", outside_workspace: true, shared_original: true }), editable: true, expected: [ALL_WORKSPACES] },
    { name: "workspace_missing", file: workspace({ status: "missing", writable: false }), editable: false, expected: [ALL_WORKSPACES] },
    { name: "local", file: local(), editable: true, expected: [THIS_WORKSPACE] },
    { name: "outside", file: ancestor(), editable: true, expected: [OTHERS_TOO] },
    { name: "git_tracked", file: ancestor({ git_tracked: true }), editable: true, expected: [OTHERS_TOO, NOT_COMMITTED] },
    { name: "not_editable", file: ancestor({ writable: false }), editable: false, expected: [NOT_WRITABLE] },
    { name: "local_missing_not_editable", file: local({ status: "missing", writable: false }), editable: false, expected: [THIS_WORKSPACE, NOT_WRITABLE] },
    { name: "unreadable", file: ancestor({ status: "unreadable", reason: "permission", writable: false }), editable: false, expected: [] },
  ])("claude_md_info ($name)", ({ file, editable, expected }) => {
    // 実行
    render(<ClaudeMdInfo file={file} editable={editable} />);
    // 検証
    expect(shownNotes()).toEqual(expected);
  });

  // 原本が適用されないことを警告する（正常系）
  test.each([
    { name: "file", file: workspace({}), expected: /^原本へのリンクではないファイルです。/ },
    { name: "other_link", file: workspace({ real_path: "/x/rules.md", outside_workspace: true }), expected: /^原本ではないファイルを指すリンクです。/ },
  ])("claude_md_info_when_detached ($name)", ({ file, expected }) => {
    // 実行
    render(<ClaudeMdInfo file={file} editable />);
    // 検証
    expect(screen.getByText(expected)).toBeInTheDocument();
  });

  // 適用範囲とパスのみを表示する（正常系）
  test("claude_md_info_when_brief", () => {
    // 実行
    const { container } = render(<ClaudeMdInfo file={workspace({ real_path: "/x/rules.md", outside_workspace: true })} editable brief />);
    // 検証
    expect(container.textContent).toBe("ワークスペース/w/ws/CLAUDE.md");
  });

  // 長いパスを開閉する（正常系）
  test("claude_md_info_when_long_path", async () => {
    // 準備
    vi.mocked(useOverflows).mockReturnValue(true);
    render(<ClaudeMdInfo file={ancestor()} editable />);
    const button = screen.getByRole("button", { name: "パスの続きを表示" });
    // 実行
    await userEvent.click(button);
    // 検証
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(button).toHaveTextContent("折りたたむ");
  });
});
