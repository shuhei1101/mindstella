// 保存待ちのパネル（画面設計『保存待ちのパネル.tsx』）。保存待ちの編集を項目ごとに並べ、1 件ずつ取り消し、まとめて保存する
import { ActionIcon, VisuallyHidden } from "@mantine/core";

import { LeftPanel } from "@/shared/components/left-panel";
import { RecordText } from "@/shared/components/record-text";
import type { LookupRecordId } from "@/shared/core/record-ids";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { Icon } from "@/shared/components/icon";
import { BlockedNote } from "@/shared/components/blocked-note";
import { TagList } from "@/shared/components/tag-list";
import { AppError } from "@/shared/core/app-error";
import type { ClaudeMdFile } from "@/shared/api/generated/model";
import { claudeMdFileOf, targetFolderOf, targetNameOf, targetScopeOf } from "@/shared/core/claude-md";
import { isClaudeMdTarget, SETTINGS_TARGET, type PendingEdit } from "@/shared/core/edits";
import { toText } from "@/shared/core/format";
import { ITEM_KEY_LABELS, KIND_SPECS, type Kind } from "@/shared/core/kinds";
import { type RecordIndex, type Relation, type RelationType, type Tag } from "@/shared/core/records";
import { useClaudeMdList } from "@/shared/hooks/use-claude-md";
import { useCancelEdit, useSaveEdits } from "@/shared/hooks/use-edits";
import { useEscapeLayer } from "@/shared/hooks/use-escape-close";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import { useSingleFlight } from "@/shared/hooks/use-single-flight";
import { PendingButton } from "@/shared/components/pending-button";

import classes from "./pending-edits-panel.module.css";

const SETTING_LABELS: Record<string, string> = { summary: "題名", description: "説明", links: "関連する場所", history_limit: "保持する回数" };

/** 値を 1 行の文字にする（空は「（空）」、配列は「、」でつなぐ） */
/** 関係の種類の表示名 */
const RELATION_NAMES: Record<RelationType, string> = { depends_on: "前提", parent: "親", for: "向けた検討事項", see_also: "関連" };

/** 値が関係の 1 件（`{to, type}`）か */
const isRelation = (value: unknown): value is Relation => {
  if (typeof value !== "object" || value === null) return false;
  const record = value as Record<string, unknown>;
  return typeof record["to"] === "string" && typeof record["type"] === "string" && record["type"] in RELATION_NAMES;
};

const flat = (value: unknown): string => {
  if (value === undefined || value === null || value === "") return "（空）";
  if (Array.isArray(value)) return value.length === 0 ? "（空）" : value.map(flat).join("、");
  if (value === true) return "はい";
  if (value === false) return "いいえ";
  // 関係の 1 件は「{種類の表示名}: {相手の ID}」
  if (isRelation(value)) return `${RELATION_NAMES[value.type]}: ${value.to}`;
  if (typeof value === "object") return JSON.stringify(value);
  return toText(value).replace(/\s+/g, " ");
};

type RowText = { what: string; before: string | Tag[] | null; after: string | Tag[] | null };

const contentOf = (value: unknown): unknown => (value as { content?: unknown } | null)?.content;

const rowText = (edit: PendingEdit): RowText => {
  const key = edit.key ?? "";
  switch (edit.op) {
    case "item-add":
      return { what: "項目追加", before: null, after: flat((edit.value as { title?: string } | null)?.title) };
    case "item-remove":
      return { what: "項目を削除", before: null, after: null };
    case "setting":
      return { what: SETTING_LABELS[key] ?? key, before: flat(edit.before), after: flat(edit.value) };
    case "option-add":
      return { what: `案 ${key} を追加`, before: null, after: flat(contentOf(edit.value)) };
    case "option-remove":
      return { what: `案 ${key} を削除`, before: null, after: null };
    case "option-edit":
      return { what: `案 ${key}`, before: flat(contentOf(edit.before) ?? edit.before), after: flat(contentOf(edit.value)) };
    case "adopt":
      return { what: "採用する案", before: flat(edit.before ?? "なし"), after: flat(edit.value) };
    case "set":
    default:
      if (key === "body") return { what: "本文", before: null, after: null };
      if (key === "tags") return { what: "タグ", before: Array.isArray(edit.before) ? (edit.before as Tag[]) : flat(edit.before), after: Array.isArray(edit.value) ? (edit.value as Tag[]) : flat(edit.value) };
      return { what: ITEM_KEY_LABELS[key] ?? key, before: flat(edit.before), after: flat(edit.value) };
  }
};

