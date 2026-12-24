// 関係する項目のセクション
import { StatusMark } from "@/shared/components/icon";
import { RecordText } from "@/shared/components/record-text";
import type { LookupRecordId } from "@/shared/core/record-ids";
import { titleOf, type RecordIndex } from "@/shared/core/records";

import classes from "./related-list.module.css";

type RelatedListProps = {
  label: string;
  ids: readonly string[];
  index: RecordIndex;
  /** 関係する項目のタイトルの中の ID から記録の項目・スレッドを検索する */
  lookup: LookupRecordId;
  /** ID のボタンと、タイトルの中の ID のリンクを押したとき */
  onOpen: (id: string) => void;
};

export const RelatedList = ({ label, ids, index, lookup, onOpen }: RelatedListProps) =>
  ids.length === 0 ? null : (
    <section className={classes.section}>
      <h3 className={classes.heading}>{label}</h3>
      <ul className={classes.section}>
        {ids.map((id) => {
          const status = index.byId.get(id)?.item.status;
          const title = titleOf({ index, id });
          return (
            <li key={id} className={classes.item}>
              <button type="button" data-id={id} className={classes.button} onClick={() => { onOpen(id); }}>
                {id}
              </button>
              {/* 行の幅で省略したタイトルの全文を、見出しのタイトルと同じくポインターを重ねて出す */}
              <span className={classes.meta} title={title === "" ? undefined : title}>
                <RecordText text={title} mode="link" lookup={lookup} onOpen={onOpen} />
              </span>
              {status === undefined ? null : (
                <span className={classes.kind}>
                  <StatusMark status={status} />
                  {status}
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
