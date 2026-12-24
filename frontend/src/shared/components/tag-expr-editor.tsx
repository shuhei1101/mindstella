// タグの条件の詳細の編集。条件（含む・含まない）と束（すべて一致・いずれか一致・一致しない）を入れ子で組む
import { ActionIcon, Button, NativeSelect } from "@mantine/core";
import { useId } from "react";

import { ChipsInput } from "@/shared/components/chips-input";
import { Icon } from "@/shared/components/icon";
import { MAX_TAG_EXPR_LAYERS, type PresetCondition, type PresetFilter } from "@/shared/core/presets";

import classes from "./tag-expr-editor.module.css";

/** 選択できるタグ 1 つ */
export type TagChoice = { value: string; count: number };

type TagExprEditorProps = {
  expr: PresetFilter;
  tags: TagChoice[];
  onChange: (expr: PresetFilter) => void;
};

type BundleKind = "and" | "or" | "not";

const BUNDLE_LABEL = { and: "すべて一致", or: "いずれか一致", not: "一致しない" } as const satisfies Record<BundleKind, string>;

const BUNDLE_KINDS: readonly BundleKind[] = ["and", "or", "not"];

const emptyCondition = (): PresetCondition => ({ field: "tags", op: "eq", values: [] });

const kindOf = (node: PresetFilter): BundleKind | null => {
  if ("and" in node) return "and";
  if ("or" in node) return "or";
  if ("not" in node) return "not";
  return null;
};

const childrenOf = (node: PresetFilter): PresetFilter[] => {
  if ("and" in node) return node.and;
  if ("or" in node) return node.or;
  if ("not" in node) return [node.not];
  return [];
};

/** 束の種類と子から束を作る。`not` は子が 2 つ以上なら `and` に包んで 1 つの子にする */
const bundleOf = ({ kind, children }: { kind: BundleKind; children: PresetFilter[] }): PresetFilter => {
  if (kind === "not") return { not: children.length === 1 && children[0] !== undefined ? children[0] : { and: children.length === 0 ? [emptyCondition()] : children } };
  return kind === "and" ? { and: children } : { or: children };
};

/** 束の種類を切り替える。`not` から戻すときは、包んだ `and` の子を展開する */
const switchBundle = ({ node, kind }: { node: PresetFilter; kind: BundleKind }): PresetFilter => {
  const children = "not" in node && "and" in node.not ? node.not.and : childrenOf(node);
  return bundleOf({ kind, children });
};

/** 選択したタグだけをチップで出し、候補つきの入力欄でタグを追加する。候補に無いタグは追加しない */
const TagPicker = ({ values, tags, onChange }: { values: string[]; tags: TagChoice[]; onChange: (values: string[]) => void }) => {
  const controlId = useId();
  const names = tags.map((tag) => tag.value);
  return (
    <ChipsInput
      controlId={controlId}
      name="タグ"
      hint="タグを入力"
      values={values}
      suggestions={names.filter((name) => !values.includes(name))}
      validate={(value) => (names.includes(value) ? { value } : { error: "該当するタグはありません" })}
      onChange={({ values: next }) => {
        onChange(next.map((entry) => (typeof entry === "string" ? entry : entry.name)));
      }}
    />
  );
};

type RowProps = { tags: TagChoice[]; onRemove: (() => void) | null };

const ConditionRow = ({ node, tags, onChange, onRemove }: RowProps & { node: PresetCondition; onChange: (node: PresetCondition) => void }) => (
  <div className={classes.condition}>
    <div className={classes.row}>
      <NativeSelect
        aria-label="タグの比較方法"
        className={classes.select}
        value={node.op}
        onChange={(event) => {
          onChange({ ...node, op: event.target.value === "ne" ? "ne" : "eq" });
        }}
      >
        <option value="eq">含む</option>
        <option value="ne">含まない</option>
      </NativeSelect>
      {node.op === "eq" && node.values.length > 1 ? (
        <NativeSelect
          aria-label="選択したタグの組み合わせ"
          className={classes.select}
          value={node.match ?? "any"}
          onChange={(event) => {
            onChange(event.target.value === "all" ? { ...node, match: "all" } : { field: node.field, op: node.op, values: node.values });
          }}
        >
          <option value="all">すべて</option>
          <option value="any">いずれか</option>
        </NativeSelect>
      ) : null}
      {onRemove === null ? null : (
        <ActionIcon variant="subtle" aria-label="条件削除" data-tooltip="条件削除" className={classes.remove} onClick={onRemove}>
          <Icon name="x" />
        </ActionIcon>
      )}
    </div>
    <TagPicker values={node.values} tags={tags} onChange={(values) => { onChange({ ...node, values }); }} />
  </div>
);

const Node = ({ node, tags, layer, onChange, onRemove }: RowProps & { node: PresetFilter; layer: number; onChange: (node: PresetFilter) => void }) => {
  const kind = kindOf(node);
  if (kind === null) return <ConditionRow node={node as PresetCondition} tags={tags} onChange={onChange} onRemove={onRemove} />;
  const children = childrenOf(node);
  const replaceChild = ({ index, next }: { index: number; next: PresetFilter }): void => {
    onChange(bundleOf({ kind, children: children.map((child, at) => (at === index ? next : child)) }));
  };
  const removeChild = (index: number): void => {
    onChange(bundleOf({ kind, children: children.filter((_, at) => at !== index) }));
  };
  return (
    <div data-nested={layer > 1 || undefined} className={classes.group}>
      <div className={classes.row}>
        <NativeSelect
          aria-label="条件の組み合わせ"
          className={classes.select}
          value={kind}
          onChange={(event) => {
            const next = BUNDLE_KINDS.find((value) => value === event.target.value) ?? kind;
            onChange(switchBundle({ node, kind: next }));
          }}
        >
          {BUNDLE_KINDS.map((value) => (
            <option key={value} value={value}>
              {BUNDLE_LABEL[value]}
            </option>
          ))}
        </NativeSelect>
        {onRemove === null ? null : (
          <ActionIcon variant="subtle" aria-label="グループ削除" data-tooltip="グループ削除" className={classes.remove} onClick={onRemove}>
            <Icon name="x" />
          </ActionIcon>
        )}
      </div>
      <div className={classes.children}>
        {children.map((child, index) => (
          <Node
            // 式の子は ID を持たず、並び順で区別する
            key={index}
            node={child}
            tags={tags}
            layer={layer + 1}
            onChange={(next) => { replaceChild({ index, next }); }}
            onRemove={children.length > 1 ? () => { removeChild(index); } : null}
          />
        ))}
      </div>
      {kind === "not" ? null : (
        <div className={classes.add}>
          <Button variant="default" onClick={() => { onChange(bundleOf({ kind, children: [...children, emptyCondition()] })); }}>
            <Icon name="plus" />
            条件追加
          </Button>
          {layer < MAX_TAG_EXPR_LAYERS ? (
            <Button variant="default" onClick={() => { onChange(bundleOf({ kind, children: [...children, { and: [emptyCondition()] }] })); }}>
              <Icon name="plus" />
              グループ追加
            </Button>
          ) : null}
        </div>
      )}
    </div>
  );
};

export const TagExprEditor = ({ expr, tags, onChange }: TagExprEditorProps) => {
  // 最上位は常に束にして、条件の追加と組み合わせ方の切り替えを出す
  const root: PresetFilter = kindOf(expr) === null ? { and: [expr] } : expr;
  return <Node node={root} tags={tags} layer={1} onChange={onChange} onRemove={null} />;
};
