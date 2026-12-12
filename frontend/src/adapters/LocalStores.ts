import type { Quality } from "../domain/types";
import type { Connection, ConnectionStore, PendingLink, PendingQueue, SavedFile, SavedFiles } from "../ports/device";

const read = <T,>(key: string, fallback: T): T => {
  try { const v = localStorage.getItem(key); return v ? (JSON.parse(v) as T) : fallback; } catch { return fallback; }
};
const write = (key: string, value: unknown) => localStorage.setItem(key, JSON.stringify(value));

export class LocalPendingQueue implements PendingQueue {
  constructor(private key = "pending-links") {}
  list() { return read<PendingLink[]>(this.key, []); }
  add(text: string, quality: Quality) {
    const link: PendingLink = { id: crypto.randomUUID(), text, quality, added_at: new Date().toISOString() };
    write(this.key, [...this.list(), link]);
    return link;
  }
  remove(id: string) { write(this.key, this.list().filter((l) => l.id !== id)); }
}

export class LocalConnectionStore implements ConnectionStore {
  constructor(private key = "pc-connection") {}
  get() { return read<Connection | null>(this.key, null); }
  set(c: Connection) { write(this.key, c); }
  clear() { localStorage.removeItem(this.key); }
}

const KEEP = 1000; // delivered records kept so old items are never saved again

export class LocalSavedFiles implements SavedFiles {
  constructor(private key = "saved-files") {}
  private all() { return read<SavedFile[]>(this.key, []); }
  waiting() { return this.all().filter((x) => !x.delivered); }
  add(f: SavedFile) { write(this.key, [...this.all().filter((x) => x.itemId !== f.itemId), f].slice(-KEEP)); }
  markDelivered(itemId: string) {
    write(this.key, this.all().map((x) => (x.itemId === itemId ? { ...x, delivered: true } : x)));
  }
  remove(itemId: string) { write(this.key, this.all().filter((x) => x.itemId !== itemId)); }
  has(itemId: string) { return this.all().some((x) => x.itemId === itemId); }
}
