"use client";

import { useEffect, useState } from "react";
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

export function SavePolicyLibrary({ offline }: { offline: boolean }) {
  const [available, setAvailable] = useState(false);
  const [save, setSave] = useState<
    { kind: "idle" | "saving" | "error" } | { kind: "saved"; count: number }
  >({ kind: "idle" });

  useEffect(() => setAvailable(supportsOfflinePolicies()), []);
  if (!available) return null;

  async function saveLibrary() {
    setSave({ kind: "saving" });
    try {
      const result = await offlinePolicies({ type: "save-library" });
      if (!result) throw new Error("Offline storage is unavailable.");
      setSave({ kind: "saved", count: result.policies.length });
    } catch {
      setSave({ kind: "error" });
    }
  }

  return (
    <div className="policy-offline-controls">
      <button
        type="button"
        className="button"
        disabled={offline || save.kind === "saving"}
        onClick={() => void saveLibrary()}
      >
        {save.kind === "saving" ? "Saving…" : "Save policy library"}
      </button>
      <a className="text-button" href="/offline-policies.html">
        Saved policies
      </a>
      {save.kind === "saved" && (
        <p role="status">
          {save.count} {save.count === 1 ? "policy" : "policies"} saved on this
          device.
        </p>
      )}
      {save.kind === "error" && (
        <p role="alert">Could not save the library. Try again while online.</p>
      )}
    </div>
  );
}
