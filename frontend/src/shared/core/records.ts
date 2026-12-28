// 記録の型・索引・関係する項目
import type { MdmarkSettings } from "@/shared/adapters/libraries";
import { KIND_KEYS, KIND_SPECS, kindOfId, type Kind } from "@/shared/core/kinds";
import type { Preset } from "@/shared/core/presets";
import type { WaitLimitName } from "@/shared/core/wait-limits";

export type Location = { kind: "body" | "value"; key?: string; quote: string; prefix: string; suffix: string };

/** 検討事項の案 */
export type Option = {
  key: string;
  content: string;
  pros?: string | string[];
  cons?: string | string[];
  note?: string;
  adopted?: boolean;
  /** AI が推奨する案のマーカー */
  recommended?: boolean;
  reason?: string;
};

/** 本文の差分の 1 か所。書き換えた後の本文のある行からの並びを、前の行の並びに置き換える */
export type BodyDiffHunk = {
  /** 書き換えた後の本文の 1 始まりの行。`now` が空のときはその行の前に差し込む */
  line: number;
  /** その行からの今の行（改行を含まない） */
  now: string[];
  /** 置き換える前の行 */
  before: string[];
};

/** 項目の変更履歴の 1 回分 */
export type HistoryEntry = {
  /** `changes.yaml` の通し番号 */
  seq: number;
  /** 書き換えた日時 */
  at: string;
  /** その回を書き換えた人。このキーを入れる前に追加した回は持たない */
  by?: "ai" | "user";
  /** 変わったキー → 書き換える前の値。前に無かったキーは null */
  before: Record<string, unknown>;
  /** 今の本文を前の本文へ戻す行の置き換え（本文が変わったときだけ） */
  body_diff?: BodyDiffHunk[];
};

/** 選んだ時点で削除した項目 1 件 */
export type RemovedItem = {
  id: string;
  /** 削除した項目の種類 */
  kind: Kind;
  /** 削除したときのタイトル */
  title: string;
};

/** 書き換えのまとまり */
export type ChangeSet = {
  id: string;
  at: string;
  /** 一言の説明 */
  summary: string;
  /** まとめたときの `last_seq` */
  until_seq: number;
  added: string[];
  changed: string[];
  /** 削除した項目。何も削除していないまとまりは持たない */
  removed?: RemovedItem[];
  /** まとめた変更の書き込んだ元（`ai`・`user`・`external`）。このキーを入れる前のまとまりは持たない */
  by?: "ai" | "user" | "external";
};

/** `changes.yaml` の中身（まとまりと、まだまとめていない変更） */
export type Changes = {
  last_seq: number;
  /** 今回の差分の始まり（最後に利用者の書き込みを受け付けた時点の連番）。無ければ 0 として扱う */
  turn_seq?: number;
  /** 今回の差分の始まりの UTC の日時。まだ受け付けていなければ null */
  turn_at?: string | null;
  /** 新しい順 */
  sets: ChangeSet[];
  pending: { added: string[]; changed: string[]; removed?: RemovedItem[] };
};

/** 項目の `tags` の 1 件。その項目の主題のタグだけが `main` を持つ */
export type Tag = {
  name: string;
  main?: true;
};

/** 関連の種類 */
export type RelationType = "depends_on" | "parent" | "for" | "see_also";

/** 項目の関連の 1 件 */
export type Relation = { to: string; type: RelationType };

/** 外部の資料が指す、ほかの配信元のブランチの文書 */
export type ExternalDoc = {
  /** 配信元の ID */
  source: string;
  /** ブランチ */
  ref: string;
  /** 配信元の直下からの文書のパス */
  path: string;
};

/** 記録の取得の応答の、外部の資料 1 件の状態 */
export type ExternalDocState = {
  /** 取得できた / 文書・ブランチ・配信元が無い / 本文も変換の結果も持たない / 配信元につながらない */
  status: "ok" | "missing" | "no_body" | "unreachable";
  /** `missing` のときに無いもの */
  missing: "source" | "ref" | "doc" | null;
  /** 本文の原文（`ok` のときだけ。`body_format` が `converted` のときは配信元の変換の結果の Markdown） */
  body: string | null;
  /** HTML の本文に原文の行のマーカーを追加したもの（`body_format` が `html` の `ok` のときだけ） */
  marked_body: string | null;
  /** 本文の形式（`ok` のときだけ） */
  body_format: "markdown" | "html" | "converted" | null;
  /** `no_body` のときの配信元の変換の失敗の理由。ほかは null */
  conversion_error: string | null;
};

