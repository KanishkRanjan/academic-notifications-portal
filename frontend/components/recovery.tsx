"use client";
import { useEffect, useState } from "react";
import { z } from "zod";
import { X, KeyRound } from "lucide-react";
import { api, okSchema } from "../lib/api";
import { errorMessage } from "../lib/academic";
import type { RecoveryMode } from "../lib/onboarding";
export function RecoveryDialog({
  mode,
  close,
  signIn,
  requestNew,
}: {
  mode: RecoveryMode;
  close: () => void;
  signIn: () => Promise<void>;
  requestNew: () => void;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");
  const [valid, setValid] = useState<boolean | null>(null);
  useEffect(() => {
    setDone(false);
    setError("");
    setPassword("");
    setConfirmation("");
    setValid(null);
    if (mode.kind !== "reset") return;
    let active = true;
    void api("password-reset/check", z.object({ valid: z.boolean() }), {
      uid: mode.uid,
      token: mode.token,
    })
      .then((r) => {
        if (active) setValid(r.valid);
      })
      .catch((e) => {
        if (active) setError(errorMessage(e));
      });
    return () => {
      active = false;
    };
  }, [mode]);
  return (
    <div className="modal-overlay">
      <section
        className="modal panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="recovery-heading"
        onKeyDown={(e) => {
          if (e.key === "Escape" && !busy) close();
        }}
      >
        <button
          className="modal-close"
          aria-label="Close account recovery"
          disabled={busy}
          onClick={close}
        >
          <X size={20} />
        </button>
        <span className="brand-mark">
          <KeyRound />
        </span>
        <h2 id="recovery-heading">
          {mode.kind === "request"
            ? "Get a password link."
            : "Set your campus password."}
        </h2>
        {mode.kind === "reset" && valid !== true ? (
          <>
            <p role="status">
              {error ||
                (valid === false
                  ? "This link is invalid or expired. Request a new link."
                  : "Checking your link…")}
            </p>
            {(valid === false || error) && (
              <button className="button primary" onClick={requestNew}>
                Request a new link
              </button>
            )}
          </>
        ) : done ? (
          <>
            <p role="status" className="notice">
              {mode.kind === "request"
                ? "If an active account matches that email, a password link will be sent. Check your email and allow time for delivery. Request limits may delay repeated attempts."
                : "Your password is saved. Sign in with your username and new password."}
            </p>
            <button className="button primary" onClick={() => void signIn()}>
              Back to sign in
            </button>
          </>
        ) : (
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              setError("");
              if (mode.kind === "reset" && password !== confirmation) {
                setError("The passwords do not match.");
                return;
              }
              setBusy(true);
              try {
                await api(
                  mode.kind === "request"
                    ? "password-reset/request"
                    : "password-reset/confirm",
                  okSchema,
                  mode.kind === "request"
                    ? { email }
                    : {
                        uid: mode.uid,
                        token: mode.token,
                        password,
                        confirmation,
                      },
                );
                setPassword("");
                setConfirmation("");
                setDone(true);
              } catch (e) {
                setError(errorMessage(e));
              } finally {
                setBusy(false);
              }
            }}
          >
            {mode.kind === "request" ? (
              <>
                <p>
                  Enter your college email address. Your password stays
                  unchanged until you use a valid link.
                </p>
                <label className="field">
                  College email
                  <input
                    autoFocus
                    type="email"
                    autoComplete="email"
                    aria-label="Recovery email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                    maxLength={254}
                  />
                </label>
              </>
            ) : (
              <>
                <p>
                  Invitation and recovery links expire and can be used once. Use
                  a password of at least 12 characters.
                </p>
                <label className="field">
                  New password
                  <input
                    autoFocus
                    type="password"
                    autoComplete="new-password"
                    aria-label="Recovery new password"
                    minLength={12}
                    maxLength={128}
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </label>
                <label className="field">
                  Confirm new password
                  <input
                    type="password"
                    autoComplete="new-password"
                    aria-label="Recovery password confirmation"
                    minLength={12}
                    maxLength={128}
                    required
                    value={confirmation}
                    onChange={(e) => setConfirmation(e.target.value)}
                  />
                </label>
              </>
            )}
            {error && (
              <p role="alert" className="error">
                {error}
              </p>
            )}
            <button disabled={busy} className="button primary full-width">
              {busy
                ? "Working…"
                : mode.kind === "request"
                  ? "Request password link"
                  : "Save new password"}
            </button>
          </form>
        )}
      </section>
    </div>
  );
}
