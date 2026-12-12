import type { Job, MediaItem } from "../domain/types";
import type { Api } from "../ports";
import type { Device, SavedFiles } from "../ports/device";

interface Deps { api: Api; device: Device; saved?: SavedFiles; notify: (t: string, tone?: "info" | "good" | "bad") => void }

/** Hand one finished file to the phone's system downloader (resumable, survives closing the app). */
export async function saveToPhone({ api, device, saved, notify }: Deps, job: Job, item: MediaItem): Promise<boolean> {
  if (!device.saver || !saved || !item.download_url || saved.has(item.id)) return false;
  const name = item.filename ?? `${job.id}-${item.index}`;
  try {
    // The pairing code goes in a header, not the URL: the system downloader lists its URLs.
    const url = api.url(item.download_url).replace(/[?&]key=[^&]+/, "");
    const saveId = await device.saver.save({ url, filename: name, headers: api.authHeaders() });
    saved.add({ saveId, jobId: job.id, itemId: item.id });
    return true;
  } catch (e) {
    notify(`Could not save ${name}: ${e instanceof Error ? e.message : String(e)}`, "bad");
    return false;
  }
}
