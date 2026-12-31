import { describe, expect, test } from "vitest";

import { formatElapsedMinutes, formatItemDateTime, toText } from "@/shared/core/format";

describe("formatItemDateTime", () => {
  // 今年は年を出さない（正常系）
  test.each([
    { iso: "2026-11-20T09:40:00+00:00", expected: "11/20 18:40" },
    { iso: "2025-12-28T00:00:00+00:00", expected: "2025/12/28 09:00" },
    { iso: "2025-12-31T16:00:00+00:00", expected: "01/01 01:00" },
  ])("format_item_date_time", ({ iso, expected }) => {
    // 準備
    const now = new Date("2026-11-24T03:00:00+00:00");
    // 実行・検証
    expect(formatItemDateTime({ iso, now })).toBe(expected);
  });
});

describe("formatElapsedMinutes", () => {
  // 1 時間以上は時間と分にする（正常系）
  test.each([
    { now: "2026-12-31T05:22:59+00:00", expected: "1 分未満" },
    { now: "2026-12-31T05:23:00+00:00", expected: "1 分" },
    { now: "2026-12-31T06:21:59+00:00", expected: "59 分" },
    { now: "2026-12-31T06:22:00+00:00", expected: "1 時間 0 分" },
    { now: "2027-01-01T06:27:00+00:00", expected: "25 時間 5 分" },
  ])("format_elapsed_minutes: $expected", ({ now, expected }) => {
    // 実行・検証
    expect(formatElapsedMinutes({ from: "2026-12-31T05:22:00+00:00", now: new Date(now) })).toBe(expected);
  });

  // 端末の時計がサーバーより遅れていても、負の時間にしない（正常系）
  test("format_elapsed_minutes_when_clock_behind", () => {
    // 実行・検証
    expect(formatElapsedMinutes({ from: "2026-12-31T05:22:00+00:00", now: new Date("2026-12-31T05:20:00+00:00") })).toBe("1 分未満");
  });
});

describe("toText", () => {
  // 値の型ごとの文字（正常系）
  test.each([
    { value: "決定済み", expected: "決定済み" },
    { value: 20, expected: "20" },
    { value: false, expected: "false" },
    { value: { to: "D-1" }, expected: '{"to":"D-1"}' },
  ])("to_text", ({ value, expected }) => {
    // 実行・検証
    expect(toText(value)).toBe(expected);
  });
});
