// 図の拡大（画面設計『図の拡大.tsx』）。窓の端から余白を空けて重ね、外側を押すか Esc で閉じる。Mermaid の記法を持つ図は mdmark の `<mdmark-map>` で描き、記法を持たない図はホイールで拡大・縮小し、背景のドラッグで動かす。Raw で記法を出し、差分の表示の間は詳細パネルと同じ色・凡例・行の差分を出す
import { ActionIcon, Button, Modal, rem } from "@mantine/core";
import { useCallback, useEffect, useRef, useState, type PointerEvent } from "react";

import { useLibrary } from "@/shared/adapters/libraries";
import { DomHost } from "@/shared/components/dom-host";
import { rawDiffLines } from "@/shared/core/body-render";
import { diffLineParts, LINE_DIFF_TIMEOUT_MS, type JsDiff } from "@/shared/core/diff";
import { h } from "@/shared/core/dom-parts";

import classes from "./diagram-viewer.module.css";

const SCALE = { min: 0.2, max: 6, button: 1.25, wheel: 1.12, fitMax: 3 };

/** 開いたときに図の周りに空ける余白（px） */
const FIT_MARGIN = 16;

/** 図の文字・ボタンの上では、ドラッグの代わりに選択とクリックを受ける */
const NO_DRAG_SELECTOR = "button, text, foreignObject, .nodeLabel, .edgeLabel, .label";

const withNewline = (text: string): string => (text.endsWith("\n") ? text : `${text}\n`);

export type DiagramViewerProps = {
  svg: string;
  /** 図の記法。あるとき Raw を配置する */
  source?: string | null;
  /** 差分の表示の間、その図の前のバージョンの記法 */
  beforeSource?: string | null;
  /** 詳細パネルの図の凡例と「削除したもの」の HTML（プレビューが組み立てる） */
  notes?: string | null;
  /** 色を付けない種類の図に枠を付けるか */
  framed?: boolean;
  onClose: () => void;
};

