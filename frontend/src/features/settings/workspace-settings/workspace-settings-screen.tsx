// 設定の画面（画面設計『設定の画面.tsx』）。ワークスペースの設定をキーごとの入力で書き換え、保存待ちに溜める
import { ActionIcon, Button, rem, Textarea, TextInput } from "@mantine/core";
import { useRouter } from "@tanstack/react-router";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { SessionAccountField } from "@/features/settings/workspace-settings/components/session-account-field";
import { HistoryLimitSchema } from "@/features/settings/workspace-settings/form";
import { useSessionAccount } from "@/features/settings/workspace-settings/use-session-account";
import { useLibrary, useLibraryWait } from "@/shared/adapters/libraries";
import { cellRenderer, type MdmarkTableColumn, type MdmarkTableRow } from "@/shared/adapters/mdmark-elements";
import { LibraryLoading } from "@/shared/components/library-loading";
import { Icon } from "@/shared/components/icon";
import { PendingMark } from "@/shared/components/pending-mark";
import { pendingMarkOf, SETTINGS_TARGET } from "@/shared/core/edits";
import { useAddEdit } from "@/shared/hooks/use-edits";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { useRecords } from "@/shared/hooks/use-records";
import { useTranscriptionStatus } from "@/shared/hooks/use-voice-input";
import fieldStyles from "@/shared/styles/field.module.css";

import classes from "./workspace-settings-screen.module.css";

const NO_BLOCKED: ReadonlySet<string> = new Set();

/** 文字起こし後の挙動の選択肢 */
const TRANSCRIPTION_ACTIONS = [
  { value: "review", label: "レビュー中に追加する" },
  { value: "insert", label: "入力欄へ挿入する" },
  { value: "send", label: "送信" },
] as const;

/** 用語集のプリセットの「サービスの既定」（プリセットを指定しない） */
const SERVICE_DEFAULT_PRESET = "サービスの既定";

/** 用語集のプリセットの候補を読み込めないときの、理由ごとの文 */
const PRESET_UNAVAILABLE_TEXT = {
  stopped: "文字起こしのサービスが起動していないため、候補を取得できません。サービスを起動してから設定の画面を再度開いてください。",
  unsupported: "文字起こしのサービスが音声の受け付けに対応していないため、候補を取得できません。",
} as const;

/** 文字起こし後の挙動の値 */
type TranscriptionAction = (typeof TRANSCRIPTION_ACTIONS)[number]["value"];

/** 保存待ちの編集を再取得する前に続けて選んだ文字起こしの設定と、選んだときの記録の `settings.transcription`（JSON の文字列） */
type TranscriptionChoice = { base: string; action?: TranscriptionAction; preset?: string | null };

type ColumnDef = { key: string; title: string; type: "text" | "url" };

const TABLES: Record<"links", { label: string; columns: ColumnDef[] }> = {
  links: { label: "関連する場所", columns: [{ key: "title", title: "表示名", type: "text" }, { key: "url", title: "URL", type: "url" }] },
};

type Commit = (key: string, value: unknown) => void;

/** 削除のボタンの列のキー */
const REMOVE_COLUMN = "remove";

/** 関連する場所の表の、表示名・URL の列の最小の幅（em）。狭い幅で 2 つの入力欄と操作の列が並んで収まる幅 */
const LINK_COLUMN_MIN_WIDTH = 7;

/** 関連する場所の表の、操作の列の最小の幅（em）。削除のボタンが収まる幅 */
const LINK_ACTIONS_MIN_WIDTH = 4.5;

/** 圧縮の後に注入する文書の表の、パスの列の最小の幅（em）。`docs/` から始まる 1 段のパスの入力欄が収まる幅 */
const PATH_COLUMN_MIN_WIDTH = 16;

/** 圧縮の後に注入する文書の表の、操作の列の最小の幅（em）。上へ移動・下へ移動・削除の 3 つのボタンが 1 行に収まる幅 */
const PATH_ACTIONS_MIN_WIDTH = 9.5;

/** mdmark の表で、並べ替えのほかに除外する機能（`<mdmark-table>` が受け付ける機能の名前だけを指定する） */
const TABLE_FEATURES_OFF = ["pin", "filter", "resize", "count", "columns", "reorder"] as const;

/** 表の見出しと追加のボタンの高さと、表の 1 行の高さ */
const TABLE_FRAME_HEIGHT = 75;
const TABLE_ROW_HEIGHT = 46;

type TableLoadingProps = { startedAt: number; target: string; rows: number };

