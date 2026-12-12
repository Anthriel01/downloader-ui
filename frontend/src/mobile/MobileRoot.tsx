import { useMemo, useState } from "react";
import App from "../App";
import { HttpApi } from "../adapters/HttpApi";
import type { Connection, ConnectionStore, Device, PendingQueue, SavedFiles } from "../ports/device";
import { AppProvider } from "../state/context";
import { NetworkStore } from "../state/NetworkStore";
import { PairScreen } from "./PairScreen";

interface Props { device: Device; connections: ConnectionStore; pending: PendingQueue; saved: SavedFiles }

/** The phone app: pair once, then the same UI as on the PC, talking to the PC over Tailscale. */
export function MobileRoot({ device, connections, pending, saved }: Props) {
  const [conn, setConn] = useState<Connection | null>(() => connections.get());
  const wiring = useMemo(() => {
    if (!conn) return null;
    const net = new NetworkStore(device.network);
    const api = new HttpApi({ ...conn, clientNetwork: net.header });
    net.attach(api);
    return { api, net };
  }, [conn, device]);

  if (!conn || !wiring) {
    return <PairScreen device={device} onPaired={(c) => { connections.set(c); setConn(c); }} />;
  }
  const unpair = () => { connections.clear(); setConn(null); };
  return (
    <AppProvider key={conn.baseUrl + conn.code} api={wiring.api} net={wiring.net} device={device} pending={pending}
      saved={saved} unpair={unpair}>
      <App pcAddress={conn.baseUrl.replace(/^https?:\/\//, "")} />
    </AppProvider>
  );
}