/** 7 種類の項目が持つキーをまとめた型（種類ごとに持つキーだけが入る。作成日時・更新日時・変更履歴は `history.yaml` の行を合わせたもの） */
export type Item = {
  id: string;
  title: string;
  tags?: Tag[];
  related?: Relation[];
  links?: { title: string; url: string }[];
  /** 作成日時・更新日時。変更履歴に行が無い項目は持たない */
  created?: string;
  updated?: string;
  /** 最後に項目を追加した・値を変えた人（`ai`・`user`・`external`）。このキーを入れる前に書き込んだ項目は持たない */
  updated_by?: "ai" | "user" | "external";
  status?: string;
  lead?: string;
  answer?: string;
  options?: Option[];
  reason?: string;
  body?: string;
  /** 項目を記録したファイルの絶対パス。サーバーの記録の取得だけが持ち、配る書き出しの記録には無い */
  file_path?: string;
  sources?: string[];
  /** タスクの種類（作業・調査・検証） */
  task_type?: string;
  /** 資料の種類（図など） */
  doc_type?: string;
  result?: string;
  question?: string;
  conclusion?: string;
  /** 取り下げた調査・資料・用語集・メモ・会話ログは真。取り下げた理由は `reason` */
  withdrawn?: boolean;
  meaning?: string;
  /** 用語の別名・資料と調査の本文で一致させる単語（エイリアス） */
  aliases?: string[];
  /** 資料と調査のタイトルだけでは分からない中身の短い説明 */
  description?: string;
  avoid?: string[];
  content?: string;
  date?: string;
  /** 変更履歴（新しい順） */
  history?: HistoryEntry[];
  /** 保持する回数を超えて `history` から削除した要素のうち、最も大きい `seq`。一度も削除していなければ持たない */
  history_dropped_seq?: number;
  /** 外部の資料の配信元・ブランチ・パス。ワークスペースの資料は持たない */
  external?: ExternalDoc;
};

/** 設定（`config.yaml`） */
export type Settings = {
  summary: string;
  /** 話し合いの概要（1 文の短い文）。無い設定もある */
  description?: string;
  /** 関連する場所（表示名と URL）。無い設定もある */
  links?: { title: string; url: string }[];
  /** 項目ごとに変更履歴を何回分持つか */
  history_limit?: number;
  /** ワークスペースの表示の既定。個人の上書きが無い項目に使用する */
  display?: DisplayDefaults;
  /** 画面が読み込む mdmark のバージョンと map の図の種類。無い設定もある */
  mdmark?: MdmarkSettings;
  /** 絞り込みのプリセットの並び。無い設定もある */
  presets?: Preset[];
};

/** ワークスペースの表示の既定（`config.yaml` の `display`） */
type DisplayDefaults = {
  /** 表示する種類。無ければ全ての種類 */
  visible_kinds?: Kind[];
};

/** build が計算して埋め込んだ、画面に出す値 */
export type Derived = {
  /** 前提が全て決着した未決定の検討事項の ID（連番の順） */
  ready: string[];
};

/** 埋め込みのデータ（`mindmap-data` を `JSON.parse` した値） */
export type MindmapData = Record<Kind, Item[]> & {
  settings: Settings;
  bodies: Record<string, string>;
  /** HTML の本文（`bodies` のうち `.html`）の、開きタグに原文の行のマーカー（`data-line`）を追加したもの。HTML の本文が無ければ `{}` */
  marked_bodies?: Record<string, string>;
  /** 書き換えのまとまりと、まだまとめていない変更 */
  changes: Changes;
  derived: Derived;
  built_at: string;
  /** `config.yaml` がスキーマに合わないときの、合わない箇所の行。合うとき・配る書き出しは null */
  settings_problem?: string[] | null;
  /** 画面が読み込む mdmark の ref（設定の mdmark のバージョンをサーバーが解決したもの）。前のバージョンの配信は持たない */
  mdmark_ref?: string;
  /** 画面の待ちの上限の秒数。前のバージョンの配信と配る書き出しは持たない */
  timeouts?: Partial<Record<WaitLimitName, number>>;
  /** お気に入りの項目の ID（登録した順。記録に無い ID も含む）。前のバージョンの配信は持たない */
  favorites?: string[];
  /** 外部の資料の ID → 状態。前のバージョンの配信と配る書き出しは持たない */
  external_docs?: Record<string, ExternalDocState>;
};

