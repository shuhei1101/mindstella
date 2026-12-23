// レビュー中の書き込み（画面設計『レビュー中の書き込み.tsx』）。新規スレッドの最初の書き込みとスレッドへの返信を溜めた順に並べ、チェックしたものだけをまとめて送信する
import { ActionIcon, Button, Checkbox } from "@mantine/core";
import { useState } from "react";
import { flushSync } from "react-dom";

import { ReviewEditForm } from "@/features/comments/shared/review-edit-form";
import { ThreadState } from "@/features/comments/shared/thread-state";
import type { CommentData } from "@/features/comments/shared/use-comment-data";
import { Icon } from "@/shared/components/icon";
import { OutlineBadge } from "@/shared/components/outline-badge";
import { ReviewBodyFold } from "@/shared/components/review-body-fold";
import { AppError } from "@/shared/core/app-error";
import { commentNumber, isBlockedReply, isChoice, reviewLabel, threadTitle, type ReviewItem } from "@/shared/core/comments";
import { LOCAL_RULE_TARGET, targetLabel } from "@/shared/core/edits";
import { formatJst } from "@/shared/core/format";
import { locationLabel } from "@/shared/core/records";
import { useAddComment, useRemoveComment, useSendComments, useUpdateComment } from "@/shared/hooks/use-comments";
import { useRecords } from "@/shared/hooks/use-records";
import { useVoiceInput } from "@/shared/hooks/use-voice-input";
import { showLocation } from "@/shared/stores/location-highlight-store";
import { voiceEditingOf } from "@/shared/stores/voice-store";
import { useSingleFlight } from "@/shared/hooks/use-single-flight";
import { PendingButton } from "@/shared/components/pending-button";

import classes from "./review-view.module.css";

type ReviewViewProps = {
  data: CommentData;
  /** 開く前に表示していたスレッド（その書き込みの行を示す） */
  highlight: string | null;
  onBack: () => void;
  onOpenThread: (id: string) => void;
  onOpenItem: (id: string) => void;
  onOpenChangeSet: (id: string) => void;
};

/** まとめて送信した結果 */
type SendOutcome = { kind: "none" } | { kind: "sending" } | { kind: "sent"; count: number; at: string; entered: boolean } | { kind: "stale"; count: number } | { kind: "failed"; detail: string | null };

const OutcomeText = ({ outcome }: { outcome: SendOutcome }) => {
  if (outcome.kind === "none") {
    return (
      <>
        <Icon name="alert" className={classes.icon} />
        <span>送信する書き込みにチェックを付けてください。</span>
      </>
    );
  }
  if (outcome.kind === "sending") {
    return (
      <>
        <Icon name="spin" className={classes.icon2} />
        <span>送信しています</span>
      </>
    );
  }
  if (outcome.kind === "sent") {
    const time = formatJst(outcome.at).slice(-5);
    return outcome.entered ? (
      <>
        <Icon name="check" />
        <span>{`${String(outcome.count)} 件を送信し、Claude Code に入力しました（${time}）。`}</span>
      </>
    ) : (
      <>
        <Icon name="alert" />
        <span>{`${String(outcome.count)} 件を送信しましたが、Claude Code には入力できませんでした（${time}）。送信した内容は取り込み待ちとして残り、準備ができたら入力します。`}</span>
      </>
    );
  }
  if (outcome.kind === "stale") {
    return (
      <>
        <Icon name="alert" />
        <span>{`送信できませんでした。送信できない書き込みが ${String(outcome.count)} 件あります。`}</span>
      </>
    );
  }
  return (
    <>
      <Icon name="alert" />
      <span>{outcome.detail === null ? "送信できませんでした。サーバーが止まっています。再起動してから送信してください。" : `送信できませんでした。${outcome.detail}`}</span>
    </>
  );
};

