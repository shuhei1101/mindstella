// スレッドの見出しのタイトル。書き込みの並びの位置によらず 1 行にして末尾を「…」にし、収まらないときだけタイトルの下の行の開閉のボタンで全文を開く
import { Button } from "@mantine/core";
import { useId, useRef, useState } from "react";

import { Icon } from "@/shared/components/icon";
import { RecordText } from "@/shared/components/record-text";
import type { LookupRecordId } from "@/shared/core/record-ids";
import { useOverflows } from "@/shared/hooks/use-overflows";

import classes from "./thread-title.module.css";

type ThreadTitleProps = {
  title: string;
  /** タイトルの中の ID から記録の項目・スレッドを検索する */
  lookup: LookupRecordId;
  /** タイトルの中の ID のリンクを押したとき */
  onOpen?: (id: string) => void;
};

type TitleToggleProps = { open: boolean; controls: string; onToggle: () => void };

/** 1 行に省略したタイトルの全文を開く・閉じるボタン。タイトルの下の行に配置する */
const TitleToggle = ({ open, controls, onToggle }: TitleToggleProps) => (
  <Button variant="subtle" aria-expanded={open} aria-controls={controls} data-part="more" aria-label={open ? "タイトルを折りたたむ" : "タイトルの続きを表示"} className={classes.toggle} onClick={onToggle}>
    <Icon name="chev" className={open ? classes.chevronOpen : classes.chevron} />
    <span>{open ? "折りたたむ" : "続きを表示"}</span>
  </Button>
);

export const ThreadTitle = ({ title, lookup, onOpen }: ThreadTitleProps) => {
  const textId = useId();
  const box = useRef<HTMLSpanElement>(null);
  const [open, setOpen] = useState(false);
  const exceeds = useOverflows({ box, axis: "inline", open });
  const clamped = exceeds && !open;
  return (
    <span data-part="thread-title" data-clamped={clamped ? "" : undefined} className={classes.title}>
      <span
        ref={box}
        id={textId}
        title={open ? undefined : title}
        // 全文を開いた間は見出しの中でスクロールするため、キーボードでもスクロールの領域へ移れるようにする
        {...(open ? { tabIndex: 0, role: "region", "aria-label": "スレッドのタイトルの全文" } : {})}
        data-open={open || undefined}
        className={classes.text}
      >
        <RecordText text={title} mode="link" lookup={lookup} {...(onOpen === undefined ? {} : { onOpen })} />
      </span>
      {exceeds || open ? <TitleToggle open={open} controls={textId} onToggle={() => { setOpen((value) => !value); }} /> : null}
    </span>
  );
};
