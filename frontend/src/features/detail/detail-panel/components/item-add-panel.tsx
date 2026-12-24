// 項目の追加の入力（画面設計『検討事項.tsx』の「項目を追加」）。タイトルを離れたときに `item-add` を 1 件溜め、残りのキーと案は返った仮の ID で同じ編集の `value` を書き換える
import { ActionIcon } from "@mantine/core";
import { useEffect, useRef, useState } from "react";

import { DetailEditor, type EditChange } from "@/features/detail/detail-panel/components/detail-editor";
import { Icon } from "@/shared/components/icon";
import { NEW_ID_PREFIX, type PendingEdit } from "@/shared/core/edits";
import { KIND_SPECS, statusWith, TASK_TYPES, type Kind } from "@/shared/core/kinds";
import { tagNames, type Item, type Option, type RecordIndex } from "@/shared/core/records";
import { useAddEdit } from "@/shared/hooks/use-edits";
import { useEscapeLayer } from "@/shared/hooks/use-escape-close";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import { usePanelFrontStore } from "@/shared/stores/panel-front-store";

import classes from "./item-add-panel.module.css";

/** 案を採用したときの検討事項の状態 */
const ADOPTED_DECISION_STATUS = statusWith({ kind: "decisions", role: "adopted" });

/** 今日の日付（JST の YYYY-MM-DD） */
const todayJst = (): string => new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Tokyo" }).format(new Date());

/** 追加する項目の最初の値（スキーマで必須のキーを、保存で弾かれない値で埋める） */
const addDefaults = ({ kind, today }: { kind: Kind; today: string }): Record<string, unknown> => {
  const defaults: Record<Kind, Record<string, unknown>> = {
    decisions: { status: statusWith({ kind: "decisions", role: "initial" }) },
    tasks: { status: statusWith({ kind: "tasks", role: "initial" }), task_type: TASK_TYPES[0] },
    research: { question: "" },
    docs: { status: statusWith({ kind: "docs", role: "initial" }), doc_type: "文書", body: "" },
    terms: { meaning: "" },
    notes: { content: "" },
    logs: { date: today },
  };
  return defaults[kind];
};

/** 案の操作を `value` の `options` に適用する（`adopt` では選んだ案だけを採用にし、状態を決定済みにする） */
const applyOption = ({ value, change: { op, key, value: input } }: { value: Record<string, unknown>; change: EditChange }): void => {
  let options = ((value["options"] as Option[] | undefined) ?? []).map((option) => ({ ...option }));
  const content = (input as { content?: string } | null)?.content ?? "";
  if (op === "option-add") options.push({ key, content });
  else if (op === "option-edit") options = options.map((option) => (option.key === key ? { ...option, content } : option));
  else if (op === "option-remove") options = options.filter((option) => option.key !== key);
  else if (op === "adopt") {
    for (const option of options) {
      if (option.key === input) option.adopted = true;
      else delete option.adopted;
    }
    if (input !== null) value["status"] = ADOPTED_DECISION_STATUS;
  }
  if (options.length === 0) delete value["options"];
  else value["options"] = options;
};

/** 送信の並び。前の送信が終わってから次を送信する */
type AddSend = { target: string | null; value: Record<string, unknown>; tail: Promise<void> };

type ItemAddPanelProps = {
  kind: Kind;
  target: string | null;
  index: RecordIndex;
  edits: readonly PendingEdit[];
  /** グレーアウトの下にならず、左のパネルと重なり順を競うか */
  overlapsLeft?: boolean;
  /** 画面の幅によらず、左のパネルより前に出すか */
  raised?: boolean;
  /** 後ろの画面として操作できなくするか */
  inert?: boolean;
};

export const ItemAddPanel = ({ kind, target, index, edits, overlapsLeft = false, raised = false, inert = false }: ItemAddPanelProps) => {
  const add = useAddEdit();
  const openAdded = useEditSessionStore((state) => state.openAdded);
  const closeAdd = useEditSessionStore((state) => state.closeAdd);
  const front = usePanelFrontStore((state) => state.front === "detail");
  const bringToFront = usePanelFrontStore((state) => state.bringToFront);
  // 開く経路が 1 つではないため、描き始めたときに前に出す
  useEffect(() => {
    bringToFront("detail");
  }, [bringToFront]);
  useEscapeLayer({ layer: "right", onEscape: closeAdd });
  const [failure, setFailure] = useState<string | null>(null);
  const initial = (): Record<string, unknown> => {
    const entry = edits.find((edit) => edit.op === "item-add" && edit.target === target);
    return entry === undefined ? addDefaults({ kind, today: todayJst() }) : { ...(entry.value as Record<string, unknown>) };
  };
  const [value, setValue] = useState(initial);
  const send = useRef<AddSend>({ target, value, tail: Promise.resolve() });
  const onChange = (change: EditChange): void => {
    const current = send.current;
    current.tail = current.tail.then(async () => {
      const next = { ...current.value };
      if (change.op !== "set") applyOption({ value: next, change });
      else if (change.value === null) Reflect.deleteProperty(next, change.key);
      else next[change.key] = change.value;
      current.value = next;
      setValue(next);
      // タイトルを書き込むまでは溜めない
      if (current.target === null && (typeof next["title"] !== "string" || next["title"].trim() === "")) return;
      try {
        setFailure(null);
        const reply = await add.mutateAsync({ ...(current.target === null ? {} : { target: current.target }), op: "item-add", key: kind, value: next });
        if (current.target === null) {
          current.target = (reply.data as { target: string }).target;
          openAdded({ kind, target: current.target });
        }
      } catch (error) {
        setFailure((error as Error).message);
      }
    });
  };
  const values: Record<string, unknown> = { id: target ?? NEW_ID_PREFIX, title: "", ...value };
  const item = values as Item;
  return (
    <aside
      aria-label={`${KIND_SPECS[kind].label}を追加`}
      inert={inert}
      data-raised={raised || undefined}
      data-layer={overlapsLeft ? (front ? "front" : "back") : undefined}
      className={classes.panel}
      onPointerDownCapture={() => { bringToFront("detail"); }}
      onFocusCapture={() => { bringToFront("detail"); }}
    >
      <div className={classes.header}>
        <h2 tabIndex={-1} className={classes.title}>{`${KIND_SPECS[kind].label}を追加`}</h2>
        <ActionIcon variant="subtle" aria-label="追加の入力を閉じる" data-tooltip="閉じる（Esc）" aria-keyshortcuts="Escape" onClick={closeAdd}>
          <Icon name="x" />
        </ActionIcon>
      </div>
      <div className={classes.body}>
        <DetailEditor index={index} kind={kind} item={item} marks={{}} blocked={{}} removing={false} removePending={false} removedOptions={[]} referrers={[]} usedTags={[...new Set([...index.byId.values()].flatMap(({ item: other }) => tagNames(other.tags)))]} body={typeof value["body"] === "string" ? value["body"] : ""} onChange={onChange} onRemove={closeAdd} onCancelRemove={closeAdd} />
        {failure === null ? null : (
          <p role="alert" className={classes.error}>
            <Icon name="alert" className={classes.icon} />
            {failure}
          </p>
        )}
      </div>
    </aside>
  );
};
