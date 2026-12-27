import { describe, expect, test } from "vitest";

import type { ClaudeMdFile } from "@/shared/api/generated/model";
import { appliedCount, claudeMdFileOf, claudeMdSections, claudeMdTrailEntry, copyPathOf, splitPath, targetFolderOf, targetNameOf, targetScopeOf } from "@/shared/core/claude-md";

const fileOf = (patch: Partial<ClaudeMdFile>): ClaudeMdFile => ({
  id: "3f9a1c0b7e42",
  target: "claude-md:/a/b/CLAUDE.md",
  scope: "ancestor",
  path: "/a/b/CLAUDE.md",
  real_path: null,
  imported_by: null,
  status: "ok",
  reason: null,
  writable: true,
  outside_workspace: true,
  git_tracked: false,
  shared_original: false,
  ...patch,
});

const LOCAL = fileOf({ id: "local", target: "local-rule", scope: "workspace", path: "/a/b/ws/CLAUDE.local.md" });
const WORKSPACE = fileOf({ id: "workspace", target: "workspace-rule", scope: "workspace", path: "/a/b/ws/CLAUDE.md" });
const ANCESTOR = fileOf({});
const FILES = [ANCESTOR, WORKSPACE, LOCAL];

describe("claudeMdFileOf", () => {
  // 向け先の値で検索する（正常系）
  test.each([
    { target: "local-rule", expected: LOCAL },
    { target: "claude-md:/a/b/CLAUDE.md", expected: ANCESTOR },
    { target: "claude-md:/x/CLAUDE.md", expected: undefined },
    { target: "D-1", expected: undefined },
    { target: null, expected: undefined },
  ])("claude_md_file_of ($target)", ({ target, expected }) => {
    // 実行・検証
    expect(claudeMdFileOf({ files: FILES, target })).toBe(expected);
  });
});

describe("claudeMdTrailEntry", () => {
  // ID ごとの値を返却する（正常系）
  test.each([
    { id: "local", expected: "local-rule" },
    { id: "workspace", expected: "workspace-rule" },
    { id: "3f9a1c0b7e42", expected: "rule:3f9a1c0b7e42" },
  ])("claude_md_trail_entry ($id)", ({ id, expected }) => {
    // 実行・検証
    expect(claudeMdTrailEntry(id)).toBe(expected);
  });
});

describe("claudeMdSections", () => {
  // 作業フォルダに近い順に並べ、取り込みを取り込み元の下に配置する（正常系）
  test("claude_md_sections", () => {
    // 準備（読み込みの順）
    const files = [
      fileOf({ id: "user", scope: "user" }),
      fileOf({ id: "first" }),
      fileOf({ id: "a", imported_by: "first" }),
      fileOf({ id: "c", imported_by: "a" }),
      fileOf({ id: "b", imported_by: "first" }),
      fileOf({ id: "second" }),
      WORKSPACE,
      LOCAL,
    ];
    // 実行
    const result = claudeMdSections(files);
    // 検証
    expect(result.map(({ label, rows }) => [label, rows.map(({ file, depth }) => [file.id, depth])])).toEqual([
      ["ワークスペース", [["local", 0], ["workspace", 0]]],
      ["上のフォルダ", [["second", 0], ["first", 0], ["a", 1], ["c", 2], ["b", 1]]],
      ["ユーザー", [["user", 0]]],
    ]);
  });
});

describe("copyPathOf", () => {
  // 状態ごとにコピーするパスを決める（正常系）
  test.each([
    { name: "file", file: ANCESTOR, expected: "/a/b/CLAUDE.md" },
    { name: "link", file: fileOf({ real_path: "/x/rules.md" }), expected: "/x/rules.md" },
    { name: "broken_link", file: fileOf({ real_path: "/x/none.md", status: "unreadable", reason: "broken_link" }), expected: "/x/none.md" },
    { name: "local_missing", file: { ...LOCAL, status: "missing" as const }, expected: "/a/b/ws/CLAUDE.local.md" },
    { name: "workspace_missing", file: { ...WORKSPACE, status: "missing" as const }, expected: null },
  ])("copy_path_of ($name)", ({ file, expected }) => {
    // 実行・検証
    expect(copyPathOf(file)).toBe(expected);
  });
});

describe("appliedCount", () => {
  // 無いファイルを除いて数える（正常系）
  test("applied_count", () => {
    // 準備
    const files = [ANCESTOR, WORKSPACE, fileOf({ status: "unreadable", reason: "permission" }), fileOf({ status: "missing" })];
    // 実行・検証
    expect(appliedCount(files)).toBe(3);
  });
});

describe("splitPath", () => {
  // 最後の区切りで分ける（正常系）
  test.each([
    { path: "/a/b/CLAUDE.md", expected: { folder: "/a/b/", name: "CLAUDE.md" } },
    { path: "/CLAUDE.md", expected: { folder: "/", name: "CLAUDE.md" } },
  ])("split_path ($path)", ({ path, expected }) => {
    // 実行・検証
    expect(splitPath(path)).toEqual(expected);
  });
});

describe("targetNameOf", () => {
  // ファイル名か ID を返却する（正常系）
  test.each([
    { target: "claude-md:/x/shared.md", expected: "CLAUDE.md" },
    { target: "claude-md:/a/rules.md", expected: "rules.md" },
    { target: "D-1", expected: "D-1" },
  ])("target_name_of ($target)", ({ target, expected }) => {
    // 準備（1 つ目は、名前の違うファイルを指すリンク）
    const files = [fileOf({ target: "claude-md:/x/shared.md", real_path: "/x/shared.md" })];
    // 実行・検証
    expect(targetNameOf({ files, target })).toBe(expected);
  });
});

describe("targetFolderOf", () => {
  // 向け先ごとのフォルダ名を返却する（正常系）
  test.each([
    { target: "claude-md:/a/b/CLAUDE.md", expected: "b" },
    { target: "local-rule", expected: null },
    { target: "claude-md:/x/CLAUDE.md", expected: null },
    { target: "D-1", expected: null },
  ])("target_folder_of ($target)", ({ target, expected }) => {
    // 実行・検証
    expect(targetFolderOf({ files: FILES, target })).toBe(expected);
  });
});

describe("targetScopeOf", () => {
  // 適用範囲の表示名を返却する（正常系）
  test.each([
    { target: "workspace-rule", expected: "ワークスペース" },
    { target: "claude-md:/a/b/CLAUDE.md", expected: "上のフォルダ" },
    { target: "claude-md:/x/CLAUDE.md", expected: null },
  ])("target_scope_of ($target)", ({ target, expected }) => {
    // 実行・検証
    expect(targetScopeOf({ files: FILES, target })).toBe(expected);
  });
});
