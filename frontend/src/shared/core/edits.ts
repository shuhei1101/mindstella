// 保存待ちの編集を記録に適用した表示の値と、項目・キー・案の保存待ちのマーカーの種類
import { KIND_KEYS, type Kind } from "@/shared/core/kinds";
import { type Item, type MindmapData, type Option } from "@/shared/core/records";

/** 『保存待ちの編集の読み取り』の `items[]` の 1 件 */
export type PendingEdit = {
  id: string;
  target: string;
  op: "set" | "option-add" | "option-edit" | "option-remove" | "adopt" | "item-add" | "item-remove" | "setting";
  key: string | null;
  value: unknown;
  before: unknown;
  created: string;
};

/** まとめて保存の 409 の `blocked[]` の 1 件 */
export type BlockedEdit = {
  id: string;
  reason: "changed" | "missing" | "referenced" | "unwritable" | "invalid";
  detail: string;
  refs: string[];
};

/** 保存待ちのマーカーの種類（書き換え・追加 / 削除 / 保存で書き込めなかった） */
export type PendingMarkKind = "pending" | "remove" | "blocked";

/** 一覧の画面が受ける編集の起点（配る書き出し・差分の表示中は引き渡さない） */
export type ScreenEdit = {
  /** 項目の ID → マーカーの種類（保存待ちの編集がある項目だけ） */
  marks: Record<string, PendingMarkKind>;
  /** 追加する項目（`id` は仮の ID） */
  adds: Item[];
  /** 「項目を追加」を押したとき */
  onAdd: () => void;
};

/** 追加する項目の仮の ID の頭 */
export const NEW_ID_PREFIX = "new-";

/** 設定の編集の向け先 */
export const SETTINGS_TARGET = "settings";

/** ワークスペースルール（ワークスペースの直下の CLAUDE.md）の編集とコメントの向け先 */
export const WORKSPACE_RULE_TARGET = "workspace-rule";

/** ローカルルール（ワークスペースの直下の CLAUDE.local.md）の編集とコメントの向け先 */
export const LOCAL_RULE_TARGET = "local-rule";

/** 直下の 2 つのほかの CLAUDE.md の編集とコメントの向け先の接頭辞（後ろに実体の絶対パスが続く） */
export const CLAUDE_MD_TARGET_PREFIX = "claude-md:";

/** ワークスペースの直下の 2 つのファイル（`local` はローカルルール、`workspace` はワークスペースルール）。一覧の `id` と同じ値 */
export type RuleKey = "local" | "workspace";

/** 直下のファイルごとの、編集・コメントの向け先とファイル名 */
export const RULES = {
  local: { target: LOCAL_RULE_TARGET, file: "CLAUDE.local.md" },
  workspace: { target: WORKSPACE_RULE_TARGET, file: "CLAUDE.md" },
} as const satisfies Record<RuleKey, { target: string; file: string }>;

/** 直下の 2 つのファイルのうち、向け先が一致するもの */
const directRuleOf = (target: string | null) => Object.values(RULES).find((rule) => rule.target === target);

/** 向け先が CLAUDE.md か。適用されている一覧にあるかは確認しない */
export const isClaudeMdTarget = (target: string | null): boolean => directRuleOf(target) !== undefined || target?.startsWith(CLAUDE_MD_TARGET_PREFIX) === true;

/** コメント・スレッドの向けた先の表示名（CLAUDE.md はファイル名、項目は ID）。一覧を参照しない箇所と、一覧に無い向け先に使用する */
export const targetLabel = (target: string): string => directRuleOf(target)?.file ?? (target.startsWith(CLAUDE_MD_TARGET_PREFIX) ? target.slice(target.lastIndexOf("/") + 1) : target);

/** 値の入った案（記号と中身）を作る */
const optionOf = ({ key, value }: { key: string; value: unknown }): Option => {
  return { key, content: "", ...(value as Partial<Option>) };
};

/** 記録のコピーに保存待ちの編集を溜めた順に適用し、画面に出す値を返却する（元の記録は変えない） */
// eslint-disable-next-line sonarjs/cognitive-complexity -- 分岐を 1 か所で読み込めるように保つ
export const applyEdits = ({ data, edits }: { data: MindmapData; edits: readonly PendingEdit[] }): MindmapData => {
  const applied = structuredClone(data);
  const find = (id: string): Item | undefined => {
    for (const kind of KIND_KEYS) {
      const found = applied[kind].find((item) => item.id === id);
      if (found !== undefined) return found;
    }
    return undefined;
  };
  for (const edit of edits) {
    const key = edit.key ?? "";
    if (edit.op === "setting") {
      (applied.settings as unknown as Record<string, unknown>)[key] = edit.value;
    } else if (edit.op === "item-add") {
      const kind = key as Kind;
      if (!KIND_KEYS.includes(kind)) continue;
      const values = { ...(edit.value as Record<string, unknown>) };
      const item = { id: edit.target, created: edit.created, updated: edit.created, ...values } as unknown as Item;
      // 本文の文字列は、本文の配置先に移す
      if (typeof values["body"] === "string") {
        item.body = `${edit.target}.mark.md`;
        applied.bodies[item.body] = values["body"];
      }
      applied[kind].push(item);
    } else {
      const item = find(edit.target);
      if (item === undefined) continue;
      if (edit.op === "set") {
        if (key === "body") {
          const name = item.body ?? `${item.id}.mark.md`;
          item.body = name;
          applied.bodies[name] = typeof edit.value === "string" ? edit.value : "";
        } else if (edit.value === null) {
          Reflect.deleteProperty(item, key);
        } else {
          (item as Record<string, unknown>)[key] = edit.value;
        }
      } else if (edit.op === "option-add") {
        item.options = [...(item.options ?? []), optionOf({ key, value: edit.value })];
      } else if (edit.op === "option-edit") {
        item.options = (item.options ?? []).map((option) =>
          option.key === key ? { ...option, ...(edit.value as Partial<Option>) } : option,
        );
      } else if (edit.op === "adopt") {
        item.options = (item.options ?? []).map((option) => ({ ...option, adopted: option.key === edit.value }));
      }
    }
  }
  return applied;
};

/** 項目（`key` を引き渡せばそのキーか案）に付ける保存待ちのマーカーの種類。該当する編集が無ければ null */
export const pendingMarkOf = ({
  edits,
  blocked,
  target,
  key,
}: {
  edits: readonly PendingEdit[];
  blocked: ReadonlySet<string>;
  target: string;
  key?: string;
}): PendingMarkKind | null => {
  const hits = edits.filter((edit) => {
    if (edit.target !== target) return false;
    // キーを引き渡さないときは、その項目への編集の全て
    if (key === undefined) return true;
    return edit.key === key || (edit.op === "adopt" && edit.value === key);
  });
  if (hits.length === 0) return null;
  if (hits.some((edit) => blocked.has(edit.id))) return "blocked";
  if (key === undefined && hits.some((edit) => edit.op === "item-remove")) return "remove";
  return "pending";
};
