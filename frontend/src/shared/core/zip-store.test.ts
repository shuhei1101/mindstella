// @vitest-environment node
import { describe, expect, test } from "vitest";

import { buildStoredZip, crc32 } from "@/shared/core/zip-store";

/** 組み立てた zip のバイト列 */
const bytesOf = async (blob: Blob): Promise<Uint8Array> => new Uint8Array(await blob.arrayBuffer());

/** リトルエンディアンの 2 バイトを読む */
const u16 = ({ bytes, at }: { bytes: Uint8Array; at: number }): number => new DataView(bytes.buffer, bytes.byteOffset).getUint16(at, true);

/** リトルエンディアンの 4 バイトを読む */
const u32 = ({ bytes, at }: { bytes: Uint8Array; at: number }): number => new DataView(bytes.buffer, bytes.byteOffset).getUint32(at, true);

/** 署名の位置を全て返す */
const signatureOffsets = ({ bytes, signature }: { bytes: Uint8Array; signature: number }): number[] => {
  const found: number[] = [];
  for (let at = 0; at + 4 <= bytes.length; at += 1) {
    if (u32({ bytes, at }) === signature) found.push(at);
  }
  return found;
};

/** 並びの位置の値（無ければテストを失敗させる） */
const nth = ({ values, at }: { values: readonly number[]; at: number }): number => {
  const value = values[at];
  if (value === undefined) throw new Error(`${String(at)} 番目がありません`);
  return value;
};

/** ローカルヘッダーの署名 */
const LOCAL_HEADER = 0x04034b50;
/** 中央ディレクトリの署名 */
const CENTRAL_HEADER = 0x02014b50;
/** 通常の終端の署名 */
const END_OF_CENTRAL = 0x06054b50;
/** Zip64 の終端の署名 */
const ZIP64_END = 0x06064b50;

describe("crc32", () => {
  // 既知の値と一致する（正常系）
  test.each([
    { name: "empty", text: "", expected: 0x00000000 },
    { name: "digits", text: "123456789", expected: 0xcbf43926 },
  ])("crc32 $name", async ({ text, expected }) => {
    // 実行
    const result = await crc32(new Blob([text]));
    // 検証
    expect(result).toBe(expected);
  });
});

describe("buildStoredZip", () => {
  // ヘッダー・中身・中央ディレクトリ・終端を並べる（正常系）
  test("build_stored_zip", async () => {
    // 準備
    const html = new Blob(["<p>a</p>"]);
    const audio = new Blob([new Uint8Array([1, 2, 3])]);
    const modified = new Date(2026, 10, 29, 12, 34, 56);
    // 実行
    const zip = await buildStoredZip({ entries: [{ name: "A-1.html", data: html }, { name: "A-1_files/録音.mp3", data: audio }], modified });
    // 検証
    const bytes = await bytesOf(zip);
    const locals = signatureOffsets({ bytes, signature: LOCAL_HEADER });
    expect(locals).toHaveLength(2);
    expect(u16({ bytes, at: nth({ values: locals, at: 0 }) + 8 })).toBe(0);
    expect(u16({ bytes, at: nth({ values: locals, at: 0 }) + 6 }) & 0x0800).toBe(0x0800);
    expect(u16({ bytes, at: nth({ values: locals, at: 0 }) + 10 })).toBe((12 << 11) | (34 << 5) | 28);
    expect(u16({ bytes, at: nth({ values: locals, at: 0 }) + 12 })).toBe(((2026 - 1980) << 9) | (11 << 5) | 29);
    expect(u32({ bytes, at: nth({ values: locals, at: 0 }) + 14 })).toBe(await crc32(html));
    expect(u32({ bytes, at: nth({ values: locals, at: 1 }) + 14 })).toBe(await crc32(audio));
    const nameLength = u16({ bytes, at: nth({ values: locals, at: 1 }) + 26 });
    expect(new TextDecoder().decode(bytes.slice(nth({ values: locals, at: 1 }) + 30, nth({ values: locals, at: 1 }) + 30 + nameLength))).toBe("A-1_files/録音.mp3");
    const centrals = signatureOffsets({ bytes, signature: CENTRAL_HEADER });
    expect(centrals).toHaveLength(2);
    expect(u32({ bytes, at: nth({ values: centrals, at: 1 }) + 42 })).toBe(nth({ values: locals, at: 1 }));
    const end = signatureOffsets({ bytes, signature: END_OF_CENTRAL });
    expect(end).toHaveLength(1);
    expect(u16({ bytes, at: nth({ values: end, at: 0 }) + 10 })).toBe(2);
    expect(signatureOffsets({ bytes, signature: ZIP64_END })).toEqual([]);
  });

  // 位置が上限を超えると Zip64 の拡張と終端を入れる（正常系）
  test("build_stored_zip_when_zip64", async () => {
    // 準備（大きさだけを宣言し、中身を空で流す Blob の代わり）
    const huge = { size: 0x100000000, stream: () => new ReadableStream<Uint8Array>({ start: (controller) => { controller.close(); } }) } as unknown as Blob;
    // 実行
    const zip = await buildStoredZip({ entries: [{ name: "big.mp4", data: huge }, { name: "a.txt", data: new Blob(["a"]) }], modified: new Date(2026, 0, 1) });
    // 検証（宣言した大きさで位置を数えたヘッダーと終端だけを読む）
    const bytes = await bytesOf(zip);
    const centrals = signatureOffsets({ bytes, signature: CENTRAL_HEADER });
    expect(centrals).toHaveLength(2);
    expect(u32({ bytes, at: nth({ values: centrals, at: 1 }) + 42 })).toBe(0xffffffff);
    expect(signatureOffsets({ bytes, signature: ZIP64_END })).toHaveLength(1);
    expect(signatureOffsets({ bytes, signature: END_OF_CENTRAL })).toHaveLength(1);
    expect(nth({ values: signatureOffsets({ bytes, signature: ZIP64_END }), at: 0 })).toBeLessThan(nth({ values: signatureOffsets({ bytes, signature: END_OF_CENTRAL }), at: 0 }));
  });

  // 1980 年より前の時刻は 1980-01-01 にする（正常系）
  test("build_stored_zip_before_1980", async () => {
    // 実行
    const zip = await buildStoredZip({ entries: [{ name: "a.txt", data: new Blob(["a"]) }], modified: new Date(1970, 0, 1) });
    // 検証
    const bytes = await bytesOf(zip);
    expect(u16({ bytes, at: 10 })).toBe(0);
    expect(u16({ bytes, at: 12 })).toBe((1 << 5) | 1);
  });
});
