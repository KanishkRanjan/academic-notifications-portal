"use client";
import { useEffect, useState } from "react";
import { z } from "zod";
import { BookOpen, CalendarDays, Check, Plus, Users } from "lucide-react";
import { api, contentAllowed, type Session } from "../lib/api";
import {
  academicSchema,
  type AcademicData,
  type WorkspaceStart,
  errorMessage,
} from "../lib/academic";
import { LoadError, SectionTabs } from "./interaction";
import { AccountOnboarding } from "./onboarding";
import { RosterManager, BatchSelect } from "./roster";

const tabSchema = z.enum(["students", "structure", "transfers", "onboarding"]);
export function AcademicAdmin({
  session,
  changed,
  compose,
}: {
  session: Session;
  changed: () => Promise<void>;
  compose: (start: WorkspaceStart) => void;
}) {
  const can = (permission: string) =>
    session.areas.some((a) => a.permissions.includes(permission));
  const tabs = (
    [
      {
        id: "onboarding",
        label: "Onboarding",
        allowed: can("accounts.provision"),
      },
      {
        id: "students",
        label: "Students & accounts",
        allowed: can("accounts.provision"),
      },
      {
        id: "structure",
        label: "Years, batches & subjects",
        allowed: can("academic.manage"),
      },
      {
        id: "transfers",
        label: "Transfers & promotions",
        allowed: can("roster.manage"),
      },
    ] satisfies {
      id: z.infer<typeof tabSchema>;
      label: string;
      allowed: boolean;
    }[]
  ).filter((item) => item.allowed);
  const [tab, setTab] = useState<z.infer<typeof tabSchema>>(
    can("accounts.provision")
      ? "students"
      : can("academic.manage")
        ? "structure"
        : "transfers",
  );
  const [data, setData] = useState<AcademicData | null>(null);
  const [error, setError] = useState("");
  async function refresh() {
    setData(await api("academic", academicSchema));
    await changed();
  }
  async function load() {
    setError("");
    try {
      setData(await api("academic", academicSchema));
    } catch (err) {
      setError(errorMessage(err));
    }
  }
  useEffect(() => {
    void load();
  }, []);
  const current = tabs.find((item) => item.id === tab)?.id ?? tabs[0]?.id;
  return (
    <section>
      <div className="page-heading">
        <div>
          <div className="eyebrow">ACADEMIC ADMINISTRATION</div>
          <h1>A clear structure for every student.</h1>
          <p>
            One degree. Separate cohorts, study years, batches and teaching
            periods.
          </p>
        </div>
      </div>
      {current && (
        <SectionTabs
          label="Academic administration"
          items={tabs}
          selected={current}
          onSelect={setTab}
        >
          {error ? (
            <LoadError message={error} retry={() => void load()} />
          ) : !data ? (
            <div className="loading" role="status">
              Loading academic records…
            </div>
          ) : current === "onboarding" ? (
            <AccountOnboarding data={data} changed={refresh} />
          ) : current === "students" ? (
            <StudentAccounts data={data} changed={refresh} />
          ) : current === "structure" ? (
            <AcademicStructure
              data={data}
              session={session}
              changed={refresh}
              compose={compose}
            />
          ) : (
            <RosterManager data={data} changed={refresh} />
          )}
        </SectionTabs>
      )}
    </section>
  );
}

