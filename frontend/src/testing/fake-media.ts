// テスト用のマイクと録音: getUserMedia・MediaRecorder・AudioContext を差し替え、止めたトラックと閉じた音声の処理の数を数える
import { vi } from "vitest";

type FakeMedia = {
  /** 止めたトラックの数 */
  readonly stoppedTracks: () => number;
  /** close した AudioContext の数 */
  readonly closedContexts: () => number;
  /** MediaRecorder の pause を呼んだ数 */
  readonly pausedRecorders: () => number;
  /** MediaRecorder の resume を呼んだ数 */
  readonly resumedRecorders: () => number;
  /** MediaRecorder の stop を呼んだ数 */
  readonly stoppedRecorders: () => number;
  /** 最後の MediaRecorder の start に指定した timeslice（start していなければ undefined） */
  readonly startedWith: () => number | undefined;
  /** 最後の MediaRecorder の dataavailable を、その断片で発火させる */
  readonly emitChunk: (data: Blob) => void;
};

/**
 * getUserMedia・MediaRecorder・AudioContext を差し替える。
 * failure を引き渡すと getUserMedia がその名前の DOMException で断る。
 * peaks は音量を取るたびに順に返却する波形の最大の値（128 が無音、255 が最大。無ければ 192）。
 * stopChunk は stop で出す最後の断片（null なら stop で断片を出さない）。lateStop が真なら、最後の断片と stop のイベントを実物と同じく stop の呼び出しの後に非同期で出す。requestData はその時点の断片 `rq` を出す
 */
export const installFakeMedia = ({ failure, peaks = [192], stopChunk = "ab", lateStop = false }: { failure?: string; peaks?: readonly number[]; stopChunk?: string | null; lateStop?: boolean } = {}): FakeMedia => {
  let stopped = 0;
  let closed = 0;
  let read = 0;
  let paused = 0;
  let resumed = 0;
  let recorderStops = 0;
  let current: FakeRecorder | null = null;
  class FakeAudioContext {
    createMediaStreamSource(): { connect: () => void } {
      return { connect: () => {} };
    }
    createAnalyser(): { fftSize: number; getByteTimeDomainData: (values: Uint8Array) => void } {
      return {
        fftSize: 2048,
        getByteTimeDomainData: (values: Uint8Array) => {
          values.fill(128);
          values[0] = peaks[Math.min(read, peaks.length - 1)] ?? 128;
          read += 1;
        },
      };
    }
    close(): Promise<void> {
      closed += 1;
      return Promise.resolve();
    }
  }
  const track = { stop: () => (stopped += 1) };
  class FakeRecorder {
    static isTypeSupported(type: string): boolean {
      return type === "audio/webm;codecs=opus";
    }
    readonly mimeType: string;
    private readonly listeners: Record<string, (event: { data?: Blob }) => void> = {};
    timeslice: number | undefined;
    // eslint-disable-next-line local/object-params -- ブラウザの API が位置引数で受ける
    constructor(_stream: unknown, options?: { mimeType?: string }) {
      this.mimeType = options?.mimeType ?? "";
    }
    emit(data: Blob): void {
      this.listeners["dataavailable"]?.({ data });
    }
    // eslint-disable-next-line local/object-params -- ブラウザの API が位置引数で受ける
    addEventListener(name: string, listener: (event: { data?: Blob }) => void): void {
      this.listeners[name] = listener;
    }
    start(timeslice?: number): void {
      this.timeslice = timeslice;
    }
    requestData(): void {
      this.emit(new Blob(["rq"]));
    }
    pause(): void {
      paused += 1;
    }
    resume(): void {
      resumed += 1;
    }
    stop(): void {
      recorderStops += 1;
      const finish = (): void => {
        if (stopChunk !== null) this.emit(new Blob([stopChunk]));
        this.listeners["stop"]?.({});
      };
      if (lateStop) queueMicrotask(finish);
      else finish();
    }
  }
  // 作った録音を覚えて、テストから断片を発火させる
  const TrackedRecorder = new Proxy(FakeRecorder, {
    construct: (target, args: ConstructorParameters<typeof FakeRecorder>) => {
      current = new target(...args);
      return current;
    },
  });
  vi.stubGlobal("MediaRecorder", TrackedRecorder);
  vi.stubGlobal("AudioContext", FakeAudioContext);
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: {
      getUserMedia: () => {
        if (failure !== undefined) return Promise.reject(new DOMException("x", failure));
        return Promise.resolve({ getTracks: () => [track] });
      },
    },
  });
  return {
    stoppedTracks: () => stopped,
    closedContexts: () => closed,
    pausedRecorders: () => paused,
    resumedRecorders: () => resumed,
    stoppedRecorders: () => recorderStops,
    startedWith: () => current?.timeslice,
    emitChunk: (data) => current?.emit(data),
  };
};

/** マイクを使用できないページにする（mediaDevices を削除する） */
export const removeFakeMedia = (): void => {
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: undefined });
  vi.unstubAllGlobals();
};
