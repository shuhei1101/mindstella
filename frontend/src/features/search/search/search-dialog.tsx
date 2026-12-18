// 全体の検索（画面設計『全体の検索.tsx』）。ID・タイトル・本文で、全種類の項目を探すモーダル
import { RecordText } from "@/shared/components/record-text";
import type { LookupRecordId } from "@/shared/core/record-ids";
import { Modal, rem, TextInput } from "@mantine/core";
import { useEffect, useState, type KeyboardEvent } from "react";

import { Icon, StatusMark } from "@/shared/components/icon";
import { KIND_SPECS } from "@/shared/core/kinds";
import { searchItems, type Item, type RecordIndex, type SearchHit, type SearchTier } from "@/shared/core/records";

import classes from "./search-dialog.module.css";

/** 段階ごとの見出し */
const TIER_LABEL: Record<SearchTier, string> = { 1: "完全に一致", 2: "タイトルに一致", 3: "ほかの所に一致" };

/** 結果 1 件に添える、項目の要約 */
const summaryOf = (item: Item | undefined): string => item?.answer ?? item?.conclusion ?? item?.meaning ?? item?.content ?? item?.lead ?? "";

/** 開いている画面の絞り込みの条件の値 1 つ。検索の文字で始まる値を、結果の先頭に絞り込みの候補として出す */
export type FilterCandidate = { key: string; label: string; value: string; count: number };

/** 検索の文字と値の名前を、NFKC と大文字小文字をそろえて比べる文字列にする */
const normalize = (text: string): string => text.normalize("NFKC").toLowerCase().trim();

/** 値の名前が検索の文字で始まる候補だけを残す */
export const matchFilterCandidates = ({ query, candidates }: { query: string; candidates: readonly FilterCandidate[] }): FilterCandidate[] => {
  const word = normalize(query);
  if (word === "") return [];
  return candidates.filter((candidate) => normalize(candidate.value).startsWith(word));
};

type SearchDialogProps = {
  index: RecordIndex;
  /** 結果のタイトルの中の ID から記録の項目・スレッドを検索する */
  lookup: LookupRecordId;
  query: string;
  onQueryChange: (query: string) => void;
  onOpen: (id: string) => void;
  onClose: () => void;
  /** 開いている画面の絞り込みの条件の値。絞り込みのドロワーを持たない画面では指定しない */
  filterCandidates?: readonly FilterCandidate[];
  /** 絞り込みの候補を押したときに、その条件の値をオンにする */
  onApplyFilter?: (key: string, value: string) => void;
};

