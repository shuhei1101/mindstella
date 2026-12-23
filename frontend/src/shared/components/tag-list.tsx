// タグの並び（部品設計『タグの並び.tsx』）。記録の順のまま並べ、主題のタグは枠と文字を 1 段濃くする
import { VisuallyHidden } from "@mantine/core";

import { Icon } from "@/shared/components/icon";
import type { Tag } from "@/shared/core/records";

import classes from "./tag-list.module.css";

type TagListProps = { values?: readonly (Tag | string)[] | undefined; onSelect?: ((name: string) => void) | undefined };

export const TagList = ({ values = [], onSelect }: TagListProps) => (
  <>
    {values.map((value) => {
      const name = typeof value === "string" ? value : value.name;
      const isMain = typeof value !== "string" && value.main === true;
      const body = (
        <>
          {isMain ? <Icon name="main" className={classes.icon} /> : null}
          {isMain ? <VisuallyHidden>主題</VisuallyHidden> : null}
          {name}
        </>
      );
      if (onSelect === undefined) {
        return (
          <span key={name} title={isMain ? "主題" : undefined} data-main={isMain || undefined} className={classes.tag}>
            {body}
          </span>
        );
      }
      return (
        // 押せる範囲は枠の内側から上下へ 4px ずつ広げて高さ 24px にする（枠を含む見た目は 18px）。並べる親の行の間は 6px 以上にする
        <button
          key={name}
          type="button"
          data-tag={name}
          title={`タグ「${name}」で絞り込む`}
          aria-label={`タグ「${name}」で絞り込む${isMain ? "（主題）" : ""}`}
          data-main={isMain || undefined}
          className={`${classes.tag} ${classes.tagButton}`}
          onClick={(event) => {
            event.stopPropagation();
            onSelect(name);
          }}
        >
          {body}
        </button>
      );
    })}
  </>
);
