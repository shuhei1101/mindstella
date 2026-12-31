// 画面に出す値の整形

// 一覧の行の数だけ呼ぶため、書式は 1 回だけ作る
const JST_DATE_TIME = new Intl.DateTimeFormat("ja-JP", { timeZone: "Asia/Tokyo", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const JST_YEAR = new Intl.DateTimeFormat("ja-JP", { timeZone: "Asia/Tokyo", year: "numeric" });

/** UTC のタイムゾーン付き ISO 8601 を JST の `MM/DD HH:mm` にする */
export const formatJst = (iso: string): string => {
  const parts = JST_DATE_TIME.formatToParts(new Date(iso));
  const part = (type: Intl.DateTimeFormatPartTypes): string => parts.find((entry) => entry.type === type)?.value ?? "";
  return `${part("month")}/${part("day")} ${part("hour")}:${part("minute")}`;
};

/** 項目の作成日時・更新日時を JST で、今年は `MM/DD HH:mm`、今年でない日時は `YYYY/MM/DD HH:mm` にする。日時として読み込めない値は空の文字 */
export const formatItemDateTime = ({ iso, now = new Date() }: { iso: string; now?: Date }): string => {
  if (Number.isNaN(Date.parse(iso))) return "";
  const yearOf = (date: Date): string => JST_YEAR.formatToParts(date).find((entry) => entry.type === "year")?.value ?? "";
  const year = yearOf(new Date(iso));
  return year === yearOf(now) ? formatJst(iso) : `${year}/${formatJst(iso)}`;
};

/** 開始の時刻からの経過時間を、`5 分`・`1 時間 5 分` にする。1 分に満たなければ `1 分未満` */
export const formatElapsedMinutes = ({ from, now }: { from: string; now: Date }): string => {
  const minutes = Math.floor((now.getTime() - Date.parse(from)) / 60_000);
  if (minutes < 1) return "1 分未満";
  const hours = Math.floor(minutes / 60);
  return hours === 0 ? `${String(minutes)} 分` : `${String(hours)} 時間 ${String(minutes % 60)} 分`;
};

/** 値が無いときに出す文字 */
export const NO_VALUE = "（なし）";

/** 押した位置からこの距離（px）までの動きは、押しただけとして扱う */
export const PRESS_SLOP_PX = 5;

/** 値を文字にする（オブジェクトは JSON の文字にする） */
export const toText = (value: unknown): string => {
  if (typeof value === "object") return JSON.stringify(value);
  const plain = value as string | number | boolean | undefined;
  return String(plain);
};