export const DiagramViewer = ({ svg, source = null, beforeSource = null, notes = null, framed = false, onClose }: DiagramViewerProps) => {
  const { status, library } = useLibrary("jsdiff");
  const mdmark = useLibrary("mdmark").status;
  // 記法を持つ図は、mdmark を読み込み終えてから `<mdmark-map>` で描く
  const mapped = source !== null && mdmark === "ready";
  // Dialog は portal へ描くので、窓の要素を受け取ってから配置する
  const [canvas, setCanvas] = useState<HTMLDivElement | null>(null);
  const stage = useRef<HTMLDivElement>(null);
  const [view, setView] = useState({ scale: 1, x: 0, y: 0 });
  const [raw, setRaw] = useState(false);
  const drag = useRef<{ x: number; y: number } | null>(null);
  // 開く前にフォーカスがあった要素（図を拡大表示のボタン）を覚え、閉じたら戻す。開いた状態で描き始めるため、Modal の returnFocus は働かない
  // 背面の inert は閉じた後の DOM の変化で除外されるので、除外された後に戻す
  const [returnTo] = useState(() => document.activeElement);
  useEffect(
    () => () => {
      window.setTimeout(() => {
        if (returnTo instanceof HTMLElement && returnTo.isConnected) returnTo.focus();
      });
    },
    [returnTo],
  );
  const zoomAt = useCallback((factor: number, originX: number, originY: number): void => {
    setView((current) => {
      const scale = Math.max(SCALE.min, Math.min(SCALE.max, current.scale * factor));
      return { scale, x: originX - (originX - current.x) * (scale / current.scale), y: originY - (originY - current.y) * (scale / current.scale) };
    });
  }, []);
  const centerZoom = (factor: number): void => {
    const box = canvas?.getBoundingClientRect();
    if (box !== undefined) zoomAt(factor, box.width / 2, box.height / 2);
  };
  useEffect(() => {
    const element = canvas;
    if (element === null) return undefined;
    const onWheel = (event: WheelEvent): void => {
      event.preventDefault();
      const box = element.getBoundingClientRect();
      zoomAt(event.deltaY < 0 ? SCALE.wheel : 1 / SCALE.wheel, event.clientX - box.left, event.clientY - box.top);
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    // 開いたときは、窓に収まる大きさで中央に配置する
    const copy = stage.current?.querySelector("svg");
    const box = copy?.viewBox.baseVal;
    if (copy !== null && copy !== undefined && box !== undefined && box.width > 0) {
      copy.removeAttribute("style");
      copy.setAttribute("width", String(box.width));
      copy.setAttribute("height", String(box.height));
    }
    let placed = false;
    const observer = new ResizeObserver(() => {
      if (placed || element.clientWidth === 0 || copy === null || copy === undefined) return;
      placed = true;
      const frame = element.getBoundingClientRect();
      const width = box?.width ?? copy.clientWidth;
      const height = box?.height ?? copy.clientHeight;
      if (width === 0 || height === 0) return;
      const scale = Math.min(SCALE.fitMax, (frame.width - FIT_MARGIN) / width, (frame.height - FIT_MARGIN) / height);
      setView({ scale, x: (frame.width - width * scale) / 2, y: (frame.height - height * scale) / 2 });
    });
    observer.observe(element);
    return () => {
      element.removeEventListener("wheel", onWheel);
      observer.disconnect();
    };
  }, [canvas, zoomAt]);
  const createRaw = useCallback(() => {
    const pre = h({ tag: "pre", attrs: { class: "dg-raw", tabindex: "0", role: "region", "aria-label": "図の記法" }, children: [source ?? ""] });
    if (beforeSource === null || status !== "ready" || source === null) return { node: pre };
    const parts = diffLineParts(withNewline(beforeSource), withNewline(source), library as JsDiff);
    if (parts === null) return { node: pre };
    pre.classList.add("df-raw");
    pre.replaceChildren(...rawDiffLines({ parts, deadline: performance.now() + LINE_DIFF_TIMEOUT_MS }));
    return { node: pre };
  }, [source, beforeSource, status, library]);
  const onPointerDown = (event: PointerEvent<HTMLDivElement>): void => {
    if ((event.target as Element).closest(NO_DRAG_SELECTOR) !== null) return;
    event.preventDefault();
    drag.current = { x: event.clientX - view.x, y: event.clientY - view.y };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const onPointerMove = (event: PointerEvent<HTMLDivElement>): void => {
    const start = drag.current;
    if (start !== null) setView({ ...view, x: event.clientX - start.x, y: event.clientY - start.y });
  };
  const release = (): void => {
    drag.current = null;
  };
  return (
    // 窓の端から 24px の間を空けて広げる
    <Modal.Root opened xOffset={rem(24)} yOffset={rem(24)} onClose={onClose}>
      <Modal.Overlay />
      <Modal.Content classNames={{ content: `${classes.content} ${framed ? "df-frame" : ""}` }}>
        {/* 開いたらタイトルへフォーカスを移す。上部のバーの縮小・拡大は図が mdmark の図に切り替わると消えるため、フォーカスの移り先にしない */}
        <Modal.Title className={classes.srOnly} tabIndex={-1} data-autofocus>図の拡大</Modal.Title>
        <div className={classes.toolbar}>
          {mapped ? null : (
            <>
              <ActionIcon variant="subtle" aria-label="縮小" onClick={() => { centerZoom(1 / SCALE.button); }}>
                −
              </ActionIcon>
              <span className={classes.zoom}>{`${String(Math.round(view.scale * 100))}%`}</span>
              <ActionIcon variant="subtle" aria-label="拡大" onClick={() => { centerZoom(SCALE.button); }}>
                ＋
              </ActionIcon>
            </>
          )}
          {source === null ? null : (
            <Button variant="subtle" aria-pressed={raw} className={classes.rawToggle} onClick={() => { setRaw(!raw); }}>
              Raw
            </Button>
          )}
        </div>
        {mapped ? (
          <mdmark-map hidden={raw} className={classes.map} source={source} options={{ wheelZoom: true, fill: true, unsupported: "mermaid", before: beforeSource ?? undefined }} />
        ) : (
          // 背景のドラッグはポインターの操作で、拡大と Raw のボタンがキーボードの手段になる
          <div ref={setCanvas} hidden={raw} className={classes.canvas} onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={release} onPointerCancel={release}>
          {/* mermaid が描いた SVG をそのまま配置する */}
            <div ref={stage} className={classes.stage} style={{ transform: `translate(${String(view.x)}px, ${String(view.y)}px) scale(${String(view.scale)})` }} dangerouslySetInnerHTML={{ __html: svg }} />
          </div>
        )}
        {raw ? <DomHost create={createRaw} className={classes.raw} /> : null}
        {/* `<mdmark-map>` は差分の凡例を自分で描くため、詳細パネルの凡例は mermaid で描くときだけ配置する */}
        {mapped || notes === null ? null : <div dangerouslySetInnerHTML={{ __html: notes }} />}
      </Modal.Content>
    </Modal.Root>
  );
};
