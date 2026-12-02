// トップバーの下の通知・警告のバーの本文。狭い幅では 1 行に折りたたんで末尾を「…」にし、収まらないときだけ本文の横の開閉のボタンで全文を開く
import { useId, useRef, useState, type ReactNode } from "react";

import { Icon } from "@/shared/components/icon";
import { Button } from "@/shared/components/ui/button";
import { useOverflows } from "@/shared/hooks/use-overflows";
import { cn } from "@/shared/lib/cn";

export type BandFoldProps = {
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
      <div ref={box} id={textId} role={role} data-part="band-text" className={cn("min-w-0 flex-1 wrap-anywhere", open ? undefined : "max-sm:line-clamp-1")}>
        {children}
      </div>
      {exceeds || open ? (
        <Button variant="ghost" size="icon" className="flex-none" aria-expanded={open} aria-controls={textId} aria-label={open ? "通知を折りたたむ" : "通知の全文を表示"} title={open ? "通知を折りたたむ" : "通知の全文を表示"} onClick={() => { setOpen((value) => !value); }}>
          <Icon name="chev" className={open ? "-rotate-90" : "rotate-90"} />
        </Button>
      ) : null}
    </>
  );
};