const setupSchema = z.enum([
  "periods",
  "years",
  "batches",
  "subjects",
  "offerings",
]);
function AcademicStructure({
  data,
  session,
  changed,
  compose,
}: {
  data: AcademicData;
  session: Session;
  changed: () => Promise<void>;
  compose: (start: WorkspaceStart) => void;
}) {
  const [kind, setKind] = useState<z.infer<typeof setupSchema>>("batches");
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [starts, setStarts] = useState("");
  const [ends, setEnds] = useState("");
  const [year, setYear] = useState(0);
  const [period, setPeriod] = useState(0);
  const [subject, setSubject] = useState(0);
  const [selected, setSelected] = useState<number[]>([]);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const labels = {
    periods: "Academic period",
    years: "Study year",
    batches: "Batch",
    subjects: "Subject",
    offerings: "Subject offering",
  };
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMessage("");
    try {
      let payload;
      switch (kind) {
        case "periods":
          payload = { name, starts, ends };
          break;
        case "years":
          payload = { number: year };
          break;
        case "batches":
          payload = { name, year, period };
          break;
        case "subjects":
          payload = { name, code };
          break;
        case "offerings":
          payload = { subject, period, batches: selected };
          break;
        default: {
          const exhaustive: never = kind;
          throw new Error(String(exhaustive));
        }
      }
      await api(`academic/${kind}`, z.object({ id: z.number() }), payload);
      await changed();
      setName("");
      setCode("");
      setSelected([]);
      setMessage(
        `${labels[kind]} created. Publishing areas and subject enrolments are maintained automatically.`,
      );
    } catch (e) {
      setMessage(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  function classCard(batch: AcademicData["batches"][number]) {
    const areaId = batch.areas.find(
      (a) => a.category__name === "Timetable",
    )?.id;
    const area = session.areas.find((a) => a.id === areaId);
    if (area && contentAllowed(area, "write", "timetable"))
      compose({ type: "targeted", kind: "timetable", areaId: area.id });
    else
      setMessage(
        "Enable publishing and check your timetable posting permission for this batch.",
      );
  }
  return (
    <>
      <div className="academic-summary">
        <div className="panel">
          <CalendarDays />
          <strong>{data.periods.length}</strong>
          <span>Academic periods</span>
        </div>
        <div className="panel">
          <Users />
          <strong>{data.batches.length}</strong>
          <span>Year-specific batches</span>
        </div>
        <div className="panel">
          <BookOpen />
          <strong>{data.offerings.length}</strong>
          <span>Subject offerings</span>
        </div>
      </div>
      <div className="panel editor">
        <div className="section-heading">
          <div>
            <h2>Set up your academic structure</h2>
            <p className="muted small">
              New records preserve previous periods and student history.
            </p>
          </div>
        </div>
        <label className="field">
          What would you like to create?
          <select
            value={kind}
            onChange={(e) => {
              setKind(setupSchema.parse(e.target.value));
              setMessage("");
            }}
          >
            {Object.entries(labels)
              .filter(([key]) => key !== "years" || data.years.length < 4)
              .map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
          </select>
        </label>
        <form onSubmit={save}>
          {["periods", "batches", "subjects"].includes(kind) && (
            <label className="field">
              {labels[kind]} name
              <input
                required
                value={name}
                maxLength={
                  kind === "batches" ? 40 : kind === "periods" ? 80 : 100
                }
                onChange={(e) => setName(e.target.value)}
              />
            </label>
          )}
          {kind === "subjects" && (
            <label className="field">
              Subject code
              <input
                required
                value={code}
                maxLength={30}
                onChange={(e) => setCode(e.target.value)}
                placeholder="e.g. CS201"
              />
            </label>
          )}
          {kind === "periods" && (
            <div className="two-columns">
              <label className="field">
                Starts on
                <input
                  type="date"
                  required
                  value={starts}
                  onChange={(e) => setStarts(e.target.value)}
                  onInput={(e) => setStarts(e.currentTarget.value)}
                />
              </label>
              <label className="field">
                Ends on
                <input
                  type="date"
                  required
                  value={ends}
                  onChange={(e) => setEnds(e.target.value)}
                  onInput={(e) => setEnds(e.currentTarget.value)}
                />
              </label>
            </div>
          )}
          {["years", "batches"].includes(kind) && (
            <label className="field">
              Study year
              <select
                value={year}
                onChange={(e) => setYear(Number(e.target.value))}
              >
                <option value={0}>Choose a year</option>
                {(kind === "years"
                  ? [1, 2, 3, 4].filter(
                      (n) => !data.years.some((y) => y.number === n),
                    )
                  : data.years.map((y) => y.id)
                ).map((n) => (
                  <option key={n} value={n}>
                    {kind === "years"
                      ? `Year ${n}`
                      : `Year ${data.years.find((y) => y.id === n)?.number}`}
                  </option>
                ))}
              </select>
            </label>
          )}
          {["batches", "offerings"].includes(kind) && (
            <label className="field">
              Academic period
              <select
                value={period}
                onChange={(e) => {
                  setPeriod(Number(e.target.value));
                  setSelected([]);
                }}
              >
                <option value={0}>Choose a period</option>
                {data.periods.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          {kind === "offerings" && (
            <>
              <label className="field">
                Subject
                <select
                  value={subject}
                  onChange={(e) => setSubject(Number(e.target.value))}
                >
                  <option value={0}>Choose a subject</option>
                  {data.subjects.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.code} · {s.name}
                    </option>
                  ))}
                </select>
              </label>
              <fieldset className="batch-picker">
                <legend>Offer to these batches</legend>
                {data.batches
                  .filter((b) => b.period === period)
                  .map((b) => (
                    <label className="choice" key={b.id}>
                      <input
                        type="checkbox"
                        checked={selected.includes(b.id)}
                        onChange={(e) =>
                          setSelected((v) =>
                            e.target.checked
                              ? [...v, b.id]
                              : v.filter((id) => id !== b.id),
                          )
                        }
                      />
                      {b.label}
                    </label>
                  ))}
                {!period && (
                  <p className="muted small">
                    Choose a period to see its batches.
                  </p>
                )}
              </fieldset>
            </>
          )}
          <button className="button primary" disabled={busy}>
            <Plus size={16} />
            {busy ? "Creating…" : `Create ${labels[kind].toLowerCase()}`}
          </button>
        </form>
      </div>
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      <div
        className="panel table-wrap section-spaced"
        role="region"
        aria-label="Batches and publishing"
        tabIndex={0}
      >
        <h2>Batches & publishing</h2>
        <p className="muted small">
          Publish a timetable or update to a specific year and batch.
        </p>
        <table>
          <thead>
            <tr>
              <th>Batch</th>
              <th>Publishing</th>
              <th>Class card</th>
            </tr>
          </thead>
          <tbody>
            {data.batches.map((b) => (
              <tr key={b.id}>
                <td>
                  <strong>{b.label}</strong>
                </td>
                <td>
                  {b.area_count ? (
                    <span className="badge green">
                      <Check size={13} />
                      Ready
                    </span>
                  ) : (
                    <button
                      className="button compact"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          await api(
                            "academic/batch-areas",
                            z.object({ id: z.number() }),
                            { batch: b.id },
                          );
                          await changed();
                          setMessage("Publishing areas enabled.");
                        } catch (e) {
                          setMessage(errorMessage(e));
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      Enable publishing
                    </button>
                  )}
                </td>
                <td>
                  <button
                    className="text-button"
                    disabled={!b.area_count}
                    onClick={() => classCard(b)}
                  >
                    Create class card
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!data.batches.length && (
          <div className="empty">
            Create an academic period, then add its batches.
          </div>
        )}
      </div>
      <div
        className="panel table-wrap section-spaced"
        role="region"
        aria-label="Subject offerings"
        tabIndex={0}
      >
        <h2>Subject offerings</h2>
        <table>
          <thead>
            <tr>
              <th>Subject</th>
              <th>Period</th>
              <th>Batches</th>
              <th>Enrolled</th>
            </tr>
          </thead>
          <tbody>
            {data.offerings.map((o) => (
              <tr key={o.id}>
                <td>
                  <strong>
                    {data.subjects.find((s) => s.id === o.subject)?.code}
                  </strong>
                  {data.subjects.find((s) => s.id === o.subject)?.name}
                </td>
                <td>{data.periods.find((p) => p.id === o.period)?.name}</td>
                <td>
                  {o.batches
                    .map((id) => data.batches.find((b) => b.id === id)?.label)
                    .join(", ")}
                </td>
                <td>{o.enrolled}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!data.offerings.length && (
          <div className="empty">
            Add a subject, then offer it to one or more batches.
          </div>
        )}
      </div>
    </>
  );
}

function StudentAccounts({
  data,
  changed,
}: {
  data: AcademicData;
  changed: () => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [cohortName, setCohortName] = useState("");
  const [cohort, setCohort] = useState(0);
  const [batch, setBatch] = useState(0);
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [registration, setRegistration] = useState("");
  const [password, setPassword] = useState("");
  const [starts, setStarts] = useState("");
  const [query, setQuery] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const students = data.students.filter((s) =>
    (s.name + " " + s.registration + " " + s.username + " " + s.batch)
      .toLowerCase()
      .includes(query.toLowerCase()),
  );
  return (
    <>
      <div className="section-heading">
        <div>
          <h2>Student accounts</h2>
          <p className="muted small">
            The admission cohort stays with the student when their year or batch
            changes.
          </p>
        </div>
        <button className="button primary" onClick={() => setOpen((v) => !v)}>
          <Plus size={16} />
          Add student
        </button>
      </div>
      {open && (
        <div className="two-columns">
          <form
            className="panel editor"
            onSubmit={async (e) => {
              e.preventDefault();
              setBusy(true);
              try {
                const payload = {
                  username,
                  email,
                  first_name: first,
                  last_name: last,
                  registration,
                  admission_cohort: cohort,
                  batch,
                  initial_password: password,
                  ...(starts ? { starts: new Date(starts).toISOString() } : {}),
                };
                await api(
                  "academic/students",
                  z.object({ id: z.number() }),
                  payload,
                );
                setPassword("");
                setUsername("");
                setEmail("");
                setFirst("");
                setLast("");
                setRegistration("");
                setOpen(false);
                await changed();
                setMessage(
                  "Student account created. A new password is required at first sign-in. Provide the initial credentials through your college’s secure process.",
                );
              } catch (e) {
                setMessage(errorMessage(e));
              } finally {
                setBusy(false);
              }
            }}
          >
            <h3>Create an account</h3>
            <div className="two-columns">
              <label className="field">
                First name
                <input
                  value={first}
                  onChange={(e) => setFirst(e.target.value)}
                  required
                  maxLength={150}
                />
              </label>
              <label className="field">
                Last name
                <input
                  value={last}
                  onChange={(e) => setLast(e.target.value)}
                  maxLength={150}
                />
              </label>
            </div>
            <label className="field">
              Registration number
              <input
                value={registration}
                onChange={(e) => setRegistration(e.target.value)}
                required
                maxLength={40}
              />
            </label>
            <label className="field">
              Username
              <input
                autoComplete="off"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
                maxLength={150}
              />
            </label>
            <label className="field">
              College email
              <input
                type="email"
                autoComplete="off"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </label>
            <label className="field">
              Admission cohort
              <select
                value={cohort}
                onChange={(e) => setCohort(Number(e.target.value))}
              >
                <option value={0}>Choose a cohort</option>
                {data.cohorts.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
            <BatchSelect data={data} value={batch} onChange={setBatch} />
            <label className="field">
              Membership starts, leave blank for now
              <input
                type="datetime-local"
                value={starts}
                onChange={(e) => setStarts(e.target.value)}
                onInput={(e) => setStarts(e.currentTarget.value)}
              />
            </label>
            <p className="fine-print">
              Times use your device timezone. Academic dates are checked in{" "}
              {data.time_zone}.
            </p>
            <label className="field">
              Initial password
              <input
                type="password"
                autoComplete="new-password"
                minLength={12}
                maxLength={128}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </label>
            <p className="fine-print">
              At least 12 characters. The student must replace it at first
              sign-in. No email is sent by this action.
            </p>
            <button className="button primary" disabled={busy}>
              {busy ? "Creating…" : "Create student account"}
            </button>
          </form>
          <form
            className="panel editor fit-content"
            onSubmit={async (e) => {
              e.preventDefault();
              setBusy(true);
              try {
                await api("academic/cohorts", z.object({ id: z.number() }), {
                  name: cohortName,
                });
                setCohortName("");
                await changed();
                setMessage("Admission cohort created.");
              } catch (e) {
                setMessage(errorMessage(e));
              } finally {
                setBusy(false);
              }
            }}
          >
            <h3>Add an admission cohort</h3>
            <p className="muted small">
              For example, the 2026 intake. This is separate from the student’s
              current study year.
            </p>
            <label className="field">
              Cohort name
              <input
                required
                value={cohortName}
                onChange={(e) => setCohortName(e.target.value)}
                maxLength={40}
              />
            </label>
            <button className="button" disabled={busy}>
              Create cohort
            </button>
          </form>
        </div>
      )}
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      <label className="search-box academic-search">
        <Users size={18} />
        <input
          aria-label="Search students"
          placeholder="Search students, registration or batch…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </label>
      <div
        className="panel table-wrap"
        role="region"
        aria-label="Student accounts"
        tabIndex={0}
      >
        <table>
          <thead>
            <tr>
              <th>Student</th>
              <th>Cohort</th>
              <th>Current batch</th>
              <th>Account</th>
            </tr>
          </thead>
          <tbody>
            {students.map((s) => (
              <tr key={s.id}>
                <td>
                  <strong>{s.name}</strong>
                  <small>
                    {s.registration} · {s.username}
                  </small>
                  <small>{s.email}</small>
                </td>
                <td>{s.cohort}</td>
                <td>
                  {s.batch ?? "No current membership"}
                  <small>{s.status}</small>
                  <details className="membership-history">
                    <summary>Membership history</summary>
                    <ol>
                      {s.history.map((m) => (
                        <li key={m.id}>
                          <strong>{m.batch}</strong>
                          <span className="badge purple">
                            {m.cancelled_at
                              ? "Cancelled"
                              : new Date(m.starts) > new Date()
                                ? "Scheduled"
                                : m.ends && new Date(m.ends) <= new Date()
                                  ? "Previous"
                                  : "Current"}{" "}
                            · {m.status}
                          </span>
                          <small>
                            {m.cancelled_at ? (
                              `Planned for ${new Date(m.starts).toLocaleString()}; cancelled ${new Date(m.cancelled_at).toLocaleString()}`
                            ) : (
                              <>
                                {new Date(m.starts).toLocaleString()} to{" "}
                                {m.ends
                                  ? new Date(m.ends).toLocaleString()
                                  : "ongoing"}
                              </>
                            )}
                          </small>
                          {m.correction_reason && (
                            <small>Reason: {m.correction_reason}</small>
                          )}
                        </li>
                      ))}
                    </ol>
                  </details>
                </td>
                <td>
                  <span className={`badge ${s.active ? "green" : "purple"}`}>
                    {s.active ? "Active" : "Inactive"}
                  </span>
                  <button
                    className="text-button account-status"
                    disabled={busy}
                    onClick={async () => {
                      setBusy(true);
                      try {
                        await api(
                          "academic/student-status",
                          z.object({ id: z.number() }),
                          {
                            student: s.id,
                            active: !s.active,
                            reason:
                              "Account status changed in academic administration",
                          },
                        );
                        await changed();
                        setMessage(
                          "Account status updated. Historical records were preserved.",
                        );
                      } catch (e) {
                        setMessage(errorMessage(e));
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    {s.active ? "Deactivate" : "Reactivate"}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!students.length && (
          <div className="empty">
            {data.students.length
              ? "No matching students."
              : "Add your first student account."}
          </div>
        )}
      </div>
    </>
  );
}
