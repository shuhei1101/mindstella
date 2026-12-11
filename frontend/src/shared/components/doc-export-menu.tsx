// 資料のエクスポートのメニュー（部品設計『資料のエクスポートのメニュー.tsx』）。形式の選択・Markdown の警告・処理中・エラーを中身を替えて出す
import { useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";

import { Icon, type IconName } from "@/shared/components/icon";
import { Button } from "@/shared/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/shared/components/ui/popover";
import { buildDocExport, downloadBlob, downloadText, fetchWorkspaceFile, mdmarkAssets, stripEmbeddedHtml } from "@/shared/core/doc-export";
import { isEmbedded } from "@/shared/core/embedded";
import { bodyDocPath, fetchWorkspaceText } from "@/shared/core/includes";
import type { Item, RecordIndex } from "@/shared/core/records";
import { includesQuery } from "@/shared/hooks/preview-queries";
import { cn } from "@/shared/lib/cn";

type View = "choose" | "warn" | "busy" | "error";

const WARN_TEXT = "埋め込んだ HTML・チャート・操作できる部品は含まれず、共通のスタイルも外れます。";
const ASSETS_ERROR_TEXT = "mdmark のスタイルとスクリプトを読み込めませんでした。ネットワークにつながっているか確かめて、再試行してください。";
const MISSING_FILES_TEXT = "次のファイルを読み込めませんでした。ワークスペースの files/ にあるか確認して、再試行してください。";

const TITLES: Record<View, string> = { choose: "エクスポート", busy: "エクスポート", warn: "Markdown でエクスポートしますか?", error: "エクスポートできませんでした" };

const Row = ({ icon, name, sub, busy, disabled, focused, onPress }: { icon: IconName; name: string; sub: string; busy: boolean; disabled: boolean; focused: boolean; onPress: () => void }) => (
  // eslint-disable-next-line jsx-a11y/no-autofocus -- 中身を替えたときに選んでいた行へフォーカスを戻す
  <button type="button" autoFocus={focused} aria-disabled={disabled || undefined} className={cn("flex w-full max-w-72 cursor-pointer items-start gap-2 rounded-control p-2 text-left hover:bg-accent", disabled && !busy && "opacity-50")} onClick={() => { if (!disabled) onPress(); }}>
    <Icon name={busy ? "spin" : icon} className={cn(busy && "animate-spin motion-reduce:animate-none")} />
    <span className="flex flex-col">
      <span className="text-small font-medium">{name}</span>
      <span role={busy ? "status" : undefined} className="text-xs text-muted-foreground">
        {sub}
      </span>
    </span>
  </button>
);

/** 警告・エラーの文と、その下に並べるパス */
const Message = ({ text, paths, alert }: { text: string; paths: readonly string[]; alert: boolean }) => (
  <div role={alert ? "alert" : undefined} className="flex flex-col gap-1 text-small">
    <p className="flex gap-1">
      <Icon name="alert" />
      {text}
    </p>
    {paths.length > 0 ? (
      <ul className="flex flex-col gap-0.5 pl-5 font-mono text-xs break-all">
        {paths.map((path) => (
          <li key={path}>{path}</li>
        ))}
      </ul>
    ) : null}
  </div>
);

/** メニューの中身 */
export type DocExportView = View;

export type DocExportMenuProps = {
  view?: DocExportView;
  /** 中身を出した時点でフォーカスを配置する行 */
  focus?: "html" | "md";
  onFormat: (format: "html" | "md") => void;
  onConfirm: () => void;
  onBack: () => void;
  onRetry: () => void;
  /** 取れなかったファイルの本文のパス。`view` が `error` で 1 件以上あれば、ファイルを読み込めなかった文とパスの並びを出す */
  missingFiles?: readonly string[];
};

/** メニューの中身。開閉とエクスポートの処理は `DocExportControl` が持つ */
export const DocExportMenu = ({ view = "choose", focus = "html", onFormat, onConfirm, onBack, onRetry, missingFiles = [] }: DocExportMenuProps) => {
  const busy = view === "busy";
  const titleId = useId();
  return (
    <div role="dialog" aria-labelledby={titleId} aria-busy={busy || undefined}>
      <p id={titleId} className="mb-1 text-small font-medium">{TITLES[view]}</p>
      {view === "choose" || busy ? (
        <div role="group" aria-labelledby={titleId}>
          <Row icon="code" name="HTML でエクスポート" sub={busy ? "エクスポートしています…" : "スタイルと用語のツールチップを含む 1 つのファイル。動画・音声があれば zip"} busy={busy} disabled={busy} focused={busy || focus === "html"} onPress={() => { onFormat("html"); }} />
          <Row icon="doc" name="Markdown でエクスポート" sub="本文の Markdown だけ" busy={false} disabled={busy} focused={!busy && focus === "md"} onPress={() => { onFormat("md"); }} />
        </div>
      ) : (
        <div className="flex w-72 max-w-full flex-col gap-2">
          {view === "warn" ? <Message text={WARN_TEXT} paths={[]} alert={false} /> : <Message text={missingFiles.length > 0 ? MISSING_FILES_TEXT : ASSETS_ERROR_TEXT} paths={missingFiles} alert />}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={onBack}>
              戻る
            </Button>
            {/* eslint-disable-next-line jsx-a11y/no-autofocus -- 中身を替えたときに主のボタンへフォーカスを移す */}
            <Button autoFocus onClick={view === "warn" ? onConfirm : onRetry}>
              {view === "warn" ? "エクスポート" : "再試行"}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
};

export type DocExportControlProps = { item: Item; source: string; index: RecordIndex };

/** 詳細の見出しの「エクスポート」。メニューの開閉とエクスポートの処理を持つ */
export const DocExportControl = ({ item, source, index }: DocExportControlProps) => {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [view, setView] = useState<View>("choose");
  const [focus, setFocus] = useState<"html" | "md">("html");
  const [missingFiles, setMissingFiles] = useState<readonly string[]>([]);
  // 組み立てている間に閉じたとき、組み立て終えたファイルを保存させない
  const generation = useRef(0);
  const exportHtml = async (): Promise<void> => {
    setView("busy");
    setMissingFiles([]);
    generation.current += 1;
    const mine = generation.current;
    const assets = await mdmarkAssets();
    if (mine !== generation.current) return;
    if (!assets.ok) {
      setView("error");
      return;
    }
    try {
      // 取り込み先の本文（本文のファイルがワークスペースの外部なら無し）
      const docPath = bodyDocPath(item.body ?? "");
      const includes = docPath === null ? {} : await queryClient.query(includesQuery({ markdown: source, docPath, load: fetchWorkspaceText }));
      if (mine !== generation.current) return;
      // 配る書き出しの中ではワークスペースのファイルを取れないため、本文の参照をそのまま入れる
      const result = await buildDocExport({ item, source, index, assets, includes, fetchFile: isEmbedded() ? null : fetchWorkspaceFile, now: new Date() });
      if (mine !== generation.current) return;
      if (!result.ok) {
        setMissingFiles(result.missing);
        setView("error");
        return;
      }
      downloadBlob({ name: result.name, blob: result.blob });
      setOpen(false);
    } catch {
      if (mine === generation.current) setView("error");
    }
  };
  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) {
          setView("choose");
          setFocus("html");
        } else {
          generation.current += 1;
        }
      }}
    >
      <PopoverTrigger render={<Button variant="ghost" size="icon" aria-label="エクスポート" title="エクスポート" />}>
        <Icon name="download" />
      </PopoverTrigger>
      <PopoverContent>
        <DocExportMenu
          view={view}
          focus={focus}
          missingFiles={missingFiles}
          onFormat={(format) => {
            if (format === "html") void exportHtml();
            else setView("warn");
          }}
          onConfirm={() => {
            downloadText({ name: `${item.id}.mark.md`, text: stripEmbeddedHtml(source), type: "text/markdown" });
            setOpen(false);
          }}
          onBack={() => {
            setFocus(view === "warn" ? "md" : "html");
            setView("choose");
          }}
          onRetry={() => { void exportHtml(); }}
        />
      </PopoverContent>
    </Popover>
  );
};
