// PoC: 保存した録音の断片と出来事の記録を並べ、断片を結合して再生・文字起こしする画面（?poc=voice）
import { useEffect, useState } from "react";

import { postTranscription } from "@/shared/api/generated/preview";
import { pocClear, pocFailures, pocListChunks, pocListEvents, pocListRecordings, type PocChunk, type PocEvent, type PocRecording } from "@/shared/core/poc-voice-persist";

/** 時刻を JST の時:分:秒.ミリ秒にする */
const timeOf = (at: number): string => `${new Date(at).toLocaleTimeString("ja-JP", { timeZone: "Asia/Tokyo", hour12: false })}.${String(at % 1000).padStart(3, "0")}`;

type Loaded = { events: PocEvent[]; recordings: PocRecording[]; chunks: PocChunk[] };

const readAll = async (): Promise<Loaded> => {
  const [events, recordings, chunks] = await Promise.all([pocListEvents(), pocListRecordings(), pocListChunks()]);
  return { events, recordings, chunks };
};

/** 断片を結合して文字起こしし、結果の文を返却する */
const transcribeJoined = async (recording: PocRecording, chunks: PocChunk[]): Promise<string> => {
  const own = chunks.filter((chunk) => chunk.recording === recording.recording).sort((a, b) => a.seq - b.seq);
  const audio = new Blob(own.map((chunk) => chunk.blob), { type: recording.mimeType });
  try {
    const response = await postTranscription(audio, { headers: { "Content-Type": audio.type } });
    return `${String(response.status)}: ${(response.data as { text?: string }).text ?? ""}`;
  } catch (error) {
    return `失敗: ${String(error)}`;
  }
};

/** 結果をサーバーのアクセスログに残す（クエリ文字列に入れて 1,500 文字ごとに GET する） */
const sendReport = async (loaded: Loaded): Promise<void> => {
  const lines: string[] = [];
  for (const recording of loaded.recordings) {
    const own = loaded.chunks.filter((chunk) => chunk.recording === recording.recording).sort((a, b) => a.seq - b.seq);
    const last = own.at(-1);
    const bytes = own.reduce((sum, chunk) => sum + chunk.blob.size, 0);
    lines.push(`REC ${recording.recording} state=${recording.state} chunks=${String(own.length)} bytes=${String(bytes)} start=${timeOf(recording.startedAt)} last=${last === undefined ? "-" : `${timeOf(last.at)}/${last.phase}`}`);
    lines.push(`TEXT ${recording.recording} ${await transcribeJoined(recording, loaded.chunks)}`);
  }
  for (const event of loaded.events) lines.push(`EV ${timeOf(event.at)} ${event.type} ${event.detail}`);
  lines.push(`FAILURES ${String(pocFailures())}`);
  const text = lines.join("\n");
  const id = String(Date.now());
  const size = 1500;
  for (let index = 0; index * size < text.length; index += 1) {
    const part = text.slice(index * size, (index + 1) * size);
    await fetch(`${location.pathname}?poc-report=${id}-${String(index)}&body=${encodeURIComponent(part)}`);
  }
};

const RecordingRow = ({ recording, chunks }: { recording: PocRecording; chunks: PocChunk[] }) => {
  const [url, setUrl] = useState<string | null>(null);
  const [text, setText] = useState<string | null>(null);
  const own = chunks.filter((chunk) => chunk.recording === recording.recording).sort((a, b) => a.seq - b.seq);
  const bytes = own.reduce((sum, chunk) => sum + chunk.blob.size, 0);
  const last = own.at(-1);
  const join = (): Blob => new Blob(own.map((chunk) => chunk.blob), { type: recording.mimeType });
  const play = (): void => {
    setUrl(URL.createObjectURL(join()));
  };
  const transcribe = async (): Promise<void> => {
    setText("文字起こし中…");
    const audio = join();
    try {
      const response = await postTranscription(audio, { headers: { "Content-Type": audio.type } });
      setText(`${String(response.status)}: ${(response.data as { text?: string }).text ?? ""}`);
    } catch (error) {
      setText(`失敗: ${String(error)}`);
    }
  };
  return (
    <li className="border-b border-border py-2">
      <div>
        {recording.recording}・{recording.state}・{recording.mimeType}・開始 {timeOf(recording.startedAt)}
      </div>
      <div>
        断片 {String(own.length)} 件・{String(Math.round(bytes / 1024))} KB・最後の断片 {last === undefined ? "-" : `${timeOf(last.at)}（${last.phase}）`}
      </div>
      <div className="flex gap-2 py-1">
        <button type="button" className="rounded-sm border border-border px-3 py-2" onClick={play}>
          再生
        </button>
        <button type="button" className="rounded-sm border border-border px-3 py-2" onClick={() => void transcribe()}>
          文字起こし
        </button>
      </div>
      {url !== null && (
        <audio controls src={url}>
          <track kind="captions" />
        </audio>
      )}
      {text !== null && <p className="whitespace-pre-wrap">{text}</p>}
    </li>
  );
};

/** PoC の画面 */
export const PocVoicePanel = () => {
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [reporting, setReporting] = useState<string | null>(null);
  const load = async (): Promise<void> => {
    setLoaded(await readAll());
  };
  useEffect(() => {
    let active = true;
    void readAll().then((next) => {
      if (active) setLoaded(next);
    });
    return () => {
      active = false;
    };
  }, []);
  const clear = async (): Promise<void> => {
    await pocClear();
    await load();
  };
  return (
    <main className="mx-auto max-w-3xl p-4 text-sm">
      <h1 className="text-lg font-bold">PoC: 録音の保存と出来事の記録</h1>
      <div className="flex gap-2 py-2">
        <button type="button" className="rounded-sm border border-border px-3 py-2" onClick={() => void load()}>
          読み込み直す
        </button>
        <button type="button" className="rounded-sm border border-border px-3 py-2" onClick={() => void clear()}>
          全て削除
        </button>
        <button
          type="button"
          className="rounded-sm border border-border px-3 py-2"
          disabled={loaded === null || reporting !== null}
          onClick={() => {
            if (loaded === null) return;
            setReporting("記録中…");
            void sendReport(loaded).then(() => {
              setReporting("記録しました");
            });
          }}
        >
          {reporting ?? "結果を記録する"}
        </button>
      </div>
      <p>このページでの断片の保存の失敗: {String(pocFailures())} 件</p>
      <h2 className="pt-4 font-bold">録音</h2>
      <ul>
        {loaded?.recordings.map((recording) => (
          <RecordingRow key={recording.recording} recording={recording} chunks={loaded.chunks} />
        ))}
      </ul>
      <h2 className="pt-4 font-bold">出来事</h2>
      <ol className="font-mono">
        {loaded?.events.map((event) => (
          <li key={`${String(event.at)}-${event.type}-${event.detail}`} className="break-all">
            {timeOf(event.at)} {event.type} {event.detail}
          </li>
        ))}
      </ol>
    </main>
  );
};
