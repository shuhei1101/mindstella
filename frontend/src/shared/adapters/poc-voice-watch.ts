// PoC #787: 音声入力のストアの段階・知らせ・結果の移り変わりを記録する
import { pocLog } from "@/shared/adapters/poc-reload-log";
import { readVoiceState, subscribeVoice } from "@/shared/stores/voice-store";

export const watchVoiceForPoc = (): void => {
  let phase: string | null = null;
  let notice: string | null = null;
  let results = "";
  subscribeVoice(() => {
    const state = readVoiceState();
    const nextPhase = state.session?.phase ?? null;
    if (nextPhase !== phase) {
      pocLog("voice-phase", { from: phase, to: nextPhase, restored: state.session?.restored != null, elapsed: state.session?.elapsed ?? null });
      phase = nextPhase;
    }
    const nextNotice = state.notice?.kind ?? null;
    if (nextNotice !== notice) {
      pocLog("voice-notice", { kind: nextNotice });
      notice = nextNotice;
    }
    const nextResults = Object.entries(state.results)
      .map(([key, result]) => `${key}=${result.kind}`)
      .join(",");
    if (nextResults !== results) {
      pocLog("voice-results", { results: nextResults });
      results = nextResults;
    }
  });
};
