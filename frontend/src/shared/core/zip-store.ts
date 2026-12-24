// 圧縮しない（STORE）zip の組み立て。ファイルの中身は配列へコピーせず、`Blob` の部品として並べる

/** ファイルの大きさかヘッダーの位置がこの値以上になると、Zip64 の拡張と終端を使用する */
export const ZIP64_LIMIT = 0xffffffff;

/** 汎用フラグのビット 11（ファイル名が UTF-8） */
export const UTF8_FLAG = 0x0800;

/** zip に入れる 1 ファイル */
export type ZipEntry = {
  /** zip の中のパス（`/` 区切り） */
  name: string;
  /** 中身 */
  data: Blob;
};

/** ヘッダーの 1 欄。数はリトルエンディアンの幅（2・4・8 バイト）と値、バイト列はそのまま */
type Field = readonly [2 | 4 | 8, number] | Uint8Array<ArrayBuffer>;

/** ローカルヘッダーの署名 */
const LOCAL_HEADER = 0x04034b50;
/** 中央ディレクトリの署名 */
const CENTRAL_HEADER = 0x02014b50;
/** 通常の終端の署名 */
const END_OF_CENTRAL = 0x06054b50;
/** Zip64 の終端の署名 */
const ZIP64_END = 0x06064b50;
/** Zip64 の終端の位置の署名 */
const ZIP64_LOCATOR = 0x07064b50;
/** Zip64 の拡張の ID */
const ZIP64_EXTRA_ID = 0x0001;
/** 展開に要るバージョン（通常） */
const VERSION_DEFAULT = 20;
/** 展開に要るバージョン（Zip64） */
const VERSION_ZIP64 = 45;
/** 通常の終端の件数の欄の上限 */
const COUNT_LIMIT = 0xffff;
/** Zip64 の終端の、大きさの欄より後ろのバイト数 */
const ZIP64_END_RECORD_SIZE = 44;

/** CRC-32 の表（多項式 0xEDB88320） */
const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let index = 0; index < 256; index += 1) {
    let value = index;
    for (let bit = 0; bit < 8; bit += 1) value = value & 1 ? 0xedb88320 ^ (value >>> 1) : value >>> 1;
    table[index] = value >>> 0;
  }
  return table;
})();

/** `Blob.stream()` で少しずつ取りながら、中身の CRC-32 を計算する */
export const crc32 = async (data: Blob): Promise<number> => {
  let crc = 0xffffffff;
  const reader = data.stream().getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    for (const byte of value) crc = (CRC_TABLE[(crc ^ byte) & 0xff] ?? 0) ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
};

/** 日時を MS-DOS 形式の時刻と日付にする（1980 年より前は 1980-01-01 00:00:00） */
const dosDateTime = (modified: Date): { time: number; date: number } => {
  if (modified.getFullYear() < 1980) return { time: 0, date: (1 << 5) | 1 };
  return {
    time: (modified.getHours() << 11) | (modified.getMinutes() << 5) | Math.floor(modified.getSeconds() / 2),
    date: ((modified.getFullYear() - 1980) << 9) | ((modified.getMonth() + 1) << 5) | modified.getDate(),
  };
};

/** 欄を並べたバイト列を組み立てる */
const pack = (fields: readonly Field[]): Uint8Array<ArrayBuffer> => {
  const length = fields.reduce((sum, field) => sum + (field instanceof Uint8Array ? field.length : field[0]), 0);
  const bytes = new Uint8Array(length);
  const view = new DataView(bytes.buffer);
  let at = 0;
  for (const field of fields) {
    if (field instanceof Uint8Array) {
      bytes.set(field, at);
      at += field.length;
      continue;
    }
    const [width, value] = field;
    if (width === 2) view.setUint16(at, value, true);
    else if (width === 4) view.setUint32(at, value >>> 0, true);
    else view.setBigUint64(at, BigInt(value), true);
    at += width;
  }
  return bytes;
};

