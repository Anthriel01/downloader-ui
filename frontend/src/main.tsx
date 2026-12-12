import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Capacitor } from "@capacitor/core";
import "@fontsource-variable/bricolage-grotesque";
import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "./index.css";
import App from "./App";
import { appDevice } from "./adapters/AppDevice";
import { HttpApi } from "./adapters/HttpApi";
import { LocalConnectionStore, LocalPendingQueue, LocalSavedFiles } from "./adapters/LocalStores";
import { webDevice } from "./adapters/WebDevice";
import { MobileRoot } from "./mobile/MobileRoot";
import { AppProvider } from "./state/context";
import { NetworkStore } from "./state/NetworkStore";

// Composition root: the only place that picks concrete adapters.
const root = createRoot(document.getElementById("root")!);

if (Capacitor.isNativePlatform()) {
  root.render(
    <StrictMode>
      <MobileRoot device={appDevice()} connections={new LocalConnectionStore()} pending={new LocalPendingQueue()}
        saved={new LocalSavedFiles()} />
    </StrictMode>,
  );
} else {
  const device = webDevice();
  const net = new NetworkStore(device.network);
  const api = new HttpApi({ clientNetwork: net.header });
  net.attach(api);
  root.render(
    <StrictMode>
      <AppProvider api={api} net={net} device={device}>
        <App />
      </AppProvider>
    </StrictMode>,
  );
}
