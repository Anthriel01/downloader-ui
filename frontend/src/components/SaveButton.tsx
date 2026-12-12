import type { ReactNode } from "react";
import { needsConfirm } from "../domain/dataPolicy";
import { formatBytes } from "../domain/format";
import type { Job, MediaItem } from "../domain/types";
import { useNetwork, useServices } from "../state/context";
import { mimeOf, saveToPhone } from "../state/saveToPhone";

interface Props {
  /** Server path, e.g. an item's download_url or a ZIP/artifact path. */
  path: string;
  filename: string;
  label: string;
  className: string;
  children: ReactNode;
  /** A job item: the PC is told once the phone has it (and may drop its copy). */
  item?: { job: Job; item: MediaItem };
  size?: number | null;
}

/** "Save" for a file: a browser download on the PC, the system downloader in the phone app. */
export function SaveButton({ path, filename, label, className, children, item, size }: Props) {
  const services = useServices();
  const { api, device, notify } = services;
  const net = useNetwork();

  if (!device.saver) {
    return <a className={className} href={api.url(path)} download aria-label={label} title={label}>{children}</a>;
  }
  const save = async () => {
    const big = net.device === "metered" ? needsConfirm(size, net.info?.policy) : null;
    if (big && !confirm(`${formatBytes(big)} over mobile data. Save to the phone anyway?`)) return;
    if (item) {
      if (await saveToPhone(services, item.job, item.item)) notify(`Saving ${filename} to the phone`, "good");
      return;
    }
    try {
      await device.saver!.save({ url: api.url(path).replace(/[?&]key=[^&]+/, ""), filename, mime: mimeOf(filename),
        headers: api.authHeaders() });
      notify(`Saving ${filename} to the phone`, "good");
    } catch (e) {
      notify(`Could not save ${filename}: ${e instanceof Error ? e.message : String(e)}`, "bad");
    }
  };
  return <button type="button" className={className} aria-label={label} title={label} onClick={() => void save()}>{children}</button>;
}