/** Zip64 の拡張。値は要るものだけを順に持つ（無ければ空） */
const zip64Extra = (values: readonly number[]): Uint8Array<ArrayBuffer> => {
  if (values.length === 0) return new Uint8Array(0);
  return pack([[2, ZIP64_EXTRA_ID], [2, values.length * 8], ...values.map((value): Field => [8, value])]);
};

/** 上限以上なら 0xFFFFFFFF に置き換える */
const clamp32 = (value: number): number => (value >= ZIP64_LIMIT ? ZIP64_LIMIT : value);

/** 中央ディレクトリと終端（Zip64 の終端が要れば前に入れる）を組み立てる */
const centralTail = ({ centrals, start }: { centrals: readonly Uint8Array<ArrayBuffer>[]; start: number }): Uint8Array<ArrayBuffer>[] => {
  const size = centrals.reduce((sum, central) => sum + central.length, 0);
  const count = centrals.length;
  const tail = [...centrals];
  // 通常の終端に入らない値があれば、Zip64 の終端とその位置を前に入れる
  if (start >= ZIP64_LIMIT || size >= ZIP64_LIMIT || count >= COUNT_LIMIT) {
    tail.push(
      pack([
        [4, ZIP64_END],
        [8, ZIP64_END_RECORD_SIZE],
        [2, VERSION_ZIP64],
        [2, VERSION_ZIP64],
        [4, 0],
        [4, 0],
        [8, count],
        [8, count],
        [8, size],
        [8, start],
      ]),
      pack([[4, ZIP64_LOCATOR], [4, 0], [8, start + size], [4, 1]]),
    );
  }
  tail.push(
    pack([
      [4, END_OF_CENTRAL],
      [2, 0],
      [2, 0],
      [2, Math.min(count, COUNT_LIMIT)],
      [2, Math.min(count, COUNT_LIMIT)],
      [4, clamp32(size)],
      [4, clamp32(start)],
      [2, 0],
    ]),
  );
  return tail;
};

/** ファイルを並びの順に入れた STORE の zip を `Blob` で返却する */
export const buildStoredZip = async ({ entries, modified }: { entries: readonly ZipEntry[]; modified: Date }): Promise<Blob> => {
  const { time, date } = dosDateTime(modified);
  const encoder = new TextEncoder();
  const parts: BlobPart[] = [];
  const centrals: Uint8Array<ArrayBuffer>[] = [];
  let offset = 0;
  for (const entry of entries) {
    const name = encoder.encode(entry.name);
    const crc = await crc32(entry.data);
    const size = entry.data.size;
    const sizes = size >= ZIP64_LIMIT ? [size, size] : [];
    const localExtra = zip64Extra(sizes);
    const common: Field[] = [[2, UTF8_FLAG], [2, 0], [2, time], [2, date], [4, crc], [4, clamp32(size)], [4, clamp32(size)], [2, name.length]];
    const local = pack([[4, LOCAL_HEADER], [2, sizes.length > 0 ? VERSION_ZIP64 : VERSION_DEFAULT], ...common, [2, localExtra.length], name, localExtra]);
    parts.push(local, entry.data);
    // 中央ディレクトリの Zip64 の拡張は、大きさ（非圧縮・圧縮）・位置のうち上限以上のものだけを順に持つ
    const centralExtra = zip64Extra([...sizes, ...(offset >= ZIP64_LIMIT ? [offset] : [])]);
    const version = centralExtra.length > 0 ? VERSION_ZIP64 : VERSION_DEFAULT;
    centrals.push(
      pack([[4, CENTRAL_HEADER], [2, version], [2, version], ...common, [2, centralExtra.length], [2, 0], [2, 0], [2, 0], [4, 0], [4, clamp32(offset)], name, centralExtra]),
    );
    offset += local.length + size;
  }
  parts.push(...centralTail({ centrals, start: offset }));
  return new Blob(parts, { type: "application/zip" });
};
