// PoC: 起動
import "@mantine/core/styles.layer.css";
import "./global.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { PocApp } from "./poc-app";

const container = document.querySelector("#root");
if (container !== null) {
  createRoot(container).render(
    <StrictMode>
      <PocApp />
    </StrictMode>,
  );
}