const groupEdits = (edits: readonly PendingEdit[]): { target: string; edits: PendingEdit[] }[] => {
  const groups: { target: string; edits: PendingEdit[] }[] = [];
  for (const edit of edits) {
    const found = groups.find((group) => group.target === edit.target);
    if (found === undefined) groups.push({ target: edit.target, edits: [edit] });
    else found.edits.push(edit);
  }
  return groups;
};

const describeTarget = ({ target, edits, index, files }: { target: string; edits: readonly PendingEdit[]; index: RecordIndex; files: readonly ClaudeMdFile[] }): { kind: string; id: string | null; title: string } => {
  if (target === SETTINGS_TARGET) return { kind: "設定", id: null, title: index.data.settings.summary };
  if (isClaudeMdTarget(target)) return { kind: targetScopeOf({ files, target }) ?? "CLAUDE.md", id: null, title: [targetFolderOf({ files, target }), targetNameOf({ files, target })].filter((part) => part !== null).join("/") };
  const added = edits.find((edit) => edit.op === "item-add");
  if (added !== undefined) return { kind: `${KIND_SPECS[(added.key ?? "") as Kind].label}を追加`, id: null, title: (added.value as { title?: string }).title ?? "" };
  const entry = index.byId.get(target);
  return entry === undefined ? { kind: "項目", id: target, title: "" } : { kind: KIND_SPECS[entry.kind].label, id: target, title: entry.item.title };
};

const valueView = (value: string | Tag[]): ReactNode => {
  if (typeof value === "string") return value;
  return value.length === 0 ? flat(value) : <TagList values={value} />;
};

/** 編集の行の取り消すボタン。行が無ければ null */
const cancelButton = (id: string): HTMLElement | null => document.querySelector<HTMLElement>(`[data-cancel-edit="${CSS.escape(id)}"]`);

type PendingEditsPanelProps = {
  edits: readonly PendingEdit[];
  index: RecordIndex;
  /** まとまりの見出しのタイトルの中の ID から記録の項目・スレッドを検索する */
  lookup: LookupRecordId;
  onClose: () => void;
  onOpen: (target: string) => void;
  /** 前に出した右のパネルの後ろとして、操作できなくするか */
  inert?: boolean;
};