/** 記録の索引 */
export type RecordIndex = {
  /** 埋め込みのデータそのもの */
  data: MindmapData;
  /** ID → 種類と項目 */
  byId: Map<string, { kind: Kind; item: Item }>;
  /** ID → その項目を `related[].to`・`sources` で指す項目の ID（ID の順） */
  referencedBy: Map<string, string[]>;
  /** 着手可能な検討事項の ID（`derived.ready`） */
  readyIds: Set<string>;
};

/** 項目の `related` のうち、種類が同じものの `to` を並べて返却する（`related` が無ければ空） */
export const refsOf = ({ item, type }: { item: Pick<Item, "related"> | undefined; type: RelationType }): string[] =>
  (item?.related ?? []).filter((relation) => relation.type === type).map((relation) => relation.to);

/** 項目が指す全ての ID（`related[].to` と `sources`） */
const referencesOf = (item: Item): string[] => [...(item.related ?? []).map((relation) => relation.to), ...(item.sources ?? [])];

/** 項目の `tags` から名前だけを並びの順に取り出す（文字列のタグはそのまま） */
export const tagNames = (tags: readonly (Tag | string)[] | undefined): string[] => {
  return (tags ?? []).map((tag) => (typeof tag === "string" ? tag : tag.name));
};

/** ID の頭の文字から種類を返却する（該当しなければ null） */
/** ID を種類の順 → 連番の順に比べる */
// eslint-disable-next-line local/object-params -- 配列の sort にそのまま指定する
export const compareIds = (a: string, b: string): number => {
  const rank = (id: string) => KIND_KEYS.indexOf(kindOfId(id) ?? "logs");
  return rank(a) - rank(b) || Number(a.slice(2)) - Number(b.slice(2));
};

/** 埋め込みのデータから記録の索引を作る */
export const buildIndex = (data: MindmapData): RecordIndex => {
  const byId = new Map<string, { kind: Kind; item: Item }>();
  for (const kind of KIND_KEYS) {
    for (const item of data[kind]) byId.set(item.id, { kind, item });
  }
  // 各項目が指す先ごとに、指した側の ID を追加する（記録に無い ID もそのまま持つ）
  const referencedBy = new Map<string, string[]>();
  for (const { item } of byId.values()) {
    for (const target of new Set(referencesOf(item))) {
      const sources = referencedBy.get(target) ?? [];
      sources.push(item.id);
      referencedBy.set(target, sources);
    }
  }
  for (const sources of referencedBy.values()) sources.sort(compareIds);
  return {
    data,
    byId,
    referencedBy,
    readyIds: new Set(data.derived.ready),
  };
};

/** 詳細パネルに出す関係する項目（それぞれ ID の並び） */
type RelatedItems = {
  prerequisites: string[];
  successors: string[];
  parents: string[];
  children: string[];
  tasks: string[];
  logs: string[];
  related: string[];
  referencedBy: string[];
};

