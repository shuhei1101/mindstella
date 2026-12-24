// 失敗した応答から作るエラー。`detail` を画面に出す

/** RFC 9457 の problem+json の本文 */
type Problem = { type: string; title: string; status: number; detail: string };

/** 本文が problem+json の構造か */
const isProblem = (data: unknown): data is Problem =>
  typeof data === "object" &&
  data !== null &&
  typeof (data as Partial<Problem>).type === "string" &&
  typeof (data as Partial<Problem>).detail === "string";

export class AppError extends Error {
  /** HTTP のステータス */
  readonly statusCode: number;
  /** problem+json の `type` の値（problem+json でない本文は空） */
  readonly code: string;
  /** 応答の本文（`blocked` などの拡張を読み込む） */
  readonly body: unknown;

  constructor({ message, statusCode, code, body = null }: { message: string; statusCode: number; code: string; body?: unknown }) {
    super(message);
    this.name = "AppError";
    this.statusCode = statusCode;
    this.code = code;
    this.body = body;
  }

  /** problem+json の本文とステータスから作る。problem+json でない本文はステータスの文言にする */
  static fromResponse({ data, statusCode }: { data: unknown; statusCode: number }): AppError {
    if (isProblem(data)) {
      return new AppError({ message: data.detail, statusCode, code: data.type, body: data });
    }
    return new AppError({ message: `HTTP ${String(statusCode)}`, statusCode, code: "" });
  }
}
