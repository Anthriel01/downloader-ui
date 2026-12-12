import { Gauge, TriangleAlert } from "lucide-react";
import type { NetworkInfo } from "../domain/types";
import { useNetwork } from "../state/context";

const COST = { free: "unmetered", metered: "metered", unknown: "unknown" } as const;

/** Data saver state in the header; warns when the VPN goes through a relay (every byte counts twice). */
export function NetworkBadge() {
  const { info } = useNetwork();
  if (!info) return null;
  const relay = info.path === "relay";
  if (!info.policy.saver && !relay) return null;
  return (
    <span role="status" title={describe(info)}
      className={`inline-flex h-8 items-center gap-1.5 rounded-lg border px-2 text-xs font-medium ${relay ? "border-warn/50 text-warn" : "border-accent/50 text-accent"}`}>
      {relay ? <TriangleAlert size={14} /> : <Gauge size={14} />}
      <span className="max-sm:sr-only">{relay ? "Relay connection" : "Data saver"}</span>
    </span>
  );
}

export function describe(info: NetworkInfo): string {
  const parts = [`PC link: ${COST[info.pc]}`];
  if (info.path !== "local") parts.push(`this device: ${COST[info.client]}`);
  if (info.path === "direct") parts.push("phone and PC talk directly");
  if (info.path === "relay") {
    parts.push(`traffic goes through a Tailscale relay${info.relay ? ` (${info.relay})` : ""}, so files cross the internet twice`);
  }
  parts.push(info.policy.saver ? `${info.policy.reason}: up to ${info.policy.quality_cap}, smallest files, no previews` : info.policy.reason);
  return parts.join(". ") + ".";
}
