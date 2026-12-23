"use client";
import { useEffect, useState } from "react";
import { z } from "zod";
import { api, okSchema } from "../lib/api";
import { errorMessage } from "../lib/academic";
import { controlsSchema, ruleSchema, type Management } from "../lib/management";
import { ScopeSection, type Place } from "./audience-picker";
import { Picker } from "./picker";
import { moment } from "../lib/reports";
const ruleLabels = {
  inherit: "Inherit from parent",
  forced: "Always mandatory",
  choice: "Poster chooses",
  optional: "Optional only",
} satisfies Record<z.infer<typeof ruleSchema>, string>;
export function ManagementControls({
  data,
  changed,
}: {
  data: Management;
  changed: () => Promise<void>;
}) {
  const [place, setPlace] = useState<Place>({ scope: 0, section: "" });
  return (
    <section>
      {data.rules.length > 0 && (
        <div className="panel editor">
          <h2>Category notification rules</h2>
          <p className="muted small">
            A change applies to posts published from now on. Posts already
            published keep the rule they had.
          </p>
          {data.rules.map((c) => (
            <CategoryRule
              key={c.id + ":" + c.rule}
              category={c}
              changed={changed}
            />
          ))}
        </div>
      )}
      {data.scope_tree.length > 0 && (
        <section className="section-spaced">
          <h2>Area permission overrides</h2>
          <p className="muted small">
            Allow or deny single permissions in one place, for a role, a person
            or everyone signed in. Overrides come after what their roles give
            them.
          </p>
          <div className="checker-controls">
            <ScopeSection
              tree={data.scope_tree}
              value={place}
              onChange={setPlace}
            />
          </div>
          {!place.section && (
            <p className="empty">
              Choose a scope, such as a year, batch or subject, to see and
              change its overrides.
            </p>
          )}
          {place.section && (
            <AreaControls
              key={`${place.scope}:${place.section}`}
              place={place}
              changed={changed}
            />
          )}
        </section>
      )}
    </section>
  );
}
function CategoryRule({
  category,
  changed,
}: {
  category: Management["rules"][number];
  changed: () => Promise<void>;
}) {
  const [rule, setRule] = useState(category.rule);
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <form
      className="rule-row"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          await api("notification-rules", okSchema, {
            category_id: category.id,
            rule,
            reason,
          });
          await changed();
          setReason("");
          setMessage("Rule saved for future publications.");
        } catch (e) {
          setMessage(errorMessage(e));
        } finally {
          setBusy(false);
        }
      }}
    >
      <div>
        <h3>{category.name}</h3>
        {category.effective !== category.rule && (
          <p className="fine-print">
            In use now: {ruleLabels[category.effective]}
          </p>
        )}
      </div>
      <label className="field">
        Rule
        <select
          aria-label={`${category.name} rule`}
          value={rule}
          onChange={(e) => setRule(ruleSchema.parse(e.target.value))}
        >
          {ruleSchema.options.map((r) => (
            <option value={r} key={r}>
              {ruleLabels[r]}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        Reason for change
        <input
          aria-label={`Reason for change to the ${category.name} rule`}
          required
          maxLength={500}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </label>
      <button
        className="button"
        aria-label={`Save ${category.name} rule`}
        disabled={busy || rule === category.rule || !reason.trim()}
      >
        Save
      </button>
      {message && <p role="status">{message}</p>}
    </form>
  );
}
const effectSchema = z.enum(["inherit", "allow", "deny"]);
type Effect = z.infer<typeof effectSchema>;
type Target =
  | { kind: "baseline"; key: string; name: string }
  | { kind: "role" | "member"; key: string; name: string; id: number };
function AreaControls({
  place,
  changed,
}: {
  place: Place;
  changed: () => Promise<void>;
}) {
  const [data, setData] = useState<z.infer<typeof controlsSchema> | null>(null);
  const [targetKey, setTargetKey] = useState("");
  const [effects, setEffects] = useState<Record<string, Effect>>({});
  const [expires, setExpires] = useState("");
  const [reason, setReason] = useState("");
  const [search, setSearch] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [sync, setSync] = useState<boolean | null>(null);
  const [review, setReview] = useState(false);
  const url = `management/areas?scope=${place.scope}&section=${encodeURIComponent(place.section)}`;
  async function refresh() {
    setData(await api(url, controlsSchema));
  }
  useEffect(() => {
    let active = true;
    void api(url, controlsSchema)
      .then((d) => {
        if (active) setData(d);
      })
      .catch((e) => {
        if (active) setMessage(errorMessage(e));
      });
    return () => {
      active = false;
    };
  }, [url]);
  const targets: Target[] = data
    ? [
        ...(data.can_baseline
          ? [
              {
                kind: "baseline",
                key: "baseline",
                name: "Everyone signed in (baseline)",
              } satisfies Target,
            ]
          : []),
        ...data.roles.map(
          (r) =>
            ({
              kind: "role",
              key: `role:${r.id}`,
              name: `Role: ${r.name}`,
              id: r.id,
            }) satisfies Target,
        ),
        ...data.users.map(
          (u) =>
            ({
              kind: "member",
              key: `member:${u.id}`,
              name: `Person: ${u.name} (${u.username})`,
              id: u.id,
            }) satisfies Target,
        ),
      ]
    : [];
  const target = targets.find((t) => t.key === targetKey);
  const labels = new Map(data?.catalogue.map((e) => [e.key, e.label]) ?? []);
  const labelFor = (key: string) => labels.get(key) ?? key;
  function choose(key: string) {
    setTargetKey(key);
    setReview(false);
    setReason("");
    const t = targets.find((t) => t.key === key);
    const current = data?.overwrites.find(
      (o) =>
        o.scope_id === data.scope_id &&
        (t?.kind === "baseline"
          ? o.role_id === null && o.member_id === null
          : t?.kind === "role"
            ? o.role_id === t.id
            : o.member_id === (t?.kind === "member" ? t.id : -1)),
    );
    setEffects(
      Object.fromEntries(
        data?.capabilities.map((c) => [
          c,
          current?.allows.includes(c)
            ? "allow"
            : current?.denies.includes(c)
              ? "deny"
              : "inherit",
        ]) ?? [],
      ),
    );
    const date = current?.expires ? new Date(current.expires) : null;
    setExpires(
      date
        ? new Date(date.getTime() - date.getTimezoneOffset() * 60000)
            .toISOString()
            .slice(0, 19)
        : "",
    );
  }
  async function run(action: () => Promise<void>) {
    setBusy(true);
    setMessage("");
    try {
      await action();
    } catch (e) {
      setMessage(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  if (!data) return <p>{message || "Loading permission controls…"}</p>;
  return (
    <section className="panel editor">
      <h3>
        {data.synced
          ? "Synchronized with category"
          : "Independent area permissions"}
      </h3>
      <p className="notice">
        {data.synced
          ? `Overrides are stored on ${data.category} and apply to synchronized areas within the selected scope. Switching to independent copies the current restrictions.`
          : "This area uses its own overrides. Synchronizing again replaces effective area overrides with category rules."}{" "}
        Public published reading remains public.
      </p>
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      <fieldset className="progression-fields" disabled={busy}>
        {data.can_sync && (
          <>
            <button
              className="button"
              onClick={() => {
                setSync(!data.synced);
                setReason("");
                setReview(false);
              }}
            >
              {data.synced ? "Make independent" : "Synchronize with category"}
            </button>
            {sync !== null && (
              <form
                className="notice"
                onSubmit={(e) => {
                  e.preventDefault();
                  void run(async () => {
                    await api("area-sync", okSchema, {
                      area_id: data.id,
                      synced: sync,
                      reason,
                    });
                    setSync(null);
                    setTargetKey("");
                    await refresh();
                    await changed();
                    setMessage("Permission synchronization updated.");
                  });
                }}
              >
                <h4>
                  {sync
                    ? "Use category permissions?"
                    : "Copy category restrictions to this area?"}
                </h4>
                <label className="field">
                  Reason for synchronization change
                  <input
                    required
                    aria-label="Synchronization reason"
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    maxLength={500}
                  />
                </label>
                <button className="button primary" disabled={!reason.trim()}>
                  Confirm synchronization change
                </button>
                <button
                  type="button"
                  className="button"
                  onClick={() => setSync(null)}
                >
                  Cancel
                </button>
              </form>
            )}
          </>
        )}
        <h4>Current overrides</h4>
        <p className="fine-print">
          Inherited scope rows are shown for context. The editor changes the
          selected area's own scope. Inherit removes this target's explicit
          effect; other rules still apply.
        </p>
        {data.overwrites.length ? (
          <div
            className="table-wrap"
            role="region"
            aria-label="Permission overrides"
            tabIndex={0}
          >
            <table className="stacked-table">
              <thead>
                <tr>
                  <th>Target</th>
                  <th>Scope</th>
                  <th>Allow</th>
                  <th>Deny</th>
                  <th>Expiry</th>
                </tr>
              </thead>
              <tbody>
                {data.overwrites.map((o) => (
                  <tr key={o.id}>
                    <td>
                      {o.role_id
                        ? (data.roles.find((r) => r.id === o.role_id)?.name ??
                          "Role")
                        : o.member_id
                          ? (data.users.find((u) => u.id === o.member_id)
                              ?.name ?? "Person")
                          : "Everyone"}
                    </td>
                    <td data-label="Scope">{o.scope}</td>
                    <td data-label="Allow">
                      {o.allows.map(labelFor).join(", ") || "None"}
                    </td>
                    <td data-label="Deny">
                      {o.denies.map(labelFor).join(", ") || "None"}
                    </td>
                    <td data-label="Expiry">
                      {o.expires
                        ? `${moment(o.expires)}${new Date(o.expires) <= new Date() ? " · Expired" : ""}`
                        : "No expiry"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p>No explicit overrides.</p>
        )}
        {sync === null && (
          <>
            <Picker
              label="Override target"
              nodes={targets.map((target) => ({
                label: target.name,
                value: target.key,
              }))}
              selected={targetKey ? [targetKey] : []}
              onChange={([key]) => choose(key)}
            />
            {target && (
              <>
                <label className="field">
                  Find permission
                  <input
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                  />
                </label>
                <div className="permission-effects">
                  {data.capabilities
                    .filter((c) =>
                      `${c} ${labelFor(c)}`
                        .toLowerCase()
                        .includes(search.trim().toLowerCase()),
                    )
                    .map((c) => (
                      <label className="field" key={c}>
                        {labelFor(c)}
                        <select
                          aria-label={`Effect for ${labelFor(c)}`}
                          value={effects[c] ?? "inherit"}
                          onChange={(e) => {
                            setEffects((v) => ({
                              ...v,
                              [c]: effectSchema.parse(e.target.value),
                            }));
                            setReview(false);
                          }}
                        >
                          {effectSchema.options.map((v) => (
                            <option key={v} value={v}>
                              {v}
                            </option>
                          ))}
                        </select>
                      </label>
                    ))}
                </div>
                <label className="field">
                  Permission expiry, optional
                  <input
                    aria-label="Permission expiry"
                    value={expires}
                    type="datetime-local"
                    step="1"
                    onChange={(e) => {
                      setExpires(e.target.value);
                      setReview(false);
                    }}
                  />
                </label>
                <label className="field">
                  Reason for permission change
                  <input
                    aria-label="Permission change reason"
                    required
                    maxLength={500}
                    value={reason}
                    onChange={(e) => {
                      setReason(e.target.value);
                      setReview(false);
                    }}
                  />
                </label>
                <button
                  className="button"
                  disabled={!reason.trim()}
                  onClick={() => setReview(true)}
                >
                  Review permission changes
                </button>
                {review && (
                  <div className="notice">
                    <h4>Apply overrides for {target.name}?</h4>
                    <p>
                      Allow:{" "}
                      {Object.keys(effects)
                        .filter((c) => effects[c] === "allow")
                        .map(labelFor)
                        .join(", ") || "None"}
                    </p>
                    <p>
                      Deny:{" "}
                      {Object.keys(effects)
                        .filter((c) => effects[c] === "deny")
                        .map(labelFor)
                        .join(", ") || "None"}
                    </p>
                    <p>
                      All other permissions inherit.{" "}
                      {data.synced
                        ? "Applies through category rules in this scope."
                        : "Applies to this independent area."}
                    </p>
                    <button
                      className="button primary"
                      onClick={() =>
                        void run(async () => {
                          await api(
                            "overwrites",
                            z.object({ id: z.number() }),
                            {
                              area_id: data.id,
                              ...(target.kind === "role"
                                ? { role_id: target.id }
                                : target.kind === "member"
                                  ? { member_id: target.id }
                                  : {}),
                              allows: Object.keys(effects).filter(
                                (c) => effects[c] === "allow",
                              ),
                              denies: Object.keys(effects).filter(
                                (c) => effects[c] === "deny",
                              ),
                              expires: expires
                                ? new Date(expires).toISOString()
                                : null,
                              reason,
                            },
                          );
                          setReview(false);
                          await refresh();
                          await changed();
                          setMessage(
                            "Permission overrides saved. Effective permissions still include other applicable roles and overrides.",
                          );
                        })
                      }
                    >
                      Confirm permission changes
                    </button>
                  </div>
                )}
              </>
            )}
          </>
        )}
      </fieldset>
    </section>
  );
}
