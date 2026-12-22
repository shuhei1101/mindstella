// 単体テストで `requestAnimationFrame` の処理を止め、描画を待つ間の操作を再現する
import { onTestFinished, vi } from "vitest";

/** これから登録する `requestAnimationFrame` の処理を止める。`release` で、取り消されていない処理を登録した順に実行して元に戻す（呼ばずにテストを終えた場合は、実行せずに元に戻す） */
export const holdFrames = (): { release: () => void } => {
  const held = new Map<number, FrameRequestCallback>();
  let last = 0;
  const cancelReal = window.cancelAnimationFrame.bind(window);
  const request = vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => {
    // 本物の番号と重ならないよう、負の番号にする
    last -= 1;
    held.set(last, callback);
    return last;
  });
  const cancel = vi.spyOn(window, "cancelAnimationFrame").mockImplementation((handle) => {
    if (!held.delete(handle)) cancelReal(handle);
  });
  const restore = (): void => {
    request.mockRestore();
    cancel.mockRestore();
  };
  onTestFinished(restore);
  return {
    release: () => {
      restore();
      for (const callback of held.values()) callback(performance.now());
      held.clear();
    },
  };
};
