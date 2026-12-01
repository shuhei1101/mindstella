// 起動: QueryClient とルーターを作り、#root に描く
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "@/app/app";
import { PocVoicePanel } from "@/app/poc-voice-panel";
import { createQueryClient } from "@/app/query-client";
import { createAppRouter } from "@/app/router";
import { pocWatchPage } from "@/shared/core/poc-voice-persist";
import "@/shared/styles/index.css";

pocWatchPage();

const container = document.querySelector("#root");
if (container !== null && new URLSearchParams(location.search).get("poc") === "voice") {
  createRoot(container).render(<PocVoicePanel />);
} else if (container !== null) {
  const queryClient = createQueryClient();
  const router = createAppRouter(queryClient);
  createRoot(container).render(
    <StrictMode>
      <App queryClient={queryClient} router={router} />
    </StrictMode>,
  );
}
