"use client";
import { useState } from "react";
import { KeyRound, X } from "lucide-react";
import { api, okSchema } from "../lib/api";
import { errorMessage } from "../lib/academic";
export function PasswordDialog({
  required,
  close,
  changed,
  signOut,
}: {
  required: boolean;
  close: () => void;
  changed: () => Promise<void>;
  signOut: () => Promise<void>;
}) {
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <div className="modal-overlay">
      <section
        className="modal panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="password-heading"
        onKeyDown={(e) => {
          if (e.key === "Escape" && !required) close();
        }}
      >
        {!required && (
          <button
            className="modal-close"
            aria-label="Close password change"
            onClick={close}
          >
            <X size={20} />
          </button>
        )}
        <span className="brand-mark">
          <KeyRound />
        </span>
        <h2 id="password-heading">
          {required ? "Make this account yours." : "Change your password."}
        </h2>
        <p className="muted">
          {required
            ? "Replace your initial password before using your account. Your new password will be known only to you."
            : "Use a strong password that you do not use elsewhere."}
        </p>
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setError("");
            if (password !== confirmation) {
              setError("The new passwords do not match.");
              return;
            }
            setBusy(true);
            try {
              await api("password", okSchema, {
                current_password: current,
                new_password: password,
              });
              setCurrent("");
              setPassword("");
              setConfirmation("");
              await changed();
            } catch (e) {
              setError(errorMessage(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          <label className="field">
            Current password
            <input
              autoFocus
              type="password"
              autoComplete="current-password"
              value={current}
              onChange={(e) => setCurrent(e.target.value)}
              required
              maxLength={128}
            />
          </label>
          <label className="field">
            New password
            <input
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              minLength={12}
              maxLength={128}
            />
          </label>
          <label className="field">
            Confirm new password
            <input
              type="password"
              autoComplete="new-password"
              value={confirmation}
              onChange={(e) => setConfirmation(e.target.value)}
              required
              minLength={12}
              maxLength={128}
            />
          </label>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <button className="button primary full-width" disabled={busy}>
            {busy ? "Updating…" : "Save new password"}
          </button>
        </form>
        {required && (
          <button
            className="text-button"
            disabled={busy}
            onClick={() =>
              void signOut().catch((e) => setError(errorMessage(e)))
            }
          >
            Sign out instead
          </button>
        )}
        <p className="fine-print">
          At least 12 characters. Common passwords and passwords similar to your
          account details are rejected.
        </p>
      </section>
    </div>
  );
}