/** 前提・後続・派生元・派生した項目・関連タスク・経緯・関連・参照している項目を返却する */
export const relatedItems = ({ id, index }: { id: string; index: RecordIndex }): RelatedItems => {
  const entry = index.byId.get(id);
  const item = entry?.item;
  const referrers = index.referencedBy.get(id) ?? [];
  /** ID の項目が、その種類の関連で id を指しているか */
  const points = ({ referrer, type }: { referrer: string; type: RelationType }): boolean => refsOf({ item: index.byId.get(referrer)?.item, type }).includes(id);
  const kindOf = (referrer: string): Kind | undefined => index.byId.get(referrer)?.kind;

  const successors = referrers.filter((referrer) => points({ referrer, type: "depends_on" }));
  const children = referrers.filter((referrer) => points({ referrer, type: "parent" }));
  /** ID の項目の種類の定義 */
  const specOf = (referrer: string) => { const kind = kindOf(referrer); return kind === undefined ? undefined : KIND_SPECS[kind]; };
  const tasks = referrers.filter((referrer) => specOf(referrer)?.relations.for !== undefined && points({ referrer, type: "for" }));
  // 経緯: この項目を種類 see_also で指す経緯の種類の項目と、この項目が経緯として指す項目
  const incomingLogs = referrers.filter((referrer) => specOf(referrer)?.view.provenance === true && points({ referrer, type: "see_also" }));
  const logs = [...new Set([...incomingLogs, ...(item?.sources ?? [])])].sort(compareIds);
  const related = refsOf({ item, type: "see_also" });
  const shown = new Set([...successors, ...children, ...tasks, ...logs, ...related]);
  return {
    prerequisites: refsOf({ item, type: "depends_on" }),
    successors,
    parents: refsOf({ item, type: "parent" }),
    children,
    tasks,
    logs,
    related,
    referencedBy: referrers.filter((referrer) => !shown.has(referrer)),
  };
};

/** 関係の入力で、入れた値を記録の項目の ID に変換する関数を返却する（該当しない・その種類が指せない項目なら誤り） */
export const relationValidator =
  ({ type, kind, index }: { type: RelationType; kind: Kind; index: RecordIndex }) =>
  (value: string): { error: string } | { value: string } => {
    const text = value.trim();
    const found = index.byId.get(text) ?? [...index.byId.values()].find((entry) => entry.item.title === text);
    // see_also はどの種類も、ほかは種類の定義の relations が許す種類だけを指せる
    const allowed = found !== undefined && (type === "see_also" || (KIND_SPECS[kind].relations[type]?.includes(found.kind) ?? false));
    if (found === undefined || !allowed) return { error: `${value} が見つかりません。ID を確認してください。` };
    return { value: found.item.id };
  };

/** 全体の検索の段階（1 は ID かタイトルが言葉と完全に一致、2 はタイトルが単語を全て含む、3 はそれ以外） */
export type SearchTier = 1 | 2 | 3;

/** 全体の検索の 1 件 */
export type SearchHit = { id: string; kind: Kind; title: string; tier: SearchTier };

/** 全体の検索の段階の順 */
const SEARCH_TIERS: SearchTier[] = [1, 2, 3];

/** 項目の `body` の拡張子から本文の形式を返却する（`body` を持たないか、知らない拡張子なら `null`） */
export const bodyFormatOf = (body: string | undefined): "md" | "html" | null => {
  if (body === undefined) return null;
  if (body.endsWith(".html")) return "html";
  if (body.endsWith(".md")) return "md";
  return null;
};

/** 資料の形式（外部の資料は取得した本文の形式、それが無ければ配信元の文書のパス、それ以外は本文のパスの拡張子で決める） */
export const docFormatOf = ({ item, state }: { item: Item; state?: ExternalDocState | undefined }): "md" | "html" | null => {
  if (item.external === undefined) return bodyFormatOf(item.body);
  const format = state?.body_format;
  if (format === undefined || format === null) return bodyFormatOf(item.external.path);
  return format === "html" ? "html" : "md";
};

/** 資料の本文の原文（外部の資料は取得した本文）。無い・取得できないときは undefined */
export const bodyTextOf = ({ data, item }: { data: MindmapData; item: Item }): string | undefined => {
  if (item.external !== undefined) return data.external_docs?.[item.id]?.body ?? undefined;
  return item.body === undefined ? undefined : data.bodies[item.body];
};

/** HTML の本文の行のマーカー付きの本文（外部の資料は取得したもの）。無ければ undefined */
export const markedBodyOf = ({ data, item }: { data: MindmapData; item: Item }): string | undefined => {
  if (item.external !== undefined) return data.external_docs?.[item.id]?.marked_body ?? undefined;
  return item.body === undefined ? undefined : data.marked_bodies?.[item.body];
};

/** 描いた文に出ない中身を持つ要素 */
const HIDDEN_TEXT_SELECTOR = "style, script, template, title";

/** HTML をスクリプトを動かさずに解析し、`style`・`script`・`template`・`title` の中身とコメントを除いた描いた文を返却する */
const htmlText = (source: string): string => {
  const doc = new DOMParser().parseFromString(source, "text/html");
  for (const hidden of doc.querySelectorAll(HIDDEN_TEXT_SELECTOR)) hidden.remove();
  return doc.documentElement.textContent;
};

