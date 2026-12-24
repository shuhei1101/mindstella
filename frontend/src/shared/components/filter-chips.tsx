// 絞り込みの条件のチップ。× で 1 つ解除し、末尾の「すべて解除」で全ての条件を解除する
import { Button } from "@mantine/core";

import { Icon } from "@/shared/components/icon";
import { TEXT_FILTER_PREFIX, withoutKey, type Filters } from "@/shared/core/filters";

import classes from "./filter-chips.module.css";

type FilterChipsProps = {
  filters: Filters;
  labels: Record<string, string>;
  tagMatch?: "all" | "any";
  onFilter: (filters: Filters) => void;
  /** チェックで表せないタグの式の文。無ければ出さない */
  tagExprText?: string;
  onClearTagExpr?: () => void;
  /** 引き渡すと「お気に入りのみ」のチップを先頭に出し、× で「お気に入りだけを表示する」を解除する */
  onClearFavoritesOnly?: () => void;
};

/** 「お気に入りだけを表示する」のチップの文言 */
const FAVORITES_ONLY_CHIP = "お気に入りのみ";

const Chip = ({ text, onClear }: { text: string; onClear: () => void }) => (
  <span className={classes.chip}>
    {text}
    <button type="button" aria-label={`${text} の条件を解除`} data-tooltip={`${text} の条件を解除`} className={classes.clear} onClick={onClear}>
      <Icon name="x" className={classes.icon} />
    </button>
  </span>
);

export const FilterChips = ({ filters, labels, tagMatch = "all", onFilter, tagExprText, onClearTagExpr, onClearFavoritesOnly }: FilterChipsProps) => {
  const chips = Object.entries(filters).flatMap(([key, values]) => {
    if (key.startsWith(TEXT_FILTER_PREFIX)) {
      const name = labels[key.slice(TEXT_FILTER_PREFIX.length)] ?? key.slice(TEXT_FILTER_PREFIX.length);
      const joint = /[A-Za-z0-9]$/.test(name) ? " " : "";
      return values.map((value) => ({ id: `${key}:${value}`, text: `${name}${joint}に「${value}」を含む`, next: withoutKey({ filters, key }) }));
    }
    return values.map((value) => {
      const rest = values.filter((candidate) => candidate !== value);
      const label = key === "tags" && tagMatch === "any" && values.length > 1 ? `${labels[key] ?? key}（どれかを含む）` : (labels[key] ?? key);
      return { id: `${key}:${value}`, text: `${label}: ${value}`, next: rest.length === 0 ? withoutKey({ filters, key }) : { ...filters, [key]: rest } };
    });
  });
  const exprChip = tagExprText !== undefined && onClearTagExpr !== undefined;
  return (
    <div className={classes.chips}>
      {onClearFavoritesOnly === undefined ? null : <Chip text={FAVORITES_ONLY_CHIP} onClear={onClearFavoritesOnly} />}
      {exprChip ? <Chip text={`${labels["tags"] ?? "タグ"}: ${tagExprText}`} onClear={onClearTagExpr} /> : null}
      {chips.map((chip) => (
        <Chip key={chip.id} text={chip.text} onClear={() => { onFilter(chip.next); }} />
      ))}
      {chips.length > 0 || exprChip || onClearFavoritesOnly !== undefined ? (
        <Button
          variant="subtle"
          onClick={() => {
            onClearTagExpr?.();
            onClearFavoritesOnly?.();
            onFilter({});
          }}
        >
          すべて解除
        </Button>
      ) : null}
    </div>
  );
};
