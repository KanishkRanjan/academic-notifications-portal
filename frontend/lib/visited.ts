/**
 * What the portal answered during this visit, so that going back to a page shows it at once while it
 * is read again. It is only in memory, for one person. Anything that somebody saves empties it: after
 * that a page waits for the newest answer rather than showing what was just changed as it was before.
 */
const MOST = 60;
/** These say that something was seen. They change nothing that is worth waiting for. */
const ONLY_SEEN = /(^|\/)(open(-\w+)?|view)$/;

const answers = new Map<string, unknown>();
let turn = 0;

/** Taken before a request leaves. An answer from before something was saved is not remembered. */
export const nowVisiting = () => turn;

export function remember(path: string, answer: unknown, asked: number) {
  if (asked !== turn) return;
  answers.delete(path);
  answers.set(path, answer);
  const oldest = answers.keys().next();
  if (answers.size > MOST && !oldest.done) answers.delete(oldest.value);
}

/** The same for a copy that this device kept. It never takes the place of a newer answer. */
export function recall(path: string, copy: unknown, asked: number) {
  if (!answers.has(path)) remember(path, copy, asked);
}

export const changes = (path: string) => !ONLY_SEEN.test(path);

export function forgetVisit() {
  turn++;
  answers.clear();
}

export const forgetPage = (path: string) => void answers.delete(path);

/** The last answer for this address, or null when it was not read during this visit. */
export function visited<T>(
  path: string,
  schema: {
    safeParse: (answer: unknown) => { success: boolean; data?: T };
  },
): T | null {
  if (!answers.has(path)) return null;
  const found = schema.safeParse(answers.get(path));
  return found.success ? (found.data ?? null) : null;
}
