"use client";
import { useCallback, useEffect, useState } from "react";
import { z } from "zod";
import { api, okSchema, type PostIconName, type Session } from "../lib/api";
import { useConnection } from "../lib/saved";
import { InstallBand } from "./install";
import { LoadError, PageHeading } from "./interaction";
import { DeviceNotifications } from "./phone";
import { PostIcon, suggestIcon } from "./post-icon";

const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "The request failed.";
const preferencesSchema = z.array(
  z.object({ category_id: z.number(), inbox: z.boolean(), email: z.boolean() }),
);
const DELIVERY = [
  { label: "Inbox and email", inbox: true, email: true },
  { label: "Inbox only", inbox: true, email: false },
  { label: "Off", inbox: false, email: false },
];
const CATEGORY_ICONS: Record<string, PostIconName> = {
  Academics: "subject",
  Policies: "policy",
};
const categoryIcon = (name: string) =>
  CATEGORY_ICONS[name] ?? suggestIcon(name);

export function Preferences({
  session,
  changePassword,
}: {
  session: Session;
  changePassword: () => void;
}) {
  const [preferences, setPreferences] = useState<z.infer<
    typeof preferencesSchema
  > | null>(null);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");
  const { offline } = useConnection();
  const staff = session.user?.category === "management";
  const always = session.categories.filter(
    (category) => category.notification_rule === "forced",
  );
  const [failed, setFailed] = useState("");
  const load = useCallback(() => {
    setFailed("");
    api("preferences", preferencesSchema)
      .then(setPreferences)
      .catch((e) => setFailed(errorText(e)));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    if (!saved) return;
    const timer = setTimeout(() => setSaved(false), 2500);
    return () => clearTimeout(timer);
  }, [saved]);
  async function choose(id: number, inbox: boolean, email: boolean) {
    const next = { category_id: id, inbox, email };
    setSaved(false);
    setError("");
    try {
      await api("preferences", okSchema, next);
      setPreferences((all) => [
        ...(all ?? []).filter((p) => p.category_id !== id),
        next,
      ]);
      setSaved(true);
    } catch (e) {
      setError(errorText(e));
    }
  }
  return (
    <section>
      <PageHeading
        title="Preferences"
        help="Choose how much you want to hear about each one."
        actions={
          <span role="status" className="preference-saved">
            {saved && "Saved"}
          </span>
        }
      />
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <InstallBand />
      {failed && <LoadError message={failed} retry={load} />}
      {preferences && (
        <>
          <div className="preference-list">
            <DeviceNotifications
              phoneKey={session.integrations.phone}
              failed={setError}
            />
            {session.categories
              .filter((category) => !always.includes(category))
              .map(({ id, name }) => {
                const current = preferences.find(
                  (p) => p.category_id === id,
                ) ?? { inbox: true, email: true };
                return (
                  <div className="preference-row" key={id}>
                    <strong>
                      <PostIcon name={categoryIcon(name)} size={26} />
                      {name}
                    </strong>
                    <div
                      className="preference-choice"
                      role="radiogroup"
                      aria-label={name}
                    >
                      {DELIVERY.map(({ label, inbox, email }) => (
                        <label key={label}>
                          <input
                            type="radio"
                            name={`preference-${id}`}
                            disabled={offline}
                            checked={
                              current.inbox === inbox && current.email === email
                            }
                            onChange={() => void choose(id, inbox, email)}
                          />
                          {label}
                        </label>
                      ))}
                    </div>
                  </div>
                );
              })}
          </div>
          <div className="preference-always">
            <PostIcon
              name={always[0] ? categoryIcon(always[0].name) : "important"}
              size={24}
            />
            <div>
              <strong>
                Always sent to you:{" "}
                {always.length
                  ? always.map((category) => category.name).join(", ")
                  : "required notices"}
              </strong>
              <p>
                {always.length > 0 && "So is anything marked as required. "}
                You get these in your inbox and by email.
              </p>
            </div>
          </div>
        </>
      )}
      {staff && (
        <>
          <p className="fine-print">
            {session.integrations.email.startsWith("local")
              ? "Email is off on this portal: messages are saved to a folder instead of being sent."
              : "Email is on. Check that a test message arrives before you rely on it."}
            {!session.integrations.phone &&
              " Device notifications are not set up on this portal."}
          </p>
          <div className="preference-password">
            <h2>Password</h2>
            <button className="button" onClick={changePassword}>
              Change password
            </button>
          </div>
        </>
      )}
    </section>
  );
}
