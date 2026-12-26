// コメントの一覧・スレッド・レビュー中の書き込みの計算
import type { MdmarkComment } from "@/shared/adapters/mdmark-elements";
import { targetLabel } from "@/shared/core/edits";
import type { Location } from "@/shared/core/records";

/** スレッドの書き込み 1 件（`GET /api/threads` の `threads[].posts[]`） */
export type ThreadPostData = { id: string; author: "user" | "ai"; body: string; created: string; seen?: boolean };

/** スレッドの状態の記録 1 件（`threads[].events[]`） */
export type ThreadEvent = { kind: "closed" | "reopened"; author: "user" | "ai"; created: string; reason: string | null };

/** スレッドを保持した記録（次の書き込みがあれば無効になり、`null` になる） */
export type ThreadKeep = { author: "user" | "ai"; created: string; reason: string | null };

/** スレッド 1 件（`GET /api/threads` の `threads[]`） */
export type Thread = {
  id: string;
  status: "open" | "closed";
  summary: string | null;
  tags: string[];
  target: string | null;
  target_title?: string | null;
  loc: Location | null;
  posts: ThreadPostData[];
  events: ThreadEvent[];
  /** 有効な保持の記録（保持していなければ null） */
  keep: ThreadKeep | null;
};

/** レビュー中の書き込み 1 件（`GET /api/comments` の `items[]`。新規スレッドの最初の書き込みか、スレッドへの返信） */
export type ReviewItem = {
  id: string;
  target: string | null;
  target_title?: string | null;
  loc: Location | null;
  thread: string | null;
  /** 本文（案の選択は null） */
  body: string | null;
  /** 案の選択の選んだ案（案の選択でないコメントは持たない） */
  choice?: { key: string } | null;
  created: string;
};

/** 入力欄の下書き 1 件（`GET /api/comments` の `drafts[]`） */
export type Draft = { target: string | null; loc: Location | null; thread: string | null; body: string };

/** スレッドの状態の絞り込み */
export type ThreadFilter = "open" | "closed" | "all";

/** 書き込みと状態の記録を 1 本にした並びの 1 件 */
type TimelineEntry = { post: ThreadPostData } | { event: ThreadEvent };

/** ID の連番（`C-12` は 12。読み込めなければ 0） */
const idNumber = (id: string): number => {
  const value = Number(id.replace(/^\D+-/, ""));
  return Number.isNaN(value) ? 0 : value;
};

/** コメントの ID の連番 */
export const commentNumber = (id: string): number => idNumber(id);

/** 日時の前後（ISO 8601 を時刻として比べる） */
const byTime = ({ a, b }: { a: string; b: string }): number => Date.parse(a) - Date.parse(b);

/** スレッドの最後の書き込みの日時 */
const lastCreated = (thread: Thread): string => thread.posts.at(-1)?.created ?? "";

/** 行と見出しに出すタイトル（要約。無ければ最初の書き込みの 1 行目） */
export const threadTitle = (thread: Thread): string => {
  if (thread.summary !== null && thread.summary !== "") return thread.summary;
  return (thread.posts[0]?.body ?? "").split("\n")[0] ?? "";
};

/** スレッドを状態とタグで絞り、最後の書き込みの新しい順に並べる（引き渡した配列は変えない） */
export const visibleThreads = ({ threads, filter, tag }: { threads: readonly Thread[]; filter: ThreadFilter; tag: string | null }): Thread[] =>
  threads
    .filter((thread) => filter === "all" || thread.status === filter)
    .filter((thread) => tag === null || thread.tags.includes(tag))
    .sort((a, b) => byTime({ a: lastCreated(b), b: lastCreated(a) }) || idNumber(b.id) - idNumber(a.id));

/** タグで絞ったスレッドの、状態の絞り込みに出す件数 */
export const threadCounts = ({ threads, tag }: { threads: readonly Thread[]; tag: string | null }): { open: number; closed: number; all: number } => {
  const tagged = threads.filter((thread) => tag === null || thread.tags.includes(tag));
  const open = tagged.filter((thread) => thread.status === "open").length;
  return { open, closed: tagged.length - open, all: tagged.length };
};

/** 一覧の先頭に出す、まだ送信していない新規スレッド（案の選択は除く。クローズの絞り込みとタグの絞り込みでは出さない） */
export const pendingThreads = ({ items, filter, tag }: { items: readonly ReviewItem[]; filter: ThreadFilter; tag: string | null }): ReviewItem[] => {
  if (filter === "closed" || tag !== null) return [];
  return items.filter((item) => item.thread === null && !isChoice(item));
};

