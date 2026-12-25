import { useSyncExternalStore } from "react";

type Read = () => unknown;

const listeners = new Set<() => void>();
/** What could not be read again. */
let missed: Read[] = [];

/**
 * Reads the newest records after something was saved. It never fails: what was saved is saved, also when
 * this reading does not work. The page then says that it may show old records, and offers to try again.
 */
export async function reread(...reads: Read[]) {
  const done = await Promise.allSettled(reads.map(async (read) => read()));
  missed = reads.filter((_, index) => done[index].status === "rejected");
  for (const listener of listeners) listener();
}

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
  return reads.length ? () => reread(...reads) : null;
}
