// 表示の設定の中身（部品設計『表示の設定.tsx』）。表示する種類とタブの並び順と差分のミニマップと本文の表とセクションの見せ方と「レビューに追加」の後のフォーカスを選び、この端末で変えている項目・既定に戻す・ワークスペースの既定にするを出す
import { Button, Checkbox } from "@mantine/core";
import { useId } from "react";

import { TabOrderList } from "@/features/settings/display-settings/components/tab-order-list";
import { Icon, type IconName } from "@/shared/components/icon";
import { BODY_VIEW_LABELS, FAVORITES_FIRST_LABEL, FAVORITES_ONLY_LABEL, FOCUS_AFTER_ADD_LABEL, MINIMAP_LABEL } from "@/shared/core/display";
import { KIND_KEYS, type Kind } from "@/shared/core/kinds";
import type { BodyView } from "@/shared/core/markdown-decorate";
import { DEFAULT_TAB_ORDER, type MovableTab } from "@/shared/core/tab-order";

import classes from "./settings-panel.module.css";

/** パネルの下端に残す通知（`ok` は既定にした、`info` は既定が変わった） */
type SettingsMessage = { kind: "ok" | "info"; text: string };

/** 「レビューに追加」の後のフォーカスの選び（`auto` は端末の主な入力で決める） */
type FocusAfterAdd = "auto" | "input" | "none";

/** 「レビューに追加」の後のフォーカスの選択肢（値・名前） */
const FOCUS_AFTER_ADD_OPTIONS = [
  { key: "auto", label: "自動" },
  { key: "input", label: "入力欄へ戻す" },
  { key: "none", label: "戻さない" },
] as const satisfies readonly { key: FocusAfterAdd; label: string }[];

type SettingsPanelProps = {
  visibleKinds: readonly Kind[];
  defaultKinds: readonly Kind[];
  counts: Partial<Record<MovableTab, number>>;
  /** 概要を除くタブの並び（表示しない種類を含む） */
  tabOrder?: readonly MovableTab[];
  onTabOrderChange?: (order: MovableTab[]) => void;
  overrides: readonly string[];
  canSave: boolean;
  message: SettingsMessage | null;
  storageAvailable: boolean;
  minimap: boolean;
  bodyView: BodyView;
  onKindsChange: (kinds: Kind[]) => void;
  onReset: () => void;
  onSaveDefault: () => void;
  onClose: () => void;
  onMinimapChange: (shown: boolean) => void;
  onBodyViewChange: (input: { key: keyof BodyView; value: boolean }) => void;
  /** 適用している「レビューに追加」の後のフォーカス（「ワークスペースの既定にする」を出すかの比べには使用しない） */
  focusAfterAdd: FocusAfterAdd;
  /** 端末の主な入力がタッチか（「自動」の下の文を切り替える） */
  pointerCoarse: boolean;
  onFocusAfterAddChange: (value: FocusAfterAdd) => void;
  /** 修飾キーの無い 1 文字のショートカット（一覧の並びの前後の `j`・`k`）を使用するか */
  singleKeyShortcuts?: boolean;
  onSingleKeyShortcutsChange?: (value: boolean) => void;
  /** カードの一覧でお気に入りを先頭に並べるか */
  favoritesFirst?: boolean;
  onFavoritesFirstChange?: (value: boolean) => void;
  /** カード・ボード・表をお気に入りの項目だけに絞るか */
  favoritesOnly?: boolean;
  onFavoritesOnlyChange?: (value: boolean) => void;
  /** 「設定を編集する」を押したとき（引き渡さないと起点を出さない） */
  onWorkspace?: (() => void) | undefined;
};

/** 区画「キーボード」のチェックの文言 */
const SINGLE_KEY_SHORTCUTS_CHECK_LABEL = "1 文字のショートカットを使用する";

const BODY_VIEW_KEYS = ["fold"] as const satisfies readonly (keyof BodyView)[];

