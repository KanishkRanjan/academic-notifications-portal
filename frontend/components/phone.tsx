import { useEffect, useState } from "react";
import { Bell } from "lucide-react";
import { phoneState, turnOff, turnOn, type PhoneState } from "../lib/phone";
import { useConnection } from "../lib/saved";
import { isPhone } from "./install";

/** The first row of Preferences, on a phone that can show notifications. */
export function PhoneNotifications({
  phoneKey,
  failed,
}: {
  phoneKey: string;
  failed: (message: string) => void;
}) {
  const [state, setState] = useState<PhoneState>("none");
  const [busy, setBusy] = useState(false);
  const { offline } = useConnection();
  useEffect(() => {
    if (!isPhone() || offline) return;
    let here = true;
    phoneState(phoneKey).then(
      (now) => here && setState(now),
      () => {},
    );
    return () => {
      here = false;
    };
  }, [phoneKey, offline]);
  if (state === "none") return null;
  async function choose(next: "on" | "off") {
    const before = state;
    failed("");
    setBusy(true);
    // A new phone can take a while. The choice shows at once, and goes back if it did not work.
    setState(next);
    try {
      if (next === "on") setState(await turnOn(phoneKey));
      else await turnOff();
    } catch (e) {
      setState(before);
      failed(
        // The browser's own errors are not written for the people who read them.
        e instanceof Error && !(e instanceof DOMException)
          ? e.message
          : "This phone could not turn on notifications. Try again.",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className={`preference-row ${state === "blocked" ? "" : "short"}`}>
      <strong>
        <Bell
          size={26}
          fill="currentColor"
          className="post-icon"
          aria-hidden="true"
        />
        Phone notifications
      </strong>
      {state === "blocked" ? (
        <span className="muted small">Blocked in your phone’s settings</span>
      ) : (
        <div
          className="preference-choice"
          role="radiogroup"
          aria-label="Phone notifications"
        >
          {(["on", "off"] as const).map((choice) => (
            <label key={choice}>
              <input
                type="radio"
                name="phone-notifications"
                disabled={busy || offline}
                checked={state === choice}
                onChange={() => void choose(choice)}
              />
              {choice === "on" ? "On" : "Off"}
            </label>
          ))}
        </div>
      )}
    </div>
  );
}
