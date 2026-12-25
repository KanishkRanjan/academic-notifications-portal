"use client";
import { useEffect, useState } from "react";
import { z } from "zod";
import { api, capital, okSchema } from "../lib/api";
import { errorMessage, type AcademicData } from "../lib/academic";
import { onboardingSchema } from "../lib/onboarding";
import { usePortalTab } from "../lib/portal-location";
import { LoadError, SectionTabs, usePage } from "./interaction";
import { groupedOptions, Picker, singleValue } from "./picker";
import { StudentGroupSetup } from "./student-groups";
import { moment } from "../lib/reports";
import { reread } from "../lib/reread";
const tabSchema = z.enum(["groups", "staff", "invitations"]);
export function AccountOnboarding({
  data,
  changed,
}: {
  data: AcademicData;
  changed: () => Promise<void>;
}) {
  const [tab, setTab] = usePortalTab("onboarding", tabSchema.options, "groups");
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
          { id: "groups", label: "Groups & roster" },
          { id: "staff", label: "Staff accounts" },
          { id: "invitations", label: "Invitations" },
        ]}
        selected={tab}
        onSelect={setTab}
      >
        {tab === "groups" ? (
          <StudentGroupSetup data={data} changed={changed} />
        ) : message ? (
          <LoadError message={message} retry={() => void load()} />
        ) : !records ? (
          <p role="status">Loading onboarding…</p>
        ) : tab === "staff" ? (
          <StaffAccounts records={records} changed={refresh} />
        ) : (
          <Invitations records={records} changed={refresh} />
        )}
      </SectionTabs>
    </section>
  );
}
const domainsSchema = z.object({
  student_domains: z.array(z.string()),
  management_domains: z.array(z.string()),
});

export function AccountAccess({
  data,
  canConfigure,
  canRecover,
}: {
  data: AcademicData;
  canConfigure: boolean;
  canRecover: boolean;
}) {
  return (
    <div className="stack">
      {canConfigure && <AllowedDomains />}
      {canRecover && <StudentRecovery data={data} />}
    </div>
  );
}

function AllowedDomains() {
  const [studentDomains, setStudentDomains] = useState("");
  const [managementDomains, setManagementDomains] = useState("");
  const [reason, setReason] = useState("");
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  function update(value: z.infer<typeof domainsSchema>) {
    setStudentDomains(value.student_domains.join("\n"));
    setManagementDomains(value.management_domains.join("\n"));
  }
  async function load() {
    setError("");
    try {
      update(await api("account-domains", domainsSchema));
      setReady(true);
    } catch (err) {
      setError(errorMessage(err));
    }
  }
  useEffect(() => {
    void load();
  }, []);
  return (
    <form
      className="panel editor"
      onSubmit={async (event) => {
        event.preventDefault();
        if (busy || !ready) return;
        setBusy(true);
        setError("");
        setMessage("");
        try {
          const list = (text: string) =>
            text
              .split(/[,\n]/)
              .map((entry) => entry.trim())
              .filter(Boolean);
          update(
            await api("account-domains", domainsSchema, {
              student_domains: list(studentDomains),
              management_domains: list(managementDomains),
              reason,
            }),
          );
          setReason("");
          setMessage("Account domains updated.");
        } catch (err) {
          setError(errorMessage(err));
        } finally {
          setBusy(false);
        }
      }}
    >
      <h2>Allowed email domains</h2>
      {!ready && error ? (
        <LoadError message={error} retry={() => void load()} />
      ) : null}
      {ready && (
        <>
          <p>
            Removing a domain signs out everyone with an address on it. They
            cannot sign in again until it is back.
          </p>
          <label className="field">
            Student domains, one per line
            <textarea
              value={studentDomains}
              required
              onChange={(event) => setStudentDomains(event.target.value)}
            />
          </label>
          <label className="field">
            Management domains, one per line
            <textarea
              value={managementDomains}
              required
              onChange={(event) => setManagementDomains(event.target.value)}
            />
          </label>
          <label className="field">
            Reason for change
            <input
              value={reason}
              required
              maxLength={500}
              onChange={(event) => setReason(event.target.value)}
            />
          </label>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          {message && (
            <p className="notice" role="status">
              {message}
            </p>
          )}
          <button className="button primary" disabled={busy}>
            Save domains
          </button>
        </>
      )}
    </form>
  );
}

