import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/bricolage-grotesque";
import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "./index.css";
import App from "./App";
import { HttpApi } from "./adapters/HttpApi";
import { AppProvider } from "./state/context";

const api = new HttpApi(); // composition root: swap the adapter here

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AppProvider api={api}>
      <App />
    </AppProvider>
  </StrictMode>,
);