/** 項目ごとのレビュー中の書き込みの件数。新規スレッドは target、返信はそのスレッドの target の項目へ数え、案の選択は数えない */
export const pendingCommentCounts = ({ pending, threads }: { pending: readonly ReviewItem[]; threads: readonly Thread[] }): Record<string, number> => {
  const targets = new Map(threads.map((thread) => [thread.id, thread.target]));
  const result: Record<string, number> = {};
  for (const item of pending) {
    if (isChoice(item)) continue;
    const target = item.thread === null ? item.target : targets.get(item.thread);
    if (typeof target === "string") result[target] = (result[target] ?? 0) + 1;
  }
  return result;
};

/** レビュー中の書き込みが、クローズのスレッドへの返信か（スレッドが見つからなければ偽） */
export const isBlockedReply = ({ item, threads }: { item: ReviewItem; threads: readonly Thread[] }): boolean => {
  if (item.thread === null) return false;
  return threads.find((thread) => thread.id === item.thread)?.status === "closed";
};

/** 書き込みと状態の記録を日時の順の 1 本の並びにする（同じ日時は書き込みを先にし、それぞれの中の並びを保つ） */
export const threadTimeline = (thread: Thread): TimelineEntry[] => {
  const entries = [
    ...thread.posts.map((post) => ({ entry: { post }, at: post.created, rank: 0 })),
    ...thread.events.map((event) => ({ entry: { event }, at: event.created, rank: 1 })),
  ];
  return entries.sort((a, b) => byTime({ a: a.at, b: b.at }) || a.rank - b.rank).map(({ entry }) => entry);
};

/** レビュー中の書き込みの読み上げの名前の頭 */
export const reviewLabelOf = (nameOf: (target: string) => string) => (item: ReviewItem): string => {
  if (item.thread !== null) return `${item.thread} への返信`;
  if (item.target === null) return "項目を指さないコメント";
  return `${nameOf(item.target)} への${isChoice(item) ? "案の選択" : "コメント"}`;
};

/** レビュー中の書き込みの読み上げの名前の頭（向け先が記録の項目だけの箇所で使用する） */
export const reviewLabel = reviewLabelOf(targetLabel);

/** 案の選択か（`choice` を持つ） */
export const isChoice = (item: ReviewItem): boolean => item.choice !== undefined && item.choice !== null;

/** レビュー中の書き込みのうち、その検討事項への案の選択（無ければ undefined） */
export const choiceOf = ({ items, target }: { items: readonly ReviewItem[]; target: string }): ReviewItem | undefined => items.find((item) => item.target === target && isChoice(item));

/** 利用者の未読の書き込み（`seen` が偽）を持つか。`seen` を持たない書き込みは未読にしない */
export const hasUnseen = (thread: Thread): boolean => thread.posts.some((post) => post.seen === false);

/** トップバーの未読の点（オープンのスレッドに利用者の未読があるか） */
export const anyOpenUnseen = (threads: readonly Thread[]): boolean => threads.some((thread) => thread.status === "open" && hasUnseen(thread));

/** 指したスレッドの書き込みを全て既読にした新規の並び（引き渡した並びは書き換えない） */
export const withSeen = ({ threads, id }: { threads: readonly Thread[]; id: string }): Thread[] =>
  threads.map((thread) => (thread.id === id ? { ...thread, posts: thread.posts.map((post) => ({ ...post, seen: true })) } : thread));

/** 項目のその箇所（`key` が null なら本文、それ以外はそのキーの値）を指していれば `loc`、指していなければ null */
const atPlace = ({ loc, key }: { loc: Location | null; key: string | null }): Location | null =>
  loc !== null && (key === null ? loc.kind === "body" : loc.kind === "value" && loc.key === key) ? loc : null;

/** レビュー中のコメントとスレッドのうち、その項目のその箇所を指すものを `<mdmark-comments>` の `comments` にする（レビュー中のコメントを溜めた順、続けてスレッドを ID の順） */
export const mdmarkCommentsOf = ({ id, key, items, threads }: { id: string; key: string | null; items: readonly ReviewItem[]; threads: readonly Thread[] }): MdmarkComment[] => {
  // eslint-disable-next-line local/object-params -- 配列の sort にそのまま指定する
  const byId = (a: { id: string }, b: { id: string }): number => idNumber(a.id) - idNumber(b.id);
  const of = ({ entryId, loc, body }: { entryId: string; loc: Location | null; body: string }): MdmarkComment[] => {
    const place = atPlace({ loc, key });
    return place === null ? [] : [{ id: entryId, quote: place.quote, prefix: place.prefix, suffix: place.suffix, body }];
  };
  const reviews = [...items].filter((item) => item.target === id).sort(byId).flatMap((item) => of({ entryId: item.id, loc: item.loc, body: item.body ?? "" }));
  const posted = [...threads].filter((thread) => thread.target === id).sort(byId).flatMap((thread) => of({ entryId: thread.id, loc: thread.loc, body: thread.posts[0]?.body ?? "" }));
  return [...reviews, ...posted];
};