/** 表の位置に出す読み込み中の表示。描いた後に下の設定が動かないよう、表の行数の分の高さを確保する */
const TableLoading = ({ startedAt, target, rows }: TableLoadingProps) => (
  <div style={{ minHeight: rem(TABLE_FRAME_HEIGHT + rows * TABLE_ROW_HEIGHT) }}>
    <LibraryLoading startedAt={startedAt} target={target} />
  </div>
);

/** 関連する場所（1 行ずつの表）。mdmark の `<mdmark-table>` で描き、セルの入力欄と削除のボタンを各セルの要素へ描く */
const TableField = ({ settingKey, rows, commit }: { settingKey: keyof typeof TABLES; rows: Record<string, string>[]; commit: Commit }) => {
  const { label, columns } = TABLES[settingKey];
  const { status } = useLibrary("mdmark");
  const waitingSince = useLibraryWait(["mdmark"]);
  // セルごとに描く先の要素（行の位置と列のキーで作り、描き直しても同じ要素を使う）
  const [hosts] = useState(() => new Map<string, HTMLElement>());
  const hostOf = (key: string): HTMLElement => {
    let host = hosts.get(key);
    if (host === undefined) {
      host = document.createElement("div");
      hosts.set(key, host);
    }
    return host;
  };
  const tableColumns: MdmarkTableColumn[] = [
    ...columns.map((column) => ({ key: column.key, title: column.title, width: { min: LINK_COLUMN_MIN_WIDTH }, render: cellRenderer((row) => hostOf(`${row.key}:${column.key}`)) })),
    { key: REMOVE_COLUMN, title: "操作", sortable: false, width: { mode: "nowrap", min: LINK_ACTIONS_MIN_WIDTH }, render: cellRenderer((row) => hostOf(`${row.key}:${REMOVE_COLUMN}`)) },
  ];
  const tableRows: MdmarkTableRow[] = rows.map((row, at) => ({ key: String(at), values: Object.fromEntries(columns.map((column) => [column.key, row[column.key] ?? ""])) }));
  if (status === "failed") return <p className={classes.text}>mdmark を読み込めないため、関連する場所を表示できません。ネットワークにつながっているか確認して、再読み込みしてください。</p>;
  if (waitingSince !== null) return <TableLoading startedAt={waitingSince} target={label} rows={rows.length} />;
  return (
    <div className={classes.box}>
      <mdmark-table role="group" aria-label={label} className={classes.mdmark} columns={tableColumns} rows={tableRows} features={Object.fromEntries(TABLE_FEATURES_OFF.map((name) => [name, { enabled: false as const }]))} />
      {rows.flatMap((row, at) => [
        ...columns.map((column) =>
          createPortal(
            <TextInput
              key={row[column.key]}
              type={column.type}
              defaultValue={row[column.key] ?? ""}
              aria-label={`${String(at + 1)} 行目の${column.title}`}
              onBlur={(event) => {
                const { value } = event.target;
                if (value === (row[column.key] ?? "")) return;
                commit(settingKey, rows.map((entry, position) => (position === at ? { ...entry, [column.key]: value } : entry)));
              }}
            />,
            hostOf(`${String(at)}:${column.key}`),
            `${String(at)}:${column.key}`,
          ),
        ),
        createPortal(
          <ActionIcon
            variant="subtle"
            aria-label={`${String(at + 1)} 行目を削除`}
            data-tooltip={`${String(at + 1)} 行目を削除`}
            onClick={() => { commit(settingKey, rows.filter((_, position) => position !== at)); }}
          >
            <Icon name="trash" />
          </ActionIcon>,
          hostOf(`${String(at)}:${REMOVE_COLUMN}`),
          `${String(at)}:${REMOVE_COLUMN}`,
        ),
      ])}
      <Button variant="default" className={classes.button} onClick={() => { commit(settingKey, [...rows, Object.fromEntries(columns.map((column) => [column.key, ""]))]); }}>
        <Icon name="plus" />
        {`${label}を追加`}
      </Button>
    </div>
  );
};

