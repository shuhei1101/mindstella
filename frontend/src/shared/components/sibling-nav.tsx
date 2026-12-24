// 元の画面の今の並びで、前後の項目へ移るボタンと並びの中の位置（詳細パネル・詳細の全画面の見出しに配置する）
import { ActionIcon } from "@mantine/core";

import { Icon } from "@/shared/components/icon";

import classes from "./sibling-nav.module.css";

export type SiblingNavProps = {
  /** 並びの中の今の項目の位置（1 始まり） */
  position: number;
  /** 並びの件数 */
  total: number;
  onPrev: () => void;
  onNext: () => void;
  /** ボタンの `aria-keyshortcuts` と `title` に添えるキー（キーを受けないときは null） */
  keys?: { prev: string; next: string } | null | undefined;
};

const titleOf = ({ label, key }: { label: string; key: string | undefined }): string => (key === undefined ? label : `${label}（${key.toUpperCase()}）`);

export const SiblingNav = ({ position, total, onPrev, onNext, keys = null }: SiblingNavProps) => (
  <div role="group" aria-label="一覧の並び" className={classes.nav}>
    <ActionIcon variant="subtle" aria-label="一覧の前の項目" data-tooltip={titleOf({ label: "一覧の前の項目", key: keys?.prev })} aria-keyshortcuts={keys?.prev} disabled={position <= 1} onClick={onPrev}>
      <Icon name="chev" className={classes.prev} />
    </ActionIcon>
    {/* 見出しが狭い（見出しの `@container` が md 未満）ときは位置を省く */}
    <span className={classes.position}>
      {position} / {total}
    </span>
    <ActionIcon variant="subtle" aria-label="一覧の次の項目" data-tooltip={titleOf({ label: "一覧の次の項目", key: keys?.next })} aria-keyshortcuts={keys?.next} disabled={position >= total} onClick={onNext}>
      <Icon name="chev" className={classes.next} />
    </ActionIcon>
  </div>
);
