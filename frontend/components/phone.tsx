import { useEffect, useState } from "react";
import { Bell } from "lucide-react";
import { phoneState, turnOff, turnOn, type PhoneState } from "../lib/phone";
import { useConnection } from "../lib/saved";

/** The first row of Preferences, on a phone or computer that can show notifications. */
export function DeviceNotifications({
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
    if (offline) return;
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
    // A new device can take a while. The choice shows at once, and goes back if it did not work.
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
          : "This device could not turn on notifications. Try again.",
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
        Notifications on this device
      </strong>
      {state === "blocked" ? (
        <span className="muted small">
          Blocked in your browser or device settings
        </span>
      ) : (
        <div
          className="preference-choice"
          role="radiogroup"
          aria-label="Notifications on this device"
        >
          {(["on", "off"] as const).map((choice) => (
            <label key={choice}>
              <input
                type="radio"
                name="device-notifications"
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