/** Markdown の本文の中の言語指定 `html` のコードブロック（フェンスは ``` か ~~~） */
const HTML_FENCE = /^(```|~~~)html[^\n]*\n([\s\S]*?)^\1[ \t]*$/gm;

/** 検索で当てる本文の文。HTML の本文と Markdown の `html` のコードブロックは、タグではなく描いた文にする */
const searchableBody = ({ body, bodies }: { body: string | undefined; bodies: Record<string, string> }): string => {
  const text = bodies[body ?? ""] ?? "";
  if (bodyFormatOf(body) === "html") return htmlText(text);
  return text.replace(HTML_FENCE, (_block, _fence, code: string) => htmlText(code));
};

/** 項目の ID・タイトル・文字の値・本文を 1 つの文字列にする（小文字） */
const searchableText = ({ item, bodies }: { item: Item; bodies: Record<string, string> }): string => {
  const parts: string[] = [];
  for (const value of Object.values(item)) {
    if (typeof value === "string") parts.push(value);
    else if (Array.isArray(value)) {
      for (const element of value) if (typeof element === "string") parts.push(element);
    }
  }
  parts.push(searchableBody({ body: item.body, bodies }));
  return parts.join("\n").toLowerCase();
};

/** 空白で区切った語を全て含む項目を、段（完全に一致 → タイトルに一致 → ほかの所に一致）の順に返す（大文字・小文字と前後の空白を区別しない） */
// eslint-disable-next-line sonarjs/cognitive-complexity -- 分岐を 1 か所で読めるように保つ
export const searchItems = ({ query, index }: { query: string; index: RecordIndex }): SearchHit[] => {
  const whole = query.trim().toLowerCase();
  const terms = whole.split(/\s+/).filter(Boolean);
  // 言葉が空なら何も探さない
  if (terms.length === 0) return [];
  const hits: SearchHit[] = [];
  for (const kind of KIND_KEYS) {
    const items = [...index.data[kind]].sort((a, b) => compareIds(a.id, b.id));
    for (const item of items) {
      const text = searchableText({ item, bodies: index.data.bodies });
      if (terms.every((term) => text.includes(term))) {
        const title = item.title.trim().toLowerCase();
        const exact = item.id.toLowerCase() === whole || title === whole;
        const tier = exact ? 1 : terms.every((term) => title.includes(term)) ? 2 : 3;
        hits.push({ id: item.id, kind, title: item.title, tier });
      }
    }
  }
  // 段の順にする（段の中は種類の順・連番の順のまま）
  return SEARCH_TIERS.flatMap((tier) => hits.filter((hit) => hit.tier === tier));
};

/** ID の項目のタイトル。記録に無いときは「（記録にありません）」 */
export const titleOf = ({ index, id }: { index: RecordIndex; id: string }): string => {
  return index.byId.get(id)?.item.title ?? "（記録にありません）";
};

/** 項目のキー → 詳細パネルがそのキーに出す見出し（案の中のキーも同じ辞書） */
const VALUE_HEADINGS: Record<string, string> = {
  title: "タイトル",
  status: "状態",
  lead: "問い",
  answer: "決定内容",
  reason: "理由",
  content: "内容",
  pros: "メリット",
  cons: "デメリット",
  note: "備考",
  question: "調べたこと",
  conclusion: "結論",
  meaning: "意味",
  result: "結果",
};

/** 案の中のキー（`options[C].cons`）の形 */
const OPTION_KEY = /^options\[([^\]]+)\]\.(\w+)$/;

/** 箇所を画面に出す名前にする。本文は「本文」、値は詳細パネルがそのキーに出す見出し（案の中は「案 {key} の{見出し}」） */
export const locationLabel = (loc: Location): string => {
  if (loc.kind === "body") return "本文";
  const key = loc.key ?? "";
  const option = OPTION_KEY.exec(key);
  // 案の中の値: 案の記号と見出し
  if (option !== null) return `案 ${option[1] ?? ""} の${VALUE_HEADINGS[option[2] ?? ""] ?? option[2] ?? ""}`;
  return VALUE_HEADINGS[key] ?? key;
};
