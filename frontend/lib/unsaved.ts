import { useEffect, useRef, useState } from "react";
import { guard } from "./portal-location";
import { asking, draftOf, keepDraft } from "./saved";

type Typed = Record<string, unknown>;

/** Asks before the page is left while something in it is changed and not saved. */
export function useGuard(changed: boolean) {
  useEffect(() => (changed ? guard(() => {}) : undefined), [changed]);
}

/**
 * Keeps typed work from being lost. The page asks before it is left with changes, and what was typed
 * stays on this device, so that it is back after a reload or after signing in again.
 *
 * `name` names what is edited, and is empty while nothing is. `restore` puts kept values back.
 */
export function useUnsaved<T extends Typed>(
  name: string,
  values: T,
  restore: (values: T) => void,
) {
  const text = JSON.stringify(values);
  const start = useRef({ name: "", text: "", person: 0 });
  const [restored, setRestored] = useState(false);
  useEffect(() => {
    if (start.current.name !== name) {
      start.current = { name, text, person: asking() || 0 };
      const { person } = start.current;
      const kept = name && person ? draftOf(name, person, "") : null;
      // A copy from before the page changed may lack something that is needed now.
      const fits = !!kept && Object.keys(values).every((key) => key in kept);
      if (fits) restore(kept as T);
      setRestored(fits);
      return;
    }
    if (!name) return;
    const { person } = start.current;
    const changed = text !== start.current.text;
    if (person) keepDraft(name, person, changed ? values : null);
    if (changed) return guard(() => keepDraft(name, person, null));
  }, [name, text]);

  function finish(next = text) {
    start.current.text = next;
    keepDraft(name, start.current.person, null);
    guard(null);
    setRestored(false);
  }
  return {
    /** Whether the page shows what was typed before it was left. */
    restored,
    /** Call this when the work is saved. */
    saved: () => finish(),
    /** Goes back to what was there before the changes. */
    startAgain() {
      const first = start.current.text;
      finish(first);
      restore(JSON.parse(first) as T);
    },
  };
}