function StudentRecovery({ data }: { data: AcademicData }) {
  const [user, setUser] = useState(0);
  const [email, setEmail] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  async function submit(cancel: boolean) {
    if (!user || busy || !reason.trim()) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api(
        cancel ? "student-recovery/cancel" : "student-recovery",
        okSchema,
        {
          user_id: user,
          reason,
          ...(!cancel && email ? { email } : {}),
        },
      );
      setMessage(
        cancel
          ? "Recovery access cancelled."
          : "A one-time recovery link has been queued.",
      );
      setReason("");
      setEmail("");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      className="panel editor"
      onSubmit={(event) => {
        event.preventDefault();
        void submit(false);
      }}
    >
      <h2>Recover a student’s Google sign-in</h2>
      <p>
        Verify the student with college records before sending a recovery link.
        The link expires after 30 minutes.
      </p>
      <Picker
        label="Student"
        nodes={groupedOptions(
          data.students
            .filter((student) => student.active)
            .map((student) => ({
              id: student.user_id,
              label: `${student.name} · ${student.registration}`,
            })),
        )}
        selected={singleValue(user)}
        onChange={([id]) => {
          setUser(Number(id));
          setEmail("");
          setMessage("");
          setError("");
        }}
      />
      <label className="field">
        Verified replacement college email (optional)
        <input
          type="email"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
      </label>
      <label className="field">
        Reason for recovery or cancellation
        <input
          required
          maxLength={500}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
      </label>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      <div className="meeting-actions">
        <button className="button primary" disabled={busy || !user}>
          Send recovery link
        </button>
        <button
          type="button"
          className="button"
          disabled={busy || !user || !reason.trim()}
          onClick={() => void submit(true)}
        >
          Cancel active recovery
        </button>
      </div>
    </form>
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
      <p className="muted small">
        A new account has no permissions. Give it a role in Permissions.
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
            await reread(changed);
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
        className="table-wrap section-spaced"
        role="region"
        aria-label="Staff accounts"
        tabIndex={0}
      >
        <table className="stacked-table">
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
                    {[s.username, s.email].filter(Boolean).join(" · ")}
                  </small>
                </td>
                <td data-label="Status">
                  <span className={`badge ${s.active ? "green" : ""}`}>
                    {s.active ? "Active" : "Inactive"}
                  </span>
                </td>
                <td>
                  {s.protected ? (
                    "Protected account"
                  ) : (
                    <button
                      className="button"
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
              await reread(changed);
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
  const page = usePage(records.invitations);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  return (
    <section>
      <h2>Invitation delivery</h2>
      <p className="muted small">
        “Sent” means that the mail service accepted the email, not that it
        arrived. For safety, links are never shown here. Anyone can ask for a
        new link with Forgot password.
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
        className="table-wrap section-spaced"
        role="region"
        aria-label="Invitations"
        tabIndex={0}
      >
        <table className="stacked-table">
          <thead>
            <tr>
              <th>Account</th>
              <th>Delivery</th>
              <th>Activation</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {page.rows.map((i) => (
              <tr key={i.id}>
                <td>
                  {i.username}
                  <small>{i.email}</small>
                </td>
                <td data-label="Delivery">
                  {i.status === "sent"
                    ? "Sent to the mail service"
                    : capital(i.status)}
                  <small>Requested {moment(i.created)}</small>
                  <small>
                    {i.attempts} {i.attempts === 1 ? "attempt" : "attempts"} ·{" "}
                    {i.error || "No problem recorded"}
                  </small>
                </td>
                <td data-label="Activation">
                  {i.pending
                    ? "Awaiting password setup"
                    : "Activated or inactive"}
                </td>
                <td>
                  <button
                    className="button"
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
      {page.more}
      {!records.invitations.length && (
        <p className="empty">No invitations yet.</p>
      )}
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
              await reread(changed);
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
