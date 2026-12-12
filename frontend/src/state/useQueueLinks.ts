import { useCallback } from "react";
import { capQuality, needsConfirm } from "../domain/dataPolicy";
import { extractUrls, formatBytes } from "../domain/format";
import type { CreateResult, Quality } from "../domain/types";
import { useServices } from "./context";

export type QueueOutcome = "sent" | "pending" | "cancelled";

/** Sends links to the PC. With the data saver on, one big link asks first; if the PC is not
 *  reachable from the phone app, the links wait in ``pending`` and go out when it is back. */
export function useQueueLinks() {
  const { api, store, net, notify, pending } = useServices();

  return useCallback(async (text: string, quality: Quality): Promise<QueueOutcome> => {
    const policy = net.getSnapshot().info?.policy;
    const urls = extractUrls(text);
    if (urls.length === 1 && policy?.saver && policy.confirm_above_bytes) {
      try {
        const probe = await api.probe(/^https?:/i.test(urls[0]) ? urls[0] : `https://${urls[0]}`);
        const q = capQuality(quality, policy);
        const big = needsConfirm(probe.size_estimates[q] ?? probe.size_estimates.best, policy);
        if (big && !confirm(`This is about ${formatBytes(big)} (${q}). ${policy.reason}. Download anyway?`)) return "cancelled";
      } catch { /* no estimate (photo post, login wall...): just download */ }
    }
    let r: CreateResult;
    try {
      r = await api.createJobs([text], quality);
    } catch (e) {
      if (pending && !store.getSnapshot().connected) {
        pending.add(text, quality);
        notify("The PC is not reachable. The link waits here and is sent when the PC is back.", "info");
        return "pending";
      }
      throw e;
    }
    report(r, notify);
    store.addJobs([...r.jobs, ...r.reused]);
    return "sent";
  }, [api, store, net, notify, pending]);
}

function report(r: CreateResult, notify: (t: string, tone?: "info" | "good" | "bad") => void) {
  const n = r.jobs.length;
  if (n || !r.reused.length) notify(`${n} ${n === 1 ? "link" : "links"} added to the queue`, n ? "good" : "info");
  if (r.reused.length) notify(`${r.reused.length} already downloaded, not fetched again`, "info");
  if (r.rejected.length) notify(`Skipped ${r.rejected.length}: ${r.rejected[0].reason}`, "bad");
}
