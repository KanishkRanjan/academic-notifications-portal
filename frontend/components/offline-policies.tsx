"use client";

import { useEffect, useState } from "react";
import { Check } from "lucide-react";
import {
  offlinePolicies,
  registerOfflinePolicies,
  supportsOfflinePolicies,
} from "../lib/offline-policies";

export function useOfflinePolicies() {
  const [offline, setOffline] = useState(false);

  useEffect(() => {
    const refresh = () => {
      setOffline(!navigator.onLine);
      if (navigator.onLine && supportsOfflinePolicies()) {
        void offlinePolicies({ type: "refresh" }).catch(() => {});
      }
    };
    const onVisible = () => {
      if (document.visibilityState === "visible") refresh();
    };
    setOffline(!navigator.onLine);
    void registerOfflinePolicies()
      .then(refresh)
      .catch(() => {});
    window.addEventListener("online", refresh);
    window.addEventListener("offline", refresh);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.removeEventListener("online", refresh);
      window.removeEventListener("offline", refresh);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  return offline;
}

/**
 * One line under the policies. Saving changes its words in place, so nothing moves.
 * Reading a policy also saves it, so there may be some saved before the whole library is.
 */
export function SavePolicyLibrary({ offline }: { offline: boolean }) {
  const [available, setAvailable] = useState(false);
  const [saved, setSaved] = useState({ library: false, count: 0 });
  const [state, setState] = useState<"idle" | "saving" | "error">("idle");

  useEffect(() => {
    if (!supportsOfflinePolicies()) return;
    setAvailable(true);
    let current = true;
    offlinePolicies({ type: "read" })
      .then((result) => {
        if (current && result)
          setSaved({ library: result.library, count: result.policies.length });
      })
      .catch(() => {});
    return () => {
      current = false;
    };
  }, []);
  if (!available) return null;

  async function saveLibrary() {
    setState("saving");
    try {
      const result = await offlinePolicies({ type: "save-library" });
      if (!result) throw new Error("Offline storage is unavailable.");
      setSaved({ library: result.library, count: result.policies.length });
      setState("idle");
    } catch {
      setState("error");
    }
  }

  return (
    <div className="policy-offline">
      <p role="status">
        {state === "error" ? (
          "Could not save the policies. Try again while online."
        ) : saved.library ? (
          <>
            <Check size={16} aria-hidden="true" />
            {saved.count === 1
              ? "1 policy is saved on this device."
              : `All ${saved.count} policies are saved on this device.`}
          </>
        ) : (
          "Need these without internet?"
        )}
      </p>
      {!saved.library && (
        <button
          type="button"
          className="text-button"
          disabled={offline || state === "saving"}
          onClick={() => void saveLibrary()}
        >
          {state === "saving" ? "Saving…" : "Save on this device"}
        </button>
      )}
      {saved.count > 0 && (
        <a className="text-button" href="/offline-policies.html">
          Open saved
        </a>
      )}
    </div>
  );
}
