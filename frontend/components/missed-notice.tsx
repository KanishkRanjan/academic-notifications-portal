import { useMissed } from "../lib/reread";

/** Says that a change was saved while the newest records could not be read, and tries that again. */
export function MissedNotice() {
  const readAgain = useMissed();
  if (!readAgain) return null;
  return (
    <p className="notice missed-notice" role="alert">
      That worked, but the newest records could not be loaded, so this page may
      show old ones.{" "}
      <button
        type="button"
        className="text-button"
        onClick={() => void readAgain()}
      >
        Try again
      </button>
    </p>
  );
}