/** 圧縮の後に注入する文書（パスの並び）。関連する場所と同じ `<mdmark-table>` の表で、行ごとにパスの入力欄・上へ移動・下へ移動・削除のボタンを描く */
const PathListField = ({ settingKey, label, paths, commit }: { settingKey: string; label: string; paths: string[]; commit: Commit }) => {
  const { status } = useLibrary("mdmark");
  const waitingSince = useLibraryWait(["mdmark"]);
  const [hosts] = useState(() => new Map<string, HTMLElement>());
  // 追加して、まだパスを入れていない行の数。空の行は保存待ちに溜めない
  const [drafts, setDrafts] = useState(0);
  const hostOf = (key: string): HTMLElement => {
    let host = hosts.get(key);
    if (host === undefined) {
      host = document.createElement("div");
      hosts.set(key, host);
    }
    return host;
  };
  const shown = [...paths, ...Array.from({ length: drafts }, () => "")];
  const tableColumns: MdmarkTableColumn[] = [
    // 並びの順に注入するため、見出しで並べ替えさせない
    { key: "path", title: "パス", sortable: false, width: { min: PATH_COLUMN_MIN_WIDTH }, render: cellRenderer((row) => hostOf(`${row.key}:path`)) },
    { key: REMOVE_COLUMN, title: "操作", sortable: false, width: { mode: "nowrap", min: PATH_ACTIONS_MIN_WIDTH }, render: cellRenderer((row) => hostOf(`${row.key}:${REMOVE_COLUMN}`)) },
  ];
  const tableRows: MdmarkTableRow[] = shown.map((path, at) => ({ key: String(at), values: { path } }));
  /** 並びを溜める。前後の空白を除き、空のパスは含めない */
  const save = (next: string[]): void => {
    commit(settingKey, next.map((path) => path.trim()).filter((path) => path !== ""));
  };
  const move = (at: number, by: -1 | 1): void => {
    const next = [...paths];
    const [picked] = next.splice(at, 1);
    if (picked === undefined) return;
    next.splice(at + by, 0, picked);
    save(next);
  };
  if (status === "failed") return <p className={classes.text}>mdmark を読み込めないため、{label}を表示できません。ネットワークにつながっているか確認して、再読み込みしてください。</p>;
  const hint = <p className={classes.text2}>会話を圧縮した後に、Claude Code へ読み込ませる Markdown の文書です。ワークスペースの直下からのパスで記載し、上から順に注入します。</p>;
  if (waitingSince !== null) {
    return (
      <div className={classes.box}>
        <TableLoading startedAt={waitingSince} target="注入する文書" rows={shown.length} />
        {hint}
      </div>
    );
  }
  return (
    <div className={classes.box}>
      <mdmark-table role="group" aria-label={label} className={classes.mdmark} columns={tableColumns} rows={tableRows} features={Object.fromEntries(TABLE_FEATURES_OFF.map((name) => [name, { enabled: false as const }]))} />
      {shown.flatMap((path, at) => {
        const draft = at >= paths.length;
        return [
          createPortal(
            <TextInput
              key={path}
              type="text"
              defaultValue={path}
              placeholder="docs/M1.md"
              aria-label={`${String(at + 1)} 行目のパス`}
              onBlur={(event) => {
                const value = event.target.value.trim();
                // 追加した行: パスを入れたときだけ並びの末尾に溜め、空のままなら行を残すだけにする
                if (draft) {
                  if (value === "") return;
                  setDrafts((count) => count - 1);
                  save([...paths, value]);
                  return;
                }
                if (value === path) return;
                save(paths.map((entry, position) => (position === at ? value : entry)));
              }}
            />,
            hostOf(`${String(at)}:path`),
            `${String(at)}:path`,
          ),
          createPortal(
            <span className={classes.rowActions}>
              <ActionIcon variant="subtle" aria-label={`${String(at + 1)} 行目を上へ移動`} data-tooltip={`${String(at + 1)} 行目を上へ移動`} disabled={draft || at === 0} onClick={() => { move(at, -1); }}>
                <Icon name="up" />
              </ActionIcon>
              <ActionIcon variant="subtle" aria-label={`${String(at + 1)} 行目を下へ移動`} data-tooltip={`${String(at + 1)} 行目を下へ移動`} disabled={draft || at === paths.length - 1} onClick={() => { move(at, 1); }}>
                <Icon name="down" />
              </ActionIcon>
              <ActionIcon variant="subtle" aria-label={`${String(at + 1)} 行目を削除`} data-tooltip={`${String(at + 1)} 行目を削除`} onClick={() => { if (draft) setDrafts((count) => count - 1); else save(paths.filter((_, position) => position !== at)); }}>
                <Icon name="trash" />
              </ActionIcon>
            </span>,
            hostOf(`${String(at)}:${REMOVE_COLUMN}`),
            `${String(at)}:${REMOVE_COLUMN}`,
          ),
        ];
      })}
      <Button variant="default" className={classes.button} onClick={() => { setDrafts((count) => count + 1); }}>
        <Icon name="plus" />
        文書を追加
      </Button>
      {hint}
    </div>
  );
};