/** 2 つの並びが同じ要素を持つか */
const sameKinds = ({ a, b }: { a: readonly Kind[]; b: readonly Kind[] }): boolean => a.length === b.length && a.every((kind) => b.includes(kind));

const AlwaysRow = ({ icon, label }: { icon: IconName; label: string }) => (
  <li data-part="always" className={`${classes.always} ${classes.noHandle}`}>
    <Icon name="check" />
    <Icon name={icon} />
    <span className={classes.label}>{label}</span>
    <span className={classes.label2}>常に表示</span>
  </li>
);

export const SettingsPanel = (props: SettingsPanelProps) => {
  const { visibleKinds, defaultKinds, counts, tabOrder = DEFAULT_TAB_ORDER, onTabOrderChange, overrides, canSave, message, storageAvailable, minimap, bodyView, focusAfterAdd, pointerCoarse, singleKeyShortcuts, onSingleKeyShortcutsChange, favoritesFirst = true, onFavoritesFirstChange, favoritesOnly = false, onFavoritesOnlyChange, onKindsChange, onReset, onSaveDefault, onMinimapChange, onBodyViewChange, onFocusAfterAddChange, onWorkspace } = props;
  const focusHintId = useId();
  const keyHintId = useId();
  const firstHintId = useId();
  const usesSingleKey = singleKeyShortcuts ?? true;
  const shown = KIND_KEYS.filter((kind) => visibleKinds.includes(kind));
  const allShown = shown.length === KIND_KEYS.length;
  const differs = !sameKinds({ a: visibleKinds, b: defaultKinds });
  const toggleKind = (kind: Kind): void => {
    onKindsChange(KIND_KEYS.filter((one) => (one === kind ? !visibleKinds.includes(one) : visibleKinds.includes(one))));
  };
  return (
    <div data-part="wrap" className={classes.wrap}>
      {storageAvailable ? null : (
        <p role="alert" data-part="note" className={classes.note}>
          <Icon name="alert" />
          <span>この端末に保存できません。選んだ表示は、このページを開いている間だけ当たります。</span>
        </p>
      )}
      <fieldset data-part="kinds" className={classes.kinds}>
        <legend className={classes.legend}>表示する種類と並び順</legend>
        <ul className={classes.list}>
          <li data-part="all" className={classes.noHandle}>
            <label className={classes.label3}>
              <Checkbox checked={allShown} indeterminate={shown.length > 0 && !allShown} onChange={() => { onKindsChange(allShown ? [] : [...KIND_KEYS]); }} />
              <span className={classes.label}>すべて</span>
              <span data-part="count" className={classes.count}>{`${String(shown.length)}/${String(KIND_KEYS.length)}`}</span>
            </label>
          </li>
          <AlwaysRow icon="home" label="概要" />
        </ul>
        <TabOrderList order={tabOrder} visibleKinds={visibleKinds} counts={counts} onToggleKind={toggleKind} onOrderChange={(order) => { onTabOrderChange?.(order); }} />
      </fieldset>
      <fieldset className={classes.kinds}>
        <legend className={classes.legend}>詳細に表示するもの</legend>
        <ul className={classes.list}>
          <li>
            <label className={classes.label3}>
              <Checkbox checked={minimap} onChange={() => { onMinimapChange(!minimap); }} />
              <span>{MINIMAP_LABEL}</span>
            </label>
          </li>
          {BODY_VIEW_KEYS.map((key) => (
            <li key={key}>
              <label className={classes.label3}>
                <Checkbox checked={bodyView[key]} onChange={() => { onBodyViewChange({ key, value: !bodyView[key] }); }} />
                <span>{BODY_VIEW_LABELS[key]}</span>
              </label>
            </li>
          ))}
        </ul>
      </fieldset>
      <fieldset className={classes.kinds}>
        <legend className={classes.legend}>お気に入り</legend>
        <ul className={classes.list}>
          <li>
            <label className={classes.label3}>
              <Checkbox checked={favoritesFirst} aria-describedby={firstHintId} onChange={() => onFavoritesFirstChange?.(!favoritesFirst)} />
              <span>{FAVORITES_FIRST_LABEL}</span>
            </label>
          </li>
          <li>
            <label className={classes.label3}>
              <Checkbox checked={favoritesOnly} onChange={() => onFavoritesOnlyChange?.(!favoritesOnly)} />
              <span>{FAVORITES_ONLY_LABEL}</span>
            </label>
          </li>
        </ul>
        <p id={firstHintId} className={classes.text}>一番上に並べるのはカードの一覧だけで、ボードと表の並びは変えません。</p>
      </fieldset>
      <fieldset className={classes.kinds}>
        <legend className={classes.legend}>コメントの入力</legend>
        <fieldset className={classes.kinds} aria-describedby={focusHintId}>
          <legend className={classes.legend2}>{FOCUS_AFTER_ADD_LABEL}</legend>
          <ul className={classes.list}>
            {FOCUS_AFTER_ADD_OPTIONS.map(({ key, label }) => (
              <li key={key}>
                <label className={classes.label3}>
                  <input type="radio" name="focus-after-add" value={key} checked={focusAfterAdd === key} className={classes.input} onChange={() => { onFocusAfterAddChange(key); }} />
                  <span className={classes.label4}>
                    <span>{label}</span>
                    {key === "auto" ? <span className={classes.label5}>{pointerCoarse ? "この端末では戻しません" : "この端末では入力欄へ戻します"}</span> : null}
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <p id={focusHintId} className={classes.text}>自動は、マウスで操作する端末では入力欄へ戻し、タッチで操作する端末では戻しません。</p>
        </fieldset>
      </fieldset>
      <fieldset className={classes.kinds}>
        <legend className={classes.legend}>キーボード</legend>
        <ul className={classes.list}>
          <li>
            <label className={classes.label3}>
              <Checkbox checked={usesSingleKey} aria-describedby={keyHintId} onChange={() => onSingleKeyShortcutsChange?.(!usesSingleKey)} />
              <span>{SINGLE_KEY_SHORTCUTS_CHECK_LABEL}</span>
            </label>
          </li>
        </ul>
        <p id={keyHintId} className={classes.text}>オフにすると、詳細の j・k で一覧の前後の項目へ移る操作を受け付けません。</p>
      </fieldset>
      <div className={classes.box}>
        {overrides.length === 0 ? (
          <p className={classes.text}>ワークスペースの既定のまま表示しています。</p>
        ) : (
          <>
            <p data-part="over" className={classes.over}>
              <span data-part="over-heading" className={classes.overHeading}>この端末で変えている項目</span>
              <span>{overrides.join("・")}</span>
            </p>
            <Button variant="default" className={classes.button} onClick={onReset}>
              <Icon name="undo" />
              既定に戻す
            </Button>
          </>
        )}
      </div>
      {canSave ? (
        <div data-part="save" className={classes.save}>
          {differs ? (
            <Button variant="default" className={classes.button} aria-haspopup="dialog" onClick={onSaveDefault}>
              <Icon name="save" />
              ワークスペースの既定にする
            </Button>
          ) : (
            <p tabIndex={-1} className={classes.text}>表示する種類は、ワークスペースの既定と同じです。</p>
          )}
        </div>
      ) : null}
      <p role="status" data-part="message" data-kind={message?.kind} className={classes.note}>
        {message === null ? null : (
          <>
            <Icon name={message.kind === "ok" ? "check" : "sliders"} />
            <span>{message.text}</span>
          </>
        )}
      </p>
      {onWorkspace === undefined ? null : (
        <div className={classes.box2}>
          <h3 className={classes.heading}>ワークスペースの設定</h3>
          <p className={classes.text}>題名・フェーズ・ゴール・対象・カテゴリー</p>
          <Button variant="default" className={classes.button} onClick={onWorkspace}>
            <Icon name="edit" />
            設定を編集する
          </Button>
        </div>
      )}
    </div>
  );
};
