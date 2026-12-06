"use client";
import { useEffect, useState } from "react";
import { z } from "zod";
import { api, okSchema } from "../lib/api";
import { errorMessage, type AcademicData } from "../lib/academic";
import { onboardingSchema, importPreviewSchema } from "../lib/onboarding";
import { LoadError, SectionTabs } from "./interaction";
import { BatchSelect } from "./roster";
const tabSchema = z.enum(["import", "staff", "invitations"]);
export function AccountOnboarding({
  data,
  changed,
}: {
  data: AcademicData;
  changed: () => Promise<void>;
}) {
  const [tab, setTab] = useState<z.infer<typeof tabSchema>>("import");
  const [records, setRecords] = useState<z.infer<
    typeof onboardingSchema
  > | null>(null);
  const [message, setMessage] = useState("");
  async function refresh() {
    setRecords(await api("onboarding", onboardingSchema));
  }
  async function load() {
    setMessage("");
    try {
      await refresh();
    } catch (err) {
      setMessage(errorMessage(err));
    }
  }
  useEffect(() => {
    void load();
  }, []);
  return (
    <section>
      <SectionTabs
        label="Onboarding"
        items={[
          { id: "import", label: "Import students" },
          { id: "staff", label: "Staff accounts" },
          { id: "invitations", label: "Invitations" },
        ]}
        selected={tab}
        onSelect={setTab}
      >
        <p className="notice">
          New accounts receive an invitation to set their own password. Creating
          an account grants no staff responsibilities. Assign those separately
          in Permissions. Mail is queued and needs the configured account-mail
          worker.
        </p>
        {message ? (
          <LoadError message={message} retry={() => void load()} />
        ) : !records ? (
          <p role="status">Loading onboarding…</p>
        ) : tab === "import" ? (
          <ImportStudents
            data={data}
            records={records}
            changed={async () => {
              await refresh();
              await changed();
            }}
          />
        ) : tab === "staff" ? (
          <StaffAccounts records={records} changed={refresh} />
        ) : (
          <Invitations records={records} changed={refresh} />
        )}
      </SectionTabs>
    </section>
  );
}
function ImportStudents({
  data,
  records,
  changed,
}: {
  data: AcademicData;
  records: z.infer<typeof onboardingSchema>;
  changed: () => Promise<void>;
}) {
  const [csv, setCsv] = useState("");
  const [batch, setBatch] = useState(0);
  const [cohort, setCohort] = useState(0);
  const [starts, setStarts] = useState("");
  const [reason, setReason] = useState("");
  const [preview, setPreview] = useState<z.infer<
    typeof importPreviewSchema
  > | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  function invalidate() {
    setPreview(null);
    setMessage("");
  }
  return (
    <section>
      <h2>Import one batch at a time</h2>
      <p>
        Choose the academic year, study year and batch, then an intake cohort.
        Up to 500 students per CSV. Every row must pass validation before any
        account is created.
      </p>
      <fieldset className="panel editor scheduled-editor" disabled={busy}>
        <BatchSelect
          data={data}
          value={batch}
          onChange={(v) => {
            setBatch(v);
            invalidate();
          }}
        />
        <label className="field">
          Intake cohort
          <select
            aria-label="Import cohort"
            value={cohort}
            onChange={(e) => {
              setCohort(Number(e.target.value));
              invalidate();
            }}
          >
            <option value={0}>Choose an intake cohort</option>
            {data.cohorts.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          Membership starts, optional
          <input
            aria-label="Import membership starts"
            type="datetime-local"
            value={starts}
            onChange={(e) => {
              setStarts(e.target.value);
              invalidate();
            }}
            onInput={(e) => {
              setStarts(e.currentTarget.value);
              invalidate();
            }}
          />
        </label>
        <p className="fine-print">
          Dates entered here use your device timezone. Membership dates must fit
          the selected academic year.
        </p>
        <p className="fine-print">
          Required header: username,email,first_name,last_name,registration.
          Leave last_name blank when needed. Use UTF-8 CSV; never include
          passwords.
        </p>
        <label className="field">
          CSV file
          <input
            aria-label="CSV file"
            type="file"
            accept=".csv,text/csv"
            onChange={async (e) => {
              const file = e.target.files?.[0];
              invalidate();
              if (!file) return;
              if (file.size > 250000) {
                setMessage("Choose a CSV smaller than 250 KB.");
                return;
              }
              setBusy(true);
              try {
                const content = await file.text();
                setCsv(content);
                invalidate();
              } catch {
                setMessage("This file could not be read.");
              } finally {
                setBusy(false);
              }
            }}
          />
        </label>
        <label className="field">
          CSV content
          <textarea
            aria-label="CSV content"
            value={csv}
            rows={7}
            maxLength={250000}
            spellCheck={false}
            onChange={(e) => {
              setCsv(e.target.value);
              invalidate();
            }}
            placeholder={
              "username,email,first_name,last_name,registration\nalex.lee,alex@example.edu,Alex,Lee,CSIM-2027-001"
            }
          />
        </label>
        <button
          className="button"
          disabled={!batch || !cohort || !csv.trim()}
          onClick={async () => {
            setBusy(true);
            setMessage("");
            try {
              setPreview(
                await api("onboarding/preview", importPreviewSchema, {
                  csv,
                  batch,
                  cohort,
                  ...(starts ? { starts: new Date(starts).toISOString() } : {}),
                }),
              );
            } catch (e) {
              setMessage(errorMessage(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          Preview student import
        </button>
        {message && (
          <p className="notice" role="status">
            {message}
          </p>
        )}
        {preview && (
          <div className="section-spaced">
            <h3>
              {preview.rows.length} parsed rows · {preview.errors.length} errors
            </h3>
            <p>
              No accounts are created by preview. Fix all errors and preview
              again. Valid previews expire after 30 minutes.
            </p>
            {preview.errors.length > 0 && (
              <div role="alert" className="error">
                <ul>
                  {preview.errors.map((e, i) => (
                    <li key={i}>
                      Row {e.row}, {e.field}: {e.message}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <div
              className="table-wrap"
              role="region"
              aria-label="CSV preview rows"
              tabIndex={0}
            >
              <table>
                <thead>
                  <tr>
                    <th>Row</th>
                    <th>Student</th>
                    <th>Username</th>
                    <th>Email</th>
                    <th>Registration</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.rows.map((r) => (
                    <tr key={r.row}>
                      <td>{r.row}</td>
                      <td>
                        {r.first_name} {r.last_name}
                      </td>
                      <td>{r.username}</td>
                      <td>{r.email}</td>
                      <td>{r.registration}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {preview.id && !preview.errors.length && (
              <>
                <label className="field">
                  Reason for import
                  <input
                    aria-label="Reason for import"
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    maxLength={500}
                  />
                </label>
                <button
                  className="button primary"
                  disabled={!reason.trim() || preview.confirmed}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const result = await api(
                        "onboarding/confirm",
                        z.object({ count: z.number(), confirmed: z.boolean() }),
                        { operation_id: preview.id, reason },
                      );
                      setPreview({ ...preview, confirmed: result.confirmed });
                      await changed();
                      setMessage(
                        `${result.count} accounts created. Invitations queued; no passwords are exposed.`,
                      );
                    } catch (e) {
                      setMessage(errorMessage(e));
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  {preview.confirmed
                    ? "Import completed"
                    : "Create accounts and queue invitations"}
                </button>
              </>
            )}
          </div>
        )}
      </fieldset>
      <h3 className="section-spaced">Your recent import previews</h3>
      <div
        className="panel table-wrap"
        role="region"
        aria-label="Recent import previews"
        tabIndex={0}
      >
        <table>
          <thead>
            <tr>
              <th>Created</th>
              <th>Status</th>
              <th>Accounts created</th>
            </tr>
          </thead>
          <tbody>
            {records.imports.map((i) => (
              <tr key={i.id}>
                <td>{new Date(i.created).toLocaleString()}</td>
                <td>{i.confirmed ? "Completed" : "Preview only"}</td>
                <td>{i.count}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
function StaffAccounts({
  records,
  changed,
}: {
  records: z.infer<typeof onboardingSchema>;
  changed: () => Promise<void>;
}) {
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [reason, setReason] = useState("");
  const [operation, setOperation] = useState(() => crypto.randomUUID());
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [statusReason, setStatusReason] = useState("");
  const [status, setStatus] = useState<{ id: number; active: boolean } | null>(
    null,
  );
  function edited() {
    setOperation(crypto.randomUUID());
    setMessage("");
  }
  return (
    <section>
      <h2>Create a staff account</h2>
      <p>
        Staff use the same portal account system. This form does not create
        Django administrators or assign permission bundles.
      </p>
      <form
        className="panel editor"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await api("onboarding/staff", z.object({ id: z.number() }), {
              operation_id: operation,
              username,
              email,
              first_name: first,
              last_name: last,
              reason,
            });
            await changed();
            setMessage(
              "Staff account created. Invitation queued. Assign responsibilities separately in Permissions.",
            );
            setFirst("");
            setLast("");
            setUsername("");
            setEmail("");
            setReason("");
            setOperation(crypto.randomUUID());
          } catch (e) {
            setMessage(errorMessage(e));
          } finally {
            setBusy(false);
          }
        }}
      >
        <label className="field">
          First name
          <input
            required
            aria-label="Staff first name"
            value={first}
            maxLength={150}
            onChange={(e) => {
              setFirst(e.target.value);
              edited();
            }}
          />
        </label>
        <label className="field">
          Last name
          <input
            aria-label="Staff last name"
            value={last}
            maxLength={150}
            onChange={(e) => {
              setLast(e.target.value);
              edited();
            }}
          />
        </label>
        <label className="field">
          Username
          <input
            required
            aria-label="Staff username"
            value={username}
            maxLength={150}
            onChange={(e) => {
              setUsername(e.target.value);
              edited();
            }}
          />
        </label>
        <label className="field">
          College email
          <input
            required
            type="email"
            aria-label="Staff email"
            value={email}
            onChange={(e) => {
              setEmail(e.target.value);
              edited();
            }}
          />
        </label>
        <label className="field">
          Reason
          <input
            required
            aria-label="Staff creation reason"
            maxLength={500}
            value={reason}
            onChange={(e) => {
              setReason(e.target.value);
              edited();
            }}
          />
        </label>
        <button className="button primary" disabled={busy || !reason.trim()}>
          Create staff account
        </button>
      </form>
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      <div
        className="panel table-wrap section-spaced"
        role="region"
        aria-label="Staff accounts"
        tabIndex={0}
      >
        <table>
          <thead>
            <tr>
              <th>Staff account</th>
              <th>Status</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {records.staff.map((s) => (
              <tr key={s.id}>
                <td>
                  <strong>{s.name}</strong>
                  <small>
                    {s.username} · {s.email}
                  </small>
                </td>
                <td>{s.active ? "Active" : "Inactive"}</td>
                <td>
                  {s.protected ? (
                    "Protected account"
                  ) : (
                    <button
                      className="button compact"
                      disabled={busy}
                      onClick={() => {
                        setStatus({ id: s.id, active: !s.active });
                        setStatusReason("");
                      }}
                    >
                      {s.active
                        ? "Deactivate staff account"
                        : "Reactivate staff account"}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {status && (
        <form
          className="panel editor"
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            try {
              await api("onboarding/staff-status", okSchema, {
                user_id: status.id,
                active: status.active,
                reason: statusReason,
              });
              await changed();
              setStatus(null);
              setMessage(
                "Account status updated. Permission assignments and history are retained.",
              );
            } catch (e) {
              setMessage(errorMessage(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          <h3>
            {status.active
              ? "Reactivate this account?"
              : "Deactivate this account?"}
          </h3>
          <label className="field">
            Reason
            <input
              required
              aria-label="Staff status reason"
              maxLength={500}
              value={statusReason}
              onChange={(e) => setStatusReason(e.target.value)}
            />
          </label>
          <button
            className="button primary"
            disabled={busy || !statusReason.trim()}
          >
            Confirm staff status
          </button>
          <button
            type="button"
            className="button"
            onClick={() => setStatus(null)}
          >
            Cancel
          </button>
        </form>
      )}
    </section>
  );
}
function Invitations({
  records,
  changed,
}: {
  records: z.infer<typeof onboardingSchema>;
  changed: () => Promise<void>;
}) {
  const [target, setTarget] = useState<{ user: number; id: string } | null>(
    null,
  );
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  return (
    <section>
      <h2>Invitation delivery</h2>
      <p>
        Queued messages require the account-mail worker. Accepted by transport
        does not prove inbox arrival. Links are never displayed here. Students
        and staff can request a new link through Forgot password.
      </p>
      <button
        className="button"
        onClick={() => void changed().catch((e) => setMessage(errorMessage(e)))}
      >
        Refresh invitations
      </button>
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      <div
        className="panel table-wrap section-spaced"
        role="region"
        aria-label="Invitations"
        tabIndex={0}
      >
        <table>
          <thead>
            <tr>
              <th>Account</th>
              <th>Delivery</th>
              <th>Activation</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {records.invitations.map((i) => (
              <tr key={i.id}>
                <td>
                  {i.username}
                  <small>{i.email}</small>
                </td>
                <td>
                  {i.status === "sent" ? "Accepted by transport" : i.status}
                  <small>
                    Requested {new Date(i.created).toLocaleString()}
                  </small>
                  <small>
                    {i.attempts} attempts · {i.error || "No recorded error"}
                  </small>
                </td>
                <td>
                  {i.pending
                    ? "Awaiting password setup"
                    : "Activated or inactive"}
                </td>
                <td>
                  <button
                    className="button compact"
                    disabled={!i.pending || busy}
                    onClick={() => {
                      setTarget({ user: i.user_id, id: crypto.randomUUID() });
                      setReason("");
                    }}
                  >
                    Send new invitation
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!records.invitations.length && <p>No invitations have been queued.</p>}
      {target && (
        <form
          className="panel editor"
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            try {
              await api("onboarding/invite", z.object({ id: z.string() }), {
                operation_id: target.id,
                user_id: target.user,
                reason,
              });
              setTarget(null);
              await changed();
              setMessage("New invitation queued. Delivery limits apply.");
            } catch (e) {
              setMessage(errorMessage(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          <label className="field">
            Reason for new invitation
            <input
              aria-label="Invitation reason"
              required
              maxLength={500}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <button className="button primary" disabled={busy || !reason.trim()}>
            Queue new invitation
          </button>
          <button
            type="button"
            className="button"
            onClick={() => setTarget(null)}
          >
            Cancel
          </button>
        </form>
      )}
    </section>
  );
}
