// 削除した項目のバー（部品設計『削除した項目のバー.tsx』）。削除した項目は中身が残らないため、押せる要素にしない
import { DiffMark } from "@/shared/components/diff-mark";
import { RecordText } from "@/shared/components/record-text";
import type { LookupRecordId } from "@/shared/core/record-ids";

import classes from "./removed-band.module.css";

type RemovedBandProps = {
  items: { id: string; title: string }[];
  /** 削除したときのタイトルの中の ID から記録の項目・スレッドを検索する */
  lookup: LookupRecordId;
  /** タイトルの中の ID のリンクを押したとき */
  onOpen?: (id: string) => void;
};

export const RemovedBand = ({ items, lookup, onOpen }: RemovedBandProps) =>
  items.length === 0 ? null : (
    <section aria-label="この時点で削除した項目" className={classes.section}>
      <h2 className={classes.title}>
        削除した項目
        <span className={classes.count}>{items.length}</span>
      </h2>
      <ul className={classes.list}>
        {items.map((item) => (
          <li key={item.id} data-removed-id={item.id} className={classes.item}>
            <DiffMark kind="removed" />
            <span className={classes.id}>{item.id}</span>
            <span className={classes.itemTitle}>
              <RecordText text={item.title} mode="link" lookup={lookup} {...(onOpen === undefined ? {} : { onOpen })} />
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
