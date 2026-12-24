// 記録の種類と状態の定義（プラグインの kinds.json）と、画面が種類ごとに切り替える性質
import { z } from "zod";

import type { IconName } from "@/shared/components/icon";
import type { RelationType } from "@/shared/core/records";

import kindsSource from "../../../../plugins/mindstella/skills/mindmap/kinds.json";

/** 項目の種類の並び（`mindmap-data` のキー。ID の頭の文字の順と同じ） */
export const KIND_VALUES = ["decisions", "tasks", "research", "docs", "terms", "notes", "logs"] as const;

/** 項目の種類 */
export type Kind = (typeof KIND_VALUES)[number];

/** 状態の役割の並び */
const STATUS_ROLE_VALUES = ["initial", "settled", "adopted", "undecided", "needs_review", "choosable", "options_optional", "default_filter", "open", "in_progress", "in_review", "completed"] as const;

/** 状態の役割 */
export type StatusRole = (typeof STATUS_ROLE_VALUES)[number];

/** `see_also` 以外の関連の種類 */
const RELATION_KEYS = ["depends_on", "parent", "for"] as const satisfies readonly RelationType[];

const KindMarkSchema = z.object({
  label: z.string(),
  words: z.enum(["title_and_aliases", "aliases"]),
  text_key: z.enum(["meaning", "description"]),
  include_withdrawn: z.boolean(),
  direct_link: z.boolean(),
  priority: z.number(),
});

const KindsSourceSchema = z.object({
  kinds: z.array(
    z.object({
      kind: z.enum(KIND_VALUES),
      prefix: z.string(),
      label: z.string(),
      withdrawable: z.boolean(),
      relations: z.partialRecord(z.enum(RELATION_KEYS), z.array(z.enum(KIND_VALUES)).readonly()),
      statuses: z.array(z.object({ name: z.string(), roles: z.array(z.enum(STATUS_ROLE_VALUES)).readonly() })).readonly(),
      view: z.object({
        icon: z.string(),
        mark: KindMarkSchema.nullable(),
        exportable: z.boolean(),
        provenance: z.boolean(),
      }),
    }),
  ),
});

/** 本文の単語の照合の性質 */
export type KindMark = z.infer<typeof KindMarkSchema>;

type KindSource = z.infer<typeof KindsSourceSchema>["kinds"][number];

/** 種類の画面の性質 */
export type KindView = Omit<KindSource["view"], "icon"> & { icon: IconName };

/** 状態の定義 */
export type StatusSpec = KindSource["statuses"][number];

/** 種類の定義 */
export type KindSpec = Omit<KindSource, "view" | "statuses"> & { statuses: readonly StatusSpec[]; view: KindView };

/** import した kinds.json を確認して種類ごとの定義にする */
export const loadKinds = (source: unknown): Record<Kind, KindSpec> => {
  const parsed = KindsSourceSchema.safeParse(source);
  if (!parsed.success) throw new Error(`kinds.json の ${parsed.error.issues.map((issue) => issue.path.join(".")).join("・")} が画面の定義と一致しません`);
  const order = parsed.data.kinds.map((spec) => spec.kind);
  if (order.join() !== KIND_VALUES.join()) throw new Error(`kinds.json の kinds[].kind（${order.join("・")}）が画面の定義と一致しません`);
  // アイコンの名前は部品『icon』の単体テストで確認する
  return Object.fromEntries(parsed.data.kinds.map((spec) => [spec.kind, spec])) as Record<Kind, KindSpec>;
};

/** 種類 → 種類の定義 */
export const KIND_SPECS: Record<Kind, KindSpec> = loadKinds(kindsSource);

/** 種類の並び（一覧・タブ・記録の取得の並び） */
export const KIND_KEYS: readonly Kind[] = KIND_VALUES;

/** 詳細の編集の入力の型 */
export type FormInput = "text" | "textarea" | "select" | "tags" | "refs" | "relations" | "check" | "body" | "options";

/** 詳細の編集で並べる 1 つのキー（label はキーの呼び名と違う見出し） */
type FormKey = { key: string; input: FormInput; label?: string };

const key = ({ name, input, label }: { name: string; input: FormInput; label?: string }): FormKey => (label === undefined ? { key: name, input } : { key: name, input, label });

