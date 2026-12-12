import { useEffect, useRef } from "react";
import { needsConfirm } from "../domain/dataPolicy";
import type { MediaItem } from "../domain/types";
import { useLive, useNetwork, useServices } from "./context";
import { saveToPhone } from "./saveToPhone";
import { useQueueLinks } from "./useQueueLinks";

const AUTO_KEY = "auto-save";
export const autoSaveEnabled = () => localStorage.getItem(AUTO_KEY) !== "off";
export const setAutoSave = (on: boolean) => localStorage.setItem(AUTO_KEY, on ? "on" : "off");

const POLL_MS = 4000;

/** Phone app only. Sends links that waited while the PC was away, takes links from the share
 *  sheet, saves finished files to the phone and tells the PC once each file is safely saved. */
export function usePhoneSync() {
  const services = useServices();
  const { api, device, pending, saved, notify, store } = services;
  const { connected, jobs } = useLive();
  const net = useNetwork();
  const queue = useQueueLinks();
  const flushing = useRef(false);
  const latestQueue = useRef(queue);
  latestQueue.current = queue;

  // Share sheet -> queue (or the pending list while the PC is away).
  const lastShare = useRef({ text: "", at: 0 });
  useEffect(() => device.inbox?.onShared((text) => {
    const now = Date.now();
    if (text === lastShare.current.text && now - lastShare.current.at < 10_000) return; // same share delivered twice
    lastShare.current = { text, at: now };
    void latestQueue.current(text, defaultQuality()).catch((e) => notify(e instanceof Error ? e.message : String(e), "bad"));
  }), [device, notify]);

  // Links that waited: send them once the PC answers again.
  useEffect(() => {
    if (!connected || !pending || flushing.current) return;
    const waiting = pending.list();
    if (!waiting.length) return;
    flushing.current = true;
    void (async () => {
      let sent = 0;
      for (const link of waiting) {
        try { await api.createJobs([link.text], link.quality); pending.remove(link.id); sent++; } catch { break; }
      }
      if (sent) notify(`${sent} waiting ${sent === 1 ? "link" : "links"} sent to the PC`, "good");
      flushing.current = false;
    })();
  }, [connected, pending, api, notify]);

  // Finished files -> the phone (big ones on mobile data wait for a tap).
  useEffect(() => {
    if (!device.saver || !saved || !connected || !autoSaveEnabled()) return;
    const policy = net.info?.policy;
    for (const job of jobs) {
      for (const item of job.items) {
        if (!ready(item) || saved.has(item.id)) continue;
        if (net.device === "metered" && needsConfirm(item.size_bytes, policy)) continue;
        void saveToPhone(services, job, item);
      }
    }
  }); // runs after every render: cheap, and new jobs arrive through the live store

  // Report files the system downloader finished (also the ones from before the app was closed).
  useEffect(() => {
    if (!device.saver || !saved) return;
    const tick = async () => {
      const list = saved.waiting();
      if (!list.length) return;
      let states: Record<string, string> = {};
      try { states = await device.saver!.states(list.map((f) => f.saveId)); } catch { return; }
      for (const f of list) {
        if (states[f.saveId] === "done") {
          try { store.addJobs([await api.delivered(f.jobId, f.itemId)]); saved.markDelivered(f.itemId); } catch { /* PC away: next tick */ }
        } else if (states[f.saveId] === "failed") {
          saved.remove(f.itemId);
          notify("A file could not be saved to the phone. Tap save to try again.", "bad");
        }
      }
    };
    void tick();
    const t = setInterval(() => void tick(), POLL_MS);
    return () => clearInterval(t);
  }, [device, saved, api, notify, store]);

}

const ready = (i: MediaItem) => i.status === "done" && !i.delivered && !!i.download_url;
const defaultQuality = () => (localStorage.getItem("quality") as "best") || "best";