export const WorkspaceSettingsScreen = () => {
  const { setTab } = usePreviewSearch();
  const router = useRouter();
  const { index, edits } = useRecords();
  // 開いたとき（記録を読み込み終えて描いたとき）に見出しへフォーカスを移す
  const heading = useRef<HTMLHeadingElement>(null);
  const loaded = index !== null;
  useEffect(() => {
    if (loaded) heading.current?.focus();
  }, [loaded]);
  const add = useAddEdit();
  const [error, setError] = useState<string | null>(null);
  // 開いたときに文字起こしの可否を再読み込みする（用語集のプリセットの候補）
  const transcription = useTranscriptionStatus();
  const { refetch } = transcription;
  useEffect(() => {
    void refetch();
  }, [refetch]);
  const actionLabel = useId();
  const [transcriptionChoice, setTranscriptionChoice] = useState<TranscriptionChoice | null>(null);
  const sessionAccount = useSessionAccount();
  if (index === null) return null;
  const { settings } = index.data;
  const commit: Commit = (key, value) => {
    setError(null);
    add.mutate({ op: "setting", target: SETTINGS_TARGET, key, value }, { onError: (failure) => { setError(failure.message); } });
  };
  const field = (key: string, name: string, children: ReactNode, controlId?: string) => {
    const mark = pendingMarkOf({ edits, blocked: NO_BLOCKED, target: SETTINGS_TARGET, key });
    return (
      <div data-key={key} className={classes.box}>
        <div className={classes.box2}>
          {controlId === undefined ? <span>{name}</span> : <label htmlFor={controlId}>{name}</label>}
          {mark === null ? null : <PendingMark kind={mark} compact />}
        </div>
        {children}
      </div>
    );
  };
  const text = (key: string, name: string, value: string | undefined) =>
    field(key, name, <TextInput key={value} id={`pe-ws-${key}`} type="text" defaultValue={value ?? ""} autoComplete="off" onBlur={(event) => { if (event.target.value !== (value ?? "")) commit(key, event.target.value); }} />, `pe-ws-${key}`);
  const record = settings as unknown as Record<string, unknown>;
  const rowsOf = (key: string) => (record[key] ?? []) as Record<string, string>[];
  return (
    <main id="main" className={classes.main}>
      <div className={classes.box3}>
        <div className={classes.box4}>
          <h1 ref={heading} tabIndex={-1} className={classes.title}>設定</h1>
          {/* 開く前の画面に戻る。URL で直に開いたときは概要を開く */}
          <Button variant="default" className={classes.button2} onClick={() => { if (router.history.canGoBack()) router.history.back(); else setTab("overview"); }}>
            <Icon name="x" />
            閉じる
          </Button>
        </div>
        <form noValidate aria-label="ワークスペースの設定" className={classes.form} onSubmit={(event) => { event.preventDefault(); }}>
          <fieldset className={classes.fieldset}>
            <legend className={classes.legend}>話し合い</legend>
            {text("summary", "題名", settings.summary)}
            {field("description", "説明", <Textarea key={settings.description} id="pe-ws-description" rows={2} defaultValue={settings.description ?? ""} onBlur={(event) => { if (event.target.value !== (settings.description ?? "")) commit("description", event.target.value === "" ? null : event.target.value); }} />, "pe-ws-description")}
          </fieldset>
          <fieldset className={classes.fieldset}>
            <legend className={classes.legend}>関連</legend>
            {field("links", "関連する場所", <TableField settingKey="links" rows={rowsOf("links")} commit={commit} />)}
          </fieldset>
          <fieldset className={classes.fieldset}>
            <legend className={classes.legend}>会話の圧縮</legend>
            {field("compact_docs", "圧縮の後に注入する文書", <PathListField settingKey="compact_docs" label="圧縮の後に注入する文書" paths={(record["compact_docs"] ?? []) as string[]} commit={commit} />)}
          </fieldset>
          <fieldset className={classes.fieldset}>
            <legend className={classes.legend}>変更履歴</legend>
            {field(
              "history_limit",
              "保持する回数",
              <>
                <TextInput
                  key={settings.history_limit}
                  id="pe-ws-history_limit"
                  type="number"
                  min={1}
                  step={1}
                  inputMode="numeric"
                  className={classes.textInput}
                  defaultValue={settings.history_limit ?? ""}
                  onBlur={(event) => {
                    const parsed = HistoryLimitSchema.safeParse(event.target.value === "" ? undefined : event.target.value);
                    if (parsed.success && parsed.data !== settings.history_limit) commit("history_limit", parsed.data);
                  }}
                />
                <p className={classes.text2}>変更履歴に残す書き換えのまとまりの数です。</p>
              </>,
              "pe-ws-history_limit",
            )}
          </fieldset>
          <fieldset className={classes.fieldset}>
            <legend className={classes.legend}>音声入力</legend>
            {(() => {
              const current = ((settings as unknown as Record<string, unknown>).transcription ?? {}) as { action?: string; preset?: string | null };
              const action: TranscriptionAction = current.action === "send" || current.action === "insert" ? current.action : "review";
              const preset = typeof current.preset === "string" ? current.preset : null;
              // 記録の値が選んだときと変わっていれば、続けて選んだ値を捨てて記録の値を使用する
              const base = JSON.stringify(current);
              if (transcriptionChoice !== null && transcriptionChoice.base !== base) setTranscriptionChoice(null);
              const chosen = transcriptionChoice?.base === base ? transcriptionChoice : null;
              /** もう一方の値を、続けて選んだ値（無ければ記録の値）で保って溜める */
              const choose = (next: { action: TranscriptionAction } | { preset: string | null }) => {
                const value = { action: chosen?.action ?? action, preset: chosen?.preset === undefined ? preset : chosen.preset, ...next };
                setTranscriptionChoice({ base, ...value });
                commit("transcription", value);
              };
              const status = transcription.data ?? null;
              const usable = status !== null && status.available;
              const names = usable ? (preset !== null && !status.presets.includes(preset) ? [...status.presets, preset] : status.presets) : [];
              const unavailable = status !== null && !status.available && status.reason !== null ? PRESET_UNAVAILABLE_TEXT[status.reason] : null;
              return (
                <>
                  {field(
                    "transcription",
                    "文字起こし後の挙動",
                    <>
                      <div role="radiogroup" aria-labelledby={actionLabel} className={classes.box5}>
                        <span id={actionLabel} className={classes.srOnly}>
                          文字起こし後の挙動
                        </span>
                        {TRANSCRIPTION_ACTIONS.map((choice) => (
                          <label key={choice.value} className={classes.label}>
                            <input type="radio" name="pe-ws-transcription-action" value={choice.value} defaultChecked={choice.value === action} className={classes.input} onChange={(event) => { if (event.target.checked) choose({ action: choice.value }); }} />
                            {choice.label}
                          </label>
                        ))}
                      </div>
                      <p className={classes.text2}>「レビュー中に追加する」は文字起こしの結果を挿入した全文をレビュー中に追加し、送信しません。「入力欄へ挿入する」はカーソルの位置に挿入するだけです。「送信する」はその書き込みだけで Claude Code へ送信します。</p>
                    </>,
                  )}
                  {field(
                    "transcription.preset",
                    "用語集のプリセット",
                    <>
                      <select className={fieldStyles.field} id="pe-ws-transcription-preset" value={preset ?? ""} disabled={!usable} aria-describedby="pe-ws-transcription-preset-hint" onChange={(event) => { choose({ preset: event.target.value === "" ? null : event.target.value }); }}>
                        {usable ? (
                          <>
                            <option value="">{SERVICE_DEFAULT_PRESET}</option>
                            {names.map((name) => (
                              <option key={name} value={name}>
                                {name}
                              </option>
                            ))}
                          </>
                        ) : (
                          <option value={preset ?? ""}>{preset ?? SERVICE_DEFAULT_PRESET}</option>
                        )}
                      </select>
                      <p id="pe-ws-transcription-preset-hint" className={classes.text3}>
                        {unavailable === null ? "文字起こしの補正に使用する用語集です。候補は文字起こしのサービスから取得します。" : (
                          <>
                            <Icon name="alert" className={classes.icon} />
                            {unavailable}
                          </>
                        )}
                      </p>
                    </>,
                    "pe-ws-transcription-preset",
                  )}
                </>
              );
            })()}
          </fieldset>
          <fieldset className={classes.fieldset}>
            <legend className={classes.legend}>MindStella のセッション</legend>
            <SessionAccountField {...sessionAccount} />
          </fieldset>
          {error === null ? null : (
            <p role="alert" className={classes.text4}>
              <Icon name="alert" className={classes.icon} />
              {error}
            </p>
          )}
        </form>
      </div>
    </main>
  );
};