/** 種類 → 詳細の編集で並べるキーと、追加で並べるキー */
export const KIND_FORMS = {
  decisions: { edit: [key({ name: "status", input: "select" }), key({ name: "title", input: "text" }), key({ name: "tags", input: "tags" }), key({ name: "related", input: "relations" }), key({ name: "options", input: "options" }), key({ name: "answer", input: "textarea" }), key({ name: "reason", input: "textarea" }), key({ name: "body", input: "body" })], add: ["status", "title", "options", "tags", "body"] },
  tasks: { edit: [key({ name: "status", input: "select" }), key({ name: "title", input: "text" }), key({ name: "task_type", input: "select" }), key({ name: "tags", input: "tags" }), key({ name: "related", input: "relations" }), key({ name: "result", input: "textarea" }), key({ name: "body", input: "body" })], add: ["status", "title", "task_type", "tags", "body"] },
  research: { edit: [key({ name: "title", input: "text" }), key({ name: "question", input: "textarea" }), key({ name: "conclusion", input: "textarea" }), key({ name: "tags", input: "tags" }), key({ name: "related", input: "relations" }), key({ name: "withdrawn", input: "check" }), key({ name: "reason", input: "textarea" }), key({ name: "body", input: "body" })], add: ["title", "question", "tags", "body"] },
  docs: { edit: [key({ name: "status", input: "select" }), key({ name: "title", input: "text" }), key({ name: "doc_type", input: "text" }), key({ name: "tags", input: "tags" }), key({ name: "related", input: "relations" }), key({ name: "withdrawn", input: "check" }), key({ name: "reason", input: "textarea" }), key({ name: "body", input: "body" })], add: ["status", "title", "doc_type", "tags", "body"] },
  terms: { edit: [key({ name: "title", input: "text", label: "用語" }), key({ name: "meaning", input: "textarea" }), key({ name: "aliases", input: "refs" }), key({ name: "tags", input: "tags" }), key({ name: "withdrawn", input: "check" }), key({ name: "reason", input: "textarea" }), key({ name: "body", input: "body" })], add: ["title", "meaning", "tags", "body"] },
  notes: { edit: [key({ name: "title", input: "text" }), key({ name: "content", input: "textarea" }), key({ name: "tags", input: "tags" }), key({ name: "related", input: "relations" }), key({ name: "withdrawn", input: "check" }), key({ name: "reason", input: "textarea" }), key({ name: "body", input: "body" })], add: ["title", "content", "tags", "body"] },
  logs: { edit: [key({ name: "title", input: "text" }), key({ name: "date", input: "text" }), key({ name: "related", input: "relations" }), key({ name: "withdrawn", input: "check" }), key({ name: "reason", input: "textarea" }), key({ name: "body", input: "body" })], add: ["title", "date", "body"] },
} satisfies Record<Kind, { edit: FormKey[]; add: string[] }>;

/** タスクの種類（`task_type`）の選択肢 */
export const TASK_TYPES: readonly string[] = ["作業", "調査", "検証"];

/** 項目のキー → 画面に出す見出し（詳細の編集と保存待ちの編集が参照する） */
export const ITEM_KEY_LABELS: Readonly<Record<string, string>> = {
  status: "状態", title: "タイトル", tags: "タグ", answer: "決定内容", reason: "理由", body: "本文", result: "結果", task_type: "種類", doc_type: "種類", question: "問い", conclusion: "結論", related: "関係", withdrawn: "取り下げ", meaning: "意味", aliases: "別名", content: "内容", date: "日付", description: "説明",
};

/** ID の頭の文字から種類を返却する（該当しなければ null） */
export const kindOfId = (id: string): Kind | null => KIND_VALUES.find((kind) => KIND_SPECS[kind].prefix === id.slice(0, 1)) ?? null;

/** 種類の状態の名前を並びのまま返却する（状態を持たない種類は空） */
export const statusesOf = (kind: Kind): readonly string[] => KIND_SPECS[kind].statuses.map((status) => status.name);

/** 種類の状態のうち役割を持つものを並びのまま返却する */
export const statusesWith = ({ kind, role }: { kind: Kind; role: StatusRole }): readonly string[] =>
  KIND_SPECS[kind].statuses.filter((status) => status.roles.includes(role)).map((status) => status.name);

/** 役割を持つ状態がちょうど 1 つのときにその名前を返却する */
export const statusWith = ({ kind, role }: { kind: Kind; role: StatusRole }): string => {
  const statuses = statusesWith({ kind, role });
  const [only] = statuses;
  if (statuses.length !== 1 || only === undefined) throw new Error(`${kind} の ${role} の状態が 1 つに決定しません`);
  return only;
};

/** 関係の入力に並べる関連の種類（relations のキーの並びに see_also を追加する） */
export const relationTypesOf = (kind: Kind): readonly RelationType[] => [
  ...Object.keys(KIND_SPECS[kind].relations).flatMap((name) => RELATION_KEYS.filter((type) => type === name)),
  "see_also",
];