export const PendingEditsPanel = ({ edits, index, lookup, onClose, onOpen, inert = false }: PendingEditsPanelProps) => {
  useEscapeLayer({ layer: "left", onEscape: onClose });
  const { files } = useClaudeMdList();
  const save = useSaveEdits();
  const cancel = useCancelEdit();
  const flight = useSingleFlight();
  const blocked = useEditSessionStore((state) => state.blocked);
  const alert = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  // 直前の保存の失敗（サーバーが断った文か、サーバーに届かなかった）
  const [failure, setFailure] = useState<{ kind: "refused"; message: string } | { kind: "unreachable" } | null>(null);
  const setSaved = useEditSessionStore((state) => state.setSaved);
  const removals = edits.filter((edit) => edit.op === "item-remove").length;
  const blockedBy = new Map(blocked.map((entry) => [entry.id, entry]));
  const blockedEdits = edits.filter((edit) => blockedBy.has(edit.id));
  const nameOf = (edit: PendingEdit): string => {
    const who = describeTarget({ target: edit.target, edits: edits.filter((other) => other.target === edit.target), index, files });
    // CLAUDE.md は複数のファイルが並ぶため、ファイルを見分けられる題名を使用する
    return `${who.id ?? (isClaudeMdTarget(edit.target) ? who.title : who.kind)} の${rowText(edit).what}`;
  };
  // 開いたときに見出しへフォーカスを移す
  useEffect(() => {
    heading.current?.focus();
  }, []);
  // 書き込めない編集の通知を出したら、通知へフォーカスを移す
  useEffect(() => {
    if (blocked.length > 0) alert.current?.focus();
  }, [blocked]);
  const groups = groupEdits(edits);
  /** 編集 `id` の取り消しが終わった後に、`rows` の順で最初の行の取り消すボタンか、行が無ければ見出しへフォーカスを移す */
  const focusAfterCancel = ({ id, rows }: { id: string; rows: readonly string[] }): void => {
    const active = document.activeElement;
    // パネルを閉じたか、待つ間に別の要素へフォーカスを移していれば動かさない
    if (heading.current === null || (active !== null && active !== document.body && active !== cancelButton(id))) return;
    (rows.map(cancelButton).find((button) => button !== null) ?? heading.current).focus();
  };
  const cancelEdit = (id: string): void => {
    const order = groups.flatMap((group) => group.edits.map((edit) => edit.id));
    let rows = order.slice(order.indexOf(id));
    const task = async (): Promise<void> => {
      const { data } = await cancel.mutateAsync(id);
      // 一覧の再描画は after より後になることがあるため、取り消した行を候補から除外する。失敗した場合は押したボタンが先頭に残る
      const removed = "removed" in data ? data.removed : [];
      rows = rows.filter((row) => row !== id && !removed.includes(row));
    };
    flight.run({ task, after: () => { focusAfterCancel({ id, rows }); } });
  };
  const label = removals > 0 ? `まとめて保存する（${String(removals)} 件を削除）` : "まとめて保存する";
  return (
    <>
    {/* 幅 901px 以上は後ろをグレーアウトし、押すと閉じる（押した操作は後ろの部品へ届けない） */}
    <div data-scrim aria-hidden="true" className={classes.box} onClick={onClose} />
    <LeftPanel
      opener="pending"
      id="pending-panel"
      aria-label="保存待ちの編集"
      inert={inert}
      className={classes.leftPanel}
    >
      <div className={classes.box2}>
        <h2 ref={heading} tabIndex={-1} className={classes.title}>保存待ち</h2>
        <span className={classes.label}>{edits.length} 件</span>
        <ActionIcon variant="subtle" aria-label="保存待ちの編集を閉じる" data-tooltip="閉じる（Esc）" aria-keyshortcuts="Escape" className={classes.actionIcon} onClick={onClose}>
          <Icon name="x" />
        </ActionIcon>
      </div>
      <div className={classes.box3}>
        {blockedEdits.length > 0 ? (
          <div ref={alert} role="alert" tabIndex={-1} className={classes.box4}>
            <p className={classes.text}>
              <Icon name="alert" className={classes.icon} />
              {`${String(blockedEdits.length)} 件の編集を書き込めないため、何も保存していません。`}
            </p>
            <ul className={classes.list}>
              {blockedEdits.map((edit) => (
                <li key={edit.id}>
                  <button type="button" className={classes.button} onClick={() => { cancelButton(edit.id)?.focus(); }}>
                    {nameOf(edit)}
                  </button>
                </li>
              ))}
            </ul>
            <p className={classes.text2}>書き込めない編集を取り消してから、もう一度保存してください。</p>
          </div>
        ) : null}
        {failure?.kind === "refused" ? (
          <p role="alert" className={classes.text3}>
            <Icon name="alert" className={classes.icon} />
            {`保存できませんでした。${failure.message}`}
          </p>
        ) : null}
        {failure?.kind === "unreachable" ? (
          <div role="alert" className={classes.box4}>
            <p className={classes.text}>
              <Icon name="offline" className={classes.icon} />
              サーバーにつながらないため、保存できませんでした。
            </p>
            <p className={classes.text2}>保存待ちの編集は残っています。サーバーを再起動してから、もう一度保存してください。</p>
          </div>
        ) : null}
        {edits.length === 0 ? <p className={classes.text4}>保存待ちの編集はありません。</p> : null}
        {groups.map((group) => {
          const who = describeTarget({ target: group.target, edits: group.edits, index, files });
          const heading = (
            <>
              <span className={`${classes.label} ${classes.kind}`}>{who.kind}</span>
              {who.id === null ? null : <span className={classes.label2}>{who.id}</span>}
              <span>
                <RecordText text={who.title} mode="marker" lookup={lookup} descriptionId={`pending-ids-${group.target}`} />
              </span>
            </>
          );
          // 適用されている一覧に無い CLAUDE.md は開けないため、押せない文字にする
          const opens = !isClaudeMdTarget(group.target) || claudeMdFileOf({ files, target: group.target }) !== undefined;
          return (
            <section key={group.target} className={classes.section}>
              <h3 className={classes.text2}>
                {opens ? (
                  <button type="button" aria-label={`${who.id ?? who.kind}「${who.title}」を開く`} aria-describedby={`pending-ids-${group.target}`} className={classes.button2} onClick={() => { onOpen(group.target); }}>
                    {heading}
                  </button>
                ) : <span className={classes.button2}>{heading}</span>}
              </h3>
              <ul className={classes.section}>
                {group.edits.map((edit) => {
                  const text = rowText(edit);
                  const entry = blockedBy.get(edit.id);
                  return (
                    <li key={edit.id} id={`pe-row-${edit.id}`} className={classes.item}>
                      <div className={classes.box5}>
                        <span className={classes.label3}>
                          {edit.op === "item-remove" ? <Icon name="trash" className={classes.icon2} /> : null}
                          {text.what}
                        </span>
                        {text.after === null ? null : (
                          <span className={classes.label4}>
                            {text.before === null ? null : (
                              <>
                                <del>
                                  <VisuallyHidden>前: </VisuallyHidden>
                                  {valueView(text.before)}
                                </del>
                                <span aria-hidden="true">→</span>
                              </>
                            )}
                            <ins>
                              <VisuallyHidden>後: </VisuallyHidden>
                              {valueView(text.after)}
                            </ins>
                          </span>
                        )}
                        {entry === undefined ? null : <BlockedNote blocked={entry} updated={index.byId.get(edit.target)?.item.updated ?? null} onOpen={onOpen} />}
                      </div>
                      <PendingButton variant="subtle" data-cancel-edit={edit.id} aria-label={`${who.id ?? who.kind} の${text.what}の編集を取り消す`} pending={cancel.isPending && cancel.variables === edit.id} disabled={flight.running} onClick={() => { cancelEdit(edit.id); }}>
                        <Icon name="undo" />
                        <span className={classes.label5}>取り消す</span>
                      </PendingButton>
                    </li>
                  );
                })}
              </ul>
            </section>
          );
        })}
      </div>
      <div className={classes.box6}>
        {edits.length === 0 ? null : <p className={classes.text5}>{`${String(edits.length)} 件${removals > 0 ? `（うち削除 ${String(removals)} 件）` : ""}を書き込みます`}</p>}
        <PendingButton
          pending={save.isPending}
          disabled={edits.length === 0 || flight.running}
          onClick={() => {
            setFailure(null);
            setSaved(null);
            // 全て書き込めたらパネルを閉じる（保存した通知は外枠が出す）。書き込めない編集があれば開いたまま通知を出す
            flight.run({ task: () => save.mutateAsync(edits.length, { onSuccess: ({ blocked: refused }) => { if (refused.length === 0) onClose(); }, onError: (error) => { setFailure(error instanceof AppError ? { kind: "refused", message: error.message } : { kind: "unreachable" }); } }) });
          }}
        >
          <Icon name="save" />
          {label}
        </PendingButton>
      </div>
    </LeftPanel>
    </>
  );
};
