// トップバーの下の通知・警告のバーの本文。狭い幅では 1 行に折りたたんで末尾を「…」にし、収まらないときだけ本文の横の開閉のボタンで全文を開く
import { ActionIcon } from "@mantine/core";
import { useId, useRef, useState, type ReactNode } from "react";

import { Icon } from "@/shared/components/icon";
import { useOverflows } from "@/shared/hooks/use-overflows";

import classes from "./band-fold.module.css";

type BandFoldProps = {
  children: ReactNode;
  /** 本文を読み上げる役割。バーの外側が役割を持つときは省く */
  role?: "status";
};

export const BandFold = ({ children, role }: BandFoldProps) => {
  const textId = useId();
  const box = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const exceeds = useOverflows({ box, axis: "block", open });
  return (
    <>
      <div ref={box} id={textId} role={role} data-part="band-text" data-open={open || undefined} className={classes.text}>
        {children}
      </div>
      {exceeds || open ? (
        <ActionIcon variant="subtle" className={classes.toggle} aria-expanded={open} aria-controls={textId} aria-label={open ? "通知を折りたたむ" : "通知の全文を表示"} data-tooltip={open ? "通知を折りたたむ" : "通知の全文を表示"} onClick={() => { setOpen((value) => !value); }}>
          <Icon name="chev" className={open ? classes.chevronOpen : classes.chevron} />
        </ActionIcon>
      ) : null}
    </>
  );
};