export const SearchDialog = ({ index, lookup, query, onQueryChange, onOpen, onClose, filterCandidates = [], onApplyFilter }: SearchDialogProps) => {
  const [active, setActive] = useState(0);
  // 入力欄の文字（変換中の文字を含む）。変換中でないときに query が変わったら入れ直す
  const [draft, setDraft] = useState(query);
  const [composing, setComposing] = useState(false);
  const [seenQuery, setSeenQuery] = useState(query);
  if (query !== seenQuery && !composing) {
    setSeenQuery(query);
    setDraft(query);
  }
  /** 確定した検索の言葉を通知する */
  const changeQuery = (value: string): void => {
    setActive(0);
    onQueryChange(value);
  };
  // 開く前にフォーカスがあった要素を覚え、閉じたら戻す。背面の inert は閉じた後の DOM の変化で除外されるので、除外された後に戻す
  const [returnTo] = useState(() => document.activeElement);
  useEffect(
    () => () => {
      window.setTimeout(() => {
        if (returnTo instanceof HTMLElement && returnTo.isConnected) returnTo.focus();
      });
    },
    [returnTo],
  );
  // 検索の言葉は、ポータルの中に付いた時点でフォーカスを配置する（画面設計の autofocus）
  const attachInput = (node: HTMLInputElement | null): void => {
    node?.focus();
  };
  const hits = searchItems({ query, index });
  const filters = onApplyFilter === undefined ? [] : matchFilterCandidates({ query, candidates: filterCandidates });
  const total = filters.length + hits.length;
  const position = Math.min(active, total - 1);
  const selectedFilter = position < filters.length ? filters[position] : undefined;
  const selected = position >= filters.length ? hits[position - filters.length] : undefined;
  const optionId = (hit: SearchHit): string => `search-hit-${hit.id}`;
  const filterOptionId = (candidate: FilterCandidate): string => `search-filter-${candidate.key}-${candidate.value}`;
  const applyFilter = (candidate: FilterCandidate): void => {
    onApplyFilter?.(candidate.key, candidate.value);
    onClose();
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>): void => {
    // 変換を確定するキーでは、移動・開く操作をしない
    if (event.nativeEvent.isComposing) return;
    // 開いている間の Ctrl+K（macOS は Cmd+K）は、言葉を選び直す
    if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === "k") {
      event.preventDefault();
      event.currentTarget.select();
      return;
    }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setActive((current) => Math.max(0, Math.min(total - 1, current + (event.key === "ArrowDown" ? 1 : -1))));
    } else if (event.key === "Enter" && selectedFilter !== undefined) {
      event.preventDefault();
      applyFilter(selectedFilter);
    } else if (event.key === "Enter" && selected !== undefined) {
      event.preventDefault();
      onOpen(selected.id);
    }
  };
  const tiers = ([1, 2, 3] as const).map((tier) => ({ tier, hits: hits.filter((hit) => hit.tier === tier) })).filter((group) => group.hits.length > 0);
  return (
    // 窓の上から 64px の位置に出す
    <Modal.Root opened centered={false} yOffset={rem(64)} returnFocus={false} onClose={onClose}>
      <Modal.Overlay />
      <Modal.Content classNames={{ content: classes.content }}>
        <Modal.Title className={classes.srOnly}>すべての項目を検索</Modal.Title>
        <div className={classes.searchRow}>
          <Icon name="search" className={classes.searchIcon} />
          <TextInput
            ref={attachInput}
            data-autofocus
            type="text"
            aria-label="検索キーワード"
            placeholder="ID・タイトル・本文で検索"
            autoComplete="off"
            aria-controls={total === 0 ? undefined : "search-results"}
            aria-activedescendant={selectedFilter !== undefined ? filterOptionId(selectedFilter) : selected === undefined ? undefined : optionId(selected)}
            className={classes.field}
            value={draft}
            onCompositionStart={() => {
              setComposing(true);
            }}
            onCompositionEnd={(event) => {
              setComposing(false);
              changeQuery(event.currentTarget.value);
            }}
            onChange={(event) => {
              setDraft(event.target.value);
              // 変換中: 確定するまで通知しない
              if (composing || (event.nativeEvent as InputEvent).isComposing) return;
              changeQuery(event.target.value);
            }}
            onKeyDown={onKeyDown}
          />
          <button type="button" aria-label="検索を閉じる" className={classes.close} onClick={onClose}>
            <Icon name="x" />
          </button>
        </div>
        {/* 結果の案内は開いている間ずっと配置し、文だけを入れ替えて読み上げさせる（一覧を描く間は空） */}
        <p role="status" aria-live="polite" className={classes.status}>
          {query.trim() === "" ? "ID・タイトル・本文で、すべての項目を検索します。" : total === 0 ? "該当する項目はありません。別の条件を試してください。" : ""}
        </p>
        {total === 0 ? null : (
          <div id="search-results" role="listbox" aria-label="検索の結果" className={classes.results}>
            {filters.length === 0 ? null : (
              <div role="group" aria-label="絞り込みをオンにする">
                <div role="presentation" aria-hidden="true" className={classes.groupLabel}>
                  絞り込みをオンにする
                </div>
                {filters.map((candidate) => (
                  <div
                    key={`${candidate.key}:${candidate.value}`}
                    id={filterOptionId(candidate)}
                    role="option"
                    tabIndex={-1}
                    aria-selected={candidate === selectedFilter}
                    data-selected={candidate === selectedFilter || undefined} className={classes.filterOption}
                    onClick={() => {
                      applyFilter(candidate);
                    }}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") applyFilter(candidate);
                    }}
                  >
                    <Icon name="filter" className={classes.filterIcon} />
                    <span className={classes.filterText}>
                      {candidate.label} = <span className={classes.filterValue}>{candidate.value}</span>
                    </span>
                    <span className={classes.filterCount}>
                      <span className={classes.count}>{candidate.count}</span> 件
                    </span>
                  </div>
                ))}
              </div>
            )}
            {tiers.map((group) => (
              <div key={group.tier} role="group" aria-label={TIER_LABEL[group.tier]}>
                <div role="presentation" aria-hidden="true" className={classes.groupLabel}>
                  {TIER_LABEL[group.tier]}
                </div>
                {group.hits.map((hit) => {
                  const item = index.byId.get(hit.id)?.item;
                  return (
                    <div
                      key={hit.id}
                      id={optionId(hit)}
                      role="option"
                      tabIndex={-1}
                      aria-selected={hit === selected}
                      aria-describedby={`${optionId(hit)}-ids`}
                      data-selected={hit === selected || undefined} className={classes.hit}
                      onClick={() => {
                        onOpen(hit.id);
                      }}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") onOpen(hit.id);
                      }}
                    >
                      <span className={classes.hitId}>{hit.id}</span>
                      <span className={classes.hitBody}>
                        <span className={classes.hitHead}>
                          <StatusMark status={item?.status} />
                          <RecordText text={hit.title} mode="marker" lookup={lookup} descriptionId={`${optionId(hit)}-ids`} />
                          <span className={classes.kind}>{KIND_SPECS[hit.kind].label}</span>
                        </span>
                        <br />
                        <span className={classes.summary}>{summaryOf(item)}</span>
                      </span>
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
        )}
      </Modal.Content>
    </Modal.Root>
  );
};