export const ReviewView = ({ data, highlight, onBack, onOpenThread, onOpenItem, onOpenChangeSet }: ReviewViewProps) => {
  const { items, threads, titles, changeSets } = data;
  const { index } = useRecords();
  /** 案の選択の行に出す、選んだ案の中身（記録に案が無ければ null） */
  const optionContent = (item: ReviewItem): string | null => {
    const target = item.target === null ? undefined : index?.byId.get(item.target)?.item;
    return target?.options?.find((option) => option.key === item.choice?.key)?.content ?? null;
  };
  const sorted = [...items].sort((a, b) => commentNumber(a.id) - commentNumber(b.id));
  const sendable = sorted.filter((item) => !isBlockedReply({ item, threads }));
  // チェックを解除した書き込み（開いたときと新規に溜めた書き込みはチェックした状態で入る）
  const [unchecked, setUnchecked] = useState<ReadonlySet<string>>(new Set());
  const [removed, setRemoved] = useState<ReviewItem[]>([]);
  const [stale, setStale] = useState<Record<string, string>>({});
  const [outcome, setOutcome] = useState<SendOutcome | null>(null);
  // 書き換えている行。録音中か結果待ちの修正の入力があれば、その行を書き換えている状態で開く
  const [editing, setEditing] = useState<{ id: string; body: string; error: string | null } | null>(() => {
    const voiced = voiceEditingOf("review");
    const item = voiced === null ? undefined : items.find((one) => one.id === voiced);
    return item === undefined ? null : { id: item.id, body: item.body ?? "", error: null };
  });
  const editingItem = editing === null ? null : (items.find((one) => one.id === editing.id) ?? null);
  // 修正の入力を閉じ、描き終えてからその行の「修正」のボタンへフォーカスを移す（詳細パネルと同じ行き先）
  const closeEditing = (target: string): void => {
    flushSync(() => {
      setEditing(null);
    });
    document.querySelector<HTMLElement>(`[data-focus="edit:${CSS.escape(target)}"]`)?.focus();
  };
  // 修正の入力の音声入力（押した終え方で書き込みを修正するか、挿入だけ）
  const editVoice = useVoiceInput({
    key: `review:${editing?.id ?? ""}`,
    destination: { review: editing?.id ?? "", thread: editingItem?.thread ?? null, target: editingItem?.target ?? null },
    view: "review",
    label: editingItem === null ? "" : `${reviewLabel(editingItem)}の修正`,
    body: editing?.body ?? "",
    onBodyChange: (next) => {
      setEditing((current) => (current === null ? current : { ...current, body: next }));
    },
    getSelection: () => {
      const field = document.querySelector<HTMLTextAreaElement>(`[data-comment="${CSS.escape(editing?.id ?? "")}"] form[data-part="edit"] textarea`);
      const length = editing?.body.length ?? 0;
      return { start: field?.selectionStart ?? length, end: field?.selectionEnd ?? length };
    },
    onEdited: () => {
      if (editing !== null) closeEditing(editing.id);
    },
  });
  const [opened, setOpened] = useState<Record<string, boolean>>({});
  const send = useSendComments();
  const update = useUpdateComment();
  const remove = useRemoveComment();
  const add = useAddComment();
  const flight = useSingleFlight();
  const checked = sendable.filter((item) => !unchecked.has(item.id));
  const allChecked = checked.length === sendable.length && sendable.length > 0;
  const toggle = (id: string): void => {
    setUnchecked((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };
  const sendChecked = (): void => {
    const ids = checked.map((item) => item.id);
    if (send.isPending) return;
    // チェックが 0 件: 送信せずにチェックを付けるよう出す
    if (ids.length === 0) {
      setOutcome({ kind: "none" });
      return;
    }
    setOutcome({ kind: "sending" });
    flight.run(() => send.mutateAsync(ids, {
      onSuccess: (reply) => {
        setStale({});
        setOutcome({ kind: "sent", count: ids.length, at: reply.sent, entered: reply.entered });
      },
      onError: (error) => {
        if (error instanceof AppError && error.statusCode === 409) {
          const list = (error.body as { stale?: { id: string; reason: string }[] } | null)?.stale ?? [];
          setStale(Object.fromEntries(list.map((entry) => [entry.id, entry.reason])));
          setOutcome({ kind: "stale", count: list.length });
          return;
        }
        setOutcome({ kind: "failed", detail: error instanceof AppError ? error.message : null });
      },
    }));
  };
  const rows: (ReviewItem & { gone?: boolean })[] = [...sorted, ...removed.map((item) => ({ ...item, gone: true }))].sort((a, b) => commentNumber(a.id) - commentNumber(b.id));
  return (
    <div className={classes.box}>
      <div className={classes.box2}>
        <Button variant="subtle" onClick={onBack}>
          <Icon name="back" />
          戻る
        </Button>
        <h2 className={classes.title}>{`レビュー中の書き込み（${String(items.length)}）`}</h2>
      </div>
      {items.length === 0 && removed.length === 0 ? (
        <>
          {/* まとめて送信した直後は、送信した結果を残す */}
          {outcome === null ? null : (
            <p role="status" className={classes.text}>
              <OutcomeText outcome={outcome} />
            </p>
          )}
          <p className={classes.text2}>
            <Icon name="comment" />
            レビュー中の書き込みはありません。
          </p>
        </>
      ) : (
        <>
          <div className={classes.box2}>
            <Checkbox
              aria-label="すべて選ぶ"
              title="すべて選ぶ"
              checked={allChecked}
              indeterminate={checked.length > 0 && !allChecked}
              onChange={() => {
                setUnchecked(allChecked ? new Set(sendable.map((item) => item.id)) : new Set());
              }}
            />
            <span className={classes.label}>{`${String(checked.length)} / ${String(sendable.length)} 件`}</span>
            <PendingButton pending={send.isPending} disabled={flight.running} onClick={sendChecked}>
              <Icon name="comment" />
              {`まとめて送信（${String(checked.length)} 件）`}
            </PendingButton>
          </div>
          {outcome === null ? null : (
            <p role="status" className={classes.text}>
              <OutcomeText outcome={outcome} />
            </p>
          )}
          <ul className={classes.list}>
            {/* eslint-disable-next-line sonarjs/cognitive-complexity -- 分岐を 1 か所で読み込めるように保つ */}
            {rows.map((item) => {
              const label = reviewLabel(item);
              const choice = isChoice(item);
              if (item.gone === true) {
                return (
                  <li key={item.id} className={classes.item}>
                    <span role="status" className={classes.label2}>
                      コメントを削除しました。
                    </span>
                    <PendingButton
                      variant="subtle"
                      pending={add.isPending && add.variables.id === item.id}
                      disabled={flight.running}
                      onClick={() => {
                        flight.run(() => add.mutateAsync({ id: item.id, created: item.created, target: item.target, loc: item.loc, thread: item.thread, body: item.body, ...(item.choice === undefined || item.choice === null ? {} : { choice: item.choice }) }, { onSuccess: () => { setRemoved((current) => current.filter((one) => one.id !== item.id)); } }));
                      }}
                    >
                      <Icon name="undo" />
                      元に戻す
                    </PendingButton>
                  </li>
                );
              }
              const blocked = isBlockedReply({ item, threads });
              const staleReason = stale[item.id];
              const replyTo = item.thread === null ? null : (threads.find((one) => one.id === item.thread) ?? null);
              return (
                <li key={item.id} data-comment={item.id} data-highlight={highlight !== null && (item.thread === highlight || item.id === highlight) ? "" : undefined} data-stale={staleReason !== undefined || undefined} className={classes.entry}>
                  <div className={classes.box3}>
                    <Checkbox aria-label={choice ? `${label}を送信する` : item.thread === null ? `${item.target === null ? "項目を指さない" : targetLabel(item.target)}${item.target === null ? "コメントを送信する" : " へのコメントを送信する"}` : `${item.thread} への返信を送信する`} checked={!blocked && !unchecked.has(item.id)} disabled={blocked} onChange={() => { toggle(item.id); }} />
                    <OutlineBadge label={choice ? "案の選択" : item.thread === null ? "新規スレッド" : "返信"} size="md" className={classes.kind} dataAttributes={{ "data-part": "kind" }} />
                    {replyTo === null ? null : (
                      <button type="button" className={classes.button} onClick={() => { onOpenThread(replyTo.id); }}>
                        <ThreadState status={replyTo.status} />
                        <span title={threadTitle(replyTo)} className={classes.label3}>{threadTitle(replyTo)}</span>
                      </button>
                    )}
                    {item.thread === null && item.target !== null ? (
                      <button type="button" className={classes.button} disabled={titles(item.target) === null && item.target !== LOCAL_RULE_TARGET} onClick={() => { showLocation({ target: item.target ?? "", loc: item.loc }); onOpenItem(item.target ?? ""); }}>
                        <span className={classes.label4}>{targetLabel(item.target)}</span>
                        <span title={titles(item.target) ?? ""} className={classes.label3}>{titles(item.target) ?? ""}</span>
                      </button>
                    ) : null}
                    <span className={classes.label2} />
                    {editing?.id === item.id ? null : (
                      <>
                        {choice ? null : (
                          // 案の選択は本文を持たないため、修正のボタンを出さない
                          <ActionIcon variant="subtle" aria-label={`${label}を修正`} data-tooltip="修正" data-focus={`edit:${item.id}`} onClick={() => { setEditing({ id: item.id, body: item.body ?? "", error: null }); }}>
                            <Icon name="edit" />
                          </ActionIcon>
                        )}
                        <PendingButton
                          variant="subtle"
                          className={classes.iconButton}
                          aria-label={`${label}を削除`}
                          data-tooltip="削除"
                          pending={remove.isPending && remove.variables === item.id}
                          disabled={flight.running}
                          onClick={() => {
                            flight.run(() => remove.mutateAsync(item.id, { onSuccess: (content) => { setRemoved((current) => [...current, { id: content.id, target: content.target ?? null, loc: content.loc ?? null, thread: content.thread ?? null, body: content.body ?? null, choice: content.choice ?? null, created: content.created }]); } }));
                          }}
                        >
                          <Icon name="trash" />
                        </PendingButton>
                      </>
                    )}
                  </div>
                  {choice ? (
                    <p data-part="choice" className={classes.choice}>
                      <span className={classes.label5}>{`案 ${item.choice?.key ?? ""}`}</span>
                      {optionContent(item) === null ? null : <span className={classes.label6}>{optionContent(item)}</span>}
                    </p>
                  ) : null}
                  {item.loc === null ? null : (
                    <div data-part="loc" className={classes.loc}>
                      <span className={classes.label5}>{locationLabel(item.loc)}</span>
                      <blockquote className={classes.blockquote}>{item.loc.quote}</blockquote>
                    </div>
                  )}
                  {editing?.id === item.id ? (
                    <ReviewEditForm
                      id={item.id}
                      label={label}
                      body={editing.body}
                      error={editing.error}
                      saving={update.isPending}
                      voice={editVoice.voice}
                      voiceReason={editVoice.voiceReason}
                      elapsed={editVoice.elapsed}
                      levels={editVoice.levels}
                      finishing={editVoice.finishing}
                      voiceStatus={editVoice.status}
                      voiceDetail={editVoice.detail}
                      onBodyChange={(body) => {
                        editVoice.clearResult();
                        setEditing((current) => (current === null ? current : { ...current, body }));
                      }}
                      onVoiceStart={() => void editVoice.onVoiceStart()}
                      onVoiceCancel={editVoice.onVoiceCancel}
                      onVoicePause={editVoice.onVoicePause}
                      onVoiceResume={editVoice.onVoiceResume}
                      onVoiceDone={(finish) => void editVoice.onVoiceDone(finish)}
                      onVoiceBlocked={editVoice.onVoiceBlocked}
                      onCancel={() => { setEditing(null); }}
                      onSubmit={(target, body) => {
                        flight.run(() => update.mutateAsync({ id: target, body }, { onSuccess: () => { closeEditing(target); }, onError: (error) => { setEditing({ id: target, body, error: error instanceof AppError ? error.message : "サーバーが止まっています。再起動してから修正してください。" }); } }));
                      }}
                    />
                  ) : choice ? null : (
                    <ReviewBodyFold id={item.id} label={label} body={item.body ?? ""} changeSets={changeSets} open={opened[item.id] ?? false} onToggle={(id, open) => { setOpened((current) => ({ ...current, [id]: open })); }} onOpenItem={onOpenItem} onOpenChangeSet={onOpenChangeSet}>
                      {(content, toggleButton) => (
                        <>
                          {content}
                          <div className={classes.box4}>
                            {toggleButton}
                            {item.thread === null && !choice ? (
                              <Button variant="subtle" className={classes.button2} onClick={() => { onOpenThread(item.id); }}>
                                スレッドを開く
                              </Button>
                            ) : null}
                          </div>
                        </>
                      )}
                    </ReviewBodyFold>
                  )}
                  {blocked ? (
                    <p className={classes.text3}>
                      <Icon name="alert" />
                      <span>クローズのスレッドへの返信は送信できません。オープンに戻すと送信できます。</span>
                      <Button variant="subtle" onClick={() => { onOpenThread(item.thread ?? ""); }}>
                        スレッドを開く
                      </Button>
                    </p>
                  ) : null}
                  {staleReason === undefined ? null : (
                    <div className={classes.box5}>
                      <p role="alert" className={classes.text4}>
                        <Icon name="alert" />
                        <span>{staleReason}</span>
                      </p>
                      <PendingButton
                        variant="default"
                        className={classes.pendingButton}
                        pending={update.isPending && update.variables.id === item.id}
                        disabled={flight.running}
                        onClick={() => {
                          flight.run(() => update.mutateAsync({ id: item.id, loc: null }, { onSuccess: () => { setStale((current) => Object.fromEntries(Object.entries(current).filter(([key]) => key !== item.id))); } }));
                        }}
                      >
                        箇所を解除
                      </PendingButton>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      )}
    </div>
  );
};
