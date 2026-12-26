import { useSyncExternalStore } from "react";

type Read = () => unknown;

const listeners = new Set<() => void>();
/** What could not be read again, and the page it was for. */
let missed: Read[] = [];
let place = "";

const page = () => window.location.pathname;
function note(reads: Read[]) {
  missed = reads;
  place = page();
  for (const listener of listeners) listener();
}

/**
 * Reads the newest records after something was saved. It never fails: what was saved is saved, also when
 * this reading does not work. The page then says that it may show old records, and offers to try again.
 * Only for work that was saved, because the page says so.
 */
export async function reread(...reads: Read[]) {
  const from = page();
  const done = await Promise.allSettled(reads.map(async (read) => read()));
  // Another page reads its own records.
  if (page() === from)
    note(reads.filter((_, index) => done[index].status === "rejected"));
}

/** Tries again what could not be read. */
export async function readMissed() {
  if (missed.length) await reread(...missed);
}

/** Says that this was read after all. Without it nothing is missed any more, as for another person. */
export function wasRead(read?: Read) {
  if (missed.length) note(read ? missed.filter((one) => one !== read) : []);
}

if (typeof window !== "undefined")
  for (const moved of ["portal-location-change", "popstate"])
    window.addEventListener(moved, () => {
      if (page() !== place) wasRead();
    });

/** Tries again what could not be read, or null when the page shows the newest records. */
export function useMissed() {
  const reads = useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    () => missed,
    () => missed,
  );
  return reads.length ? readMissed : null;
}
