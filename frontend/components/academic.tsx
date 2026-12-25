"use client";
import { useEffect, useId, useState } from "react";
import { z } from "zod";
import { BookOpen, CalendarDays, Check, Plus, Users } from "lucide-react";
import { api, capital, contentAllowed, type Session } from "../lib/api";
import {
  academicSchema,
  type AcademicData,
  errorMessage,
} from "../lib/academic";
import { collegeMoment } from "../lib/documents";
import { updatePortalLocation, usePortalTab } from "../lib/portal-location";
import {
  Dialog,
  FormDialog,
  LoadError,
  SectionTabs,
  PageHeading,
  usePage,
} from "./interaction";
import { AccountOnboarding, AccountAccess } from "./onboarding";
import { BatchesPage } from "./batches";
import { CollegeCalendar } from "./college-calendar";
import { academicOptions, groupedOptions, Picker, singleValue } from "./picker";

import { MinorAllocations } from "./student-groups";
import { CalendarPanel, DocumentImports } from "./document-import";
import { addTimetablePath } from "./timetables";
import { moment } from "../lib/reports";

const tabSchema = z.enum([
  "students",
  "structure",
  "calendar",
  "batches",
  "onboarding",
  "minors",
  "accounts",
  "documents",
]);
export function AcademicAdmin({
  session,
  changed,
}: {
  session: Session;
  changed: () => Promise<void>;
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
        id: "minors",
        label: "Minor allocations",
        allowed: can("accounts.provision"),
      },
      {
        id: "accounts",
        label: "Account access",
        allowed: can("accounts.recover") || can("accounts.domains"),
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
        id: "calendar",
        label: "College calendar",
        allowed: can("academic.manage"),
      },
      {
        id: "batches",
        label: "Batches",
        allowed: can("roster.manage") || can("academic.manage"),
      },
      {
        id: "documents",
        label: can("documents.import")
          ? "Seating plans"
          : "Google Calendar sync",
        allowed: can("documents.import") || can("calendar.manage"),
      },
    ] satisfies {
      id: z.infer<typeof tabSchema>;
      label: string;
      allowed: boolean;
    }[]
  ).filter((item) => item.allowed);
  const [tab, setTab] = usePortalTab(
    "tab",
    tabSchema.options,
    can("accounts.provision")
      ? "students"
      : can("academic.manage")
        ? "structure"
        : can("roster.manage")
          ? "batches"
          : "documents",
  );
  const [data, setData] = useState<AcademicData | null>(null);
  const [error, setError] = useState("");
  const [old, setOld] = useState(false);
  /** Never fails: what was saved before it is saved, also when the newest records do not load. */
  async function refresh() {
    try {
      setData(await api("academic", academicSchema));
      await changed();
      setOld(false);
    } catch {
      setOld(true);
    }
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
  const periodKey = data?.current_period_id ?? "no-current-period";
  const current = tabs.find((item) => item.id === tab)?.id ?? tabs[0]?.id;
  return (
    <section>
      <PageHeading title="Academic administration" />
      {!current && (
        <p className="notice">
          You do not have access to academic administration. Ask an
          administrator for a role that includes it.
        </p>
      )}
      {old && (
        <p className="notice" role="alert">
          The newest records could not be loaded, so this page may show old
          ones.{" "}
          <button
            type="button"
            className="text-button"
            onClick={() => void refresh()}
          >
            Try again
          </button>
        </p>
      )}
      {current && (
        <SectionTabs
          label="Academic administration"
          items={tabs}
          selected={current}
          onSelect={(next) =>
            setTab(next, ["onboarding", "batches", "batch", "plan"])
          }
        >
          {current === "documents" ? (
            // Needs no academic records, so it works for staff who only import documents.
            can("documents.import") ? (
              <DocumentImports canCalendar={can("calendar.manage")} />
            ) : (
              <CalendarPanel />
            )
          ) : error ? (
            <LoadError message={error} retry={() => void load()} />
          ) : !data ? (
            <div className="loading" role="status">
              Loading academic records…
            </div>
          ) : current === "onboarding" ? (
            <AccountOnboarding key={periodKey} data={data} changed={refresh} />
          ) : current === "minors" ? (
            <MinorAllocations />
          ) : current === "accounts" ? (
            <AccountAccess
              data={data}
              canConfigure={can("accounts.domains")}
              canRecover={can("accounts.recover")}
            />
          ) : current === "students" ? (
            <StudentAccounts key={periodKey} data={data} changed={refresh} />
          ) : current === "structure" ? (
            <AcademicStructure
              key={periodKey}
              data={data}
              session={session}
              changed={refresh}
            />
          ) : current === "calendar" ? (
            <CollegeCalendar data={data} changed={refresh} />
          ) : (
            <BatchesPage
              data={data}
              canMove={can("roster.manage")}
              changed={refresh}
            />
          )}
        </SectionTabs>
      )}
    </section>
  );
}

const setupSchema = z.enum(["years", "subjects", "offerings"]);
function AcademicStructure({
  data,
  session,
  changed,
}: {
  data: AcademicData;
  session: Session;
  changed: () => Promise<void>;
}) {
  const [kind, setKind] = useState<z.infer<typeof setupSchema>>("subjects");
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [year, setYear] = useState(0);
  const period = data.current_period_id;
  const [historyPeriod, setHistoryPeriod] = useState<number | null>(null);
  const currentPeriod = data.periods.find((item) => item.id === period);
  const pastPeriods = data.periods.filter(
    (item) => item.ends < data.calendar_date,
  );
  const listingPeriod = historyPeriod ?? period;
  const batches = data.batches.filter(
    (batch) => batch.period === listingPeriod,
  );
  const offerings = data.offerings.filter(
    (offering) => offering.period === listingPeriod,
  );
  const needsPeriod = kind === "offerings";
  const [subject, setSubject] = useState(0);
  const [selected, setSelected] = useState<string[]>([]);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const labels = {
    years: "Study year",
    subjects: "Subject",
    offerings: "Subject offering",
  };
  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (needsPeriod && !period) return;
    setBusy(true);
    setMessage("");
    try {
      let payload;
      switch (kind) {
        case "years":
          payload = { number: year };
          break;
        case "subjects":
          payload = { name, code };
          break;
        case "offerings":
          payload = {
            subject,
            period,
            years: selected
              .filter((value) => value.startsWith("years:"))
              .map((value) => Number(value.split(":")[1])),
            batches: selected
              .filter((value) => value.startsWith("batches:"))
              .map((value) => Number(value.split(":")[1])),
            labs: selected
              .filter((value) => value.startsWith("labs:"))
              .map((value) => Number(value.split(":")[1])),
          };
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
  function addTimetable(batch: AcademicData["batches"][number]) {
    const areaId = batch.areas.find(
      (a) => a.category__name === "Timetable",
    )?.id;
    const area = session.areas.find((a) => a.id === areaId);
    if (area && contentAllowed(area, "write", "timetable"))
      updatePortalLocation(addTimetablePath(batch.id));
    else
      setMessage(
        "You cannot add a timetable for this batch. Enable publishing and check your timetable permission.",
      );
  }
  return (
    <>
      <div className="academic-summary">
        <div className="panel">
          <CalendarDays />
          <strong>{currentPeriod?.name ?? "None"}</strong>
          <span>Current academic period</span>
        </div>
        <div className="panel">
          <Users />
          <strong>
            {data.batches.filter((batch) => batch.period === period).length}
          </strong>
          <span>Year-specific batches</span>
        </div>
        <div className="panel">
          <BookOpen />
          <strong>
            {
              data.offerings.filter((offering) => offering.period === period)
                .length
            }
          </strong>
          <span>Subject offerings</span>
        </div>
      </div>
      <div className="editor">
        <div className="section-heading">
          <div>
            <h2>Set up your academic structure</h2>
            <p className="muted small">
              Subject offerings are added to the current academic period. Add
              batches on the Batches tab.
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
          {kind === "subjects" && (
            <label className="field">
              {labels[kind]} name
              <input
                required
                value={name}
                maxLength={100}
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
          {kind === "years" && (
            <label className="field">
              Study year
              <select
                value={year}
                onChange={(e) => setYear(Number(e.target.value))}
              >
                <option value={0}>Choose a year</option>
                {[1, 2, 3, 4]
                  .filter((n) => !data.years.some((y) => y.number === n))
                  .map((n) => (
                    <option key={n} value={n}>
                      Year {n}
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
              <Picker
                label="Offering audience"
                nodes={academicOptions(data, period, { audience: true })}
                selected={selected}
                onChange={setSelected}
                disabled={!period}
                multiple
              />
              {!!period && (
                <button
                  type="button"
                  className="text-button"
                  onClick={() =>
                    setSelected(data.years.map((year) => `years:${year.id}`))
                  }
                >
                  Select all study years
                </button>
              )}
            </>
          )}
          {needsPeriod && !period && (
            <p className="notice">
              Set up the current academic period in College calendar.
            </p>
          )}
          <button
            className="button primary"
            disabled={
              busy ||
              (needsPeriod && !period) ||
              (kind === "offerings" && (!selected.length || !subject))
            }
          >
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
      <div className="section-heading section-spaced">
        <h2>Batch and subject records</h2>
        {!!pastPeriods.length && (
          <label className="field">
            View records for
            <select
              value={historyPeriod ?? ""}
              onChange={(event) =>
                setHistoryPeriod(Number(event.target.value) || null)
              }
            >
              <option value="">
                Current period{currentPeriod ? ` · ${currentPeriod.name}` : ""}
              </option>
              {pastPeriods.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <div
        className="table-wrap section-spaced"
        role="region"
        aria-label="Batches and publishing"
        tabIndex={0}
      >
        <h3>Batches & publishing</h3>
        <p className="muted small">Add a timetable for a batch.</p>
        <table className="stacked-table">
          <thead>
            <tr>
              <th>Batch</th>
              <th>Publishing</th>
              <th>Timetable</th>
            </tr>
          </thead>
          <tbody>
            {batches.map((b) => (
              <tr key={b.id}>
                <td>
                  <strong>{b.label}</strong>
                </td>
                <td data-label="Publishing">
                  {b.area_count ? (
                    <span className="badge green">
                      <Check size={13} />
                      Ready
                    </span>
                  ) : historyPeriod ? (
                    "Unavailable"
                  ) : (
                    <button
                      className="button"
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
                <td data-label="Timetable">
                  {historyPeriod ? (
                    "—"
                  ) : (
                    <button
                      className="text-button"
                      disabled={!b.area_count}
                      onClick={() => addTimetable(b)}
                    >
                      Add timetable
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!batches.length && (
          <div className="empty">No batches in this period.</div>
        )}
      </div>
      <div
        className="table-wrap section-spaced"
        role="region"
        aria-label="Subject offerings"
        tabIndex={0}
      >
        <h3>Subject offerings</h3>
        <table className="stacked-table">
          <thead>
            <tr>
              <th>Subject</th>
              <th>Period</th>
              <th>Audience</th>
              {!historyPeriod && <th>Enrolled</th>}
            </tr>
          </thead>
          <tbody>
            {offerings.map((o) => (
              <tr key={o.id}>
                <td>
                  <strong>
                    {data.subjects.find((s) => s.id === o.subject)?.code}
                  </strong>
                  {data.subjects.find((s) => s.id === o.subject)?.name}
                </td>
                <td data-label="Period">
                  {data.periods.find((p) => p.id === o.period)?.name}
                </td>
                <td data-label="Audience">{o.audience.join(", ")}</td>
                {!historyPeriod && <td data-label="Enrolled">{o.enrolled}</td>}
              </tr>
            ))}
          </tbody>
        </table>
        {!offerings.length && (
          <div className="empty">No subject offerings in this period.</div>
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
  const [admissionYear, setAdmissionYear] = useState(0);
  const [batch, setBatch] = useState(0);
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [placementException, setPlacementException] = useState(false);
  const [email, setEmail] = useState("");
  const [registration, setRegistration] = useState("");
  const [starts, setStarts] = useState("");
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState<StudentRecord | null>(null);
  const [statusFor, setStatusFor] = useState<StudentRecord | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const admission = data.admission_years.find(
    (item) => item.year === admissionYear,
  );
  const standardYear = admission?.study_year;
  const placementYear = placementException ? undefined : standardYear;
  const students = data.students.filter((s) =>
    (s.name + " " + s.registration + " " + s.username + " " + s.batch)
      .toLowerCase()
      .includes(query.toLowerCase()),
  );
  const page = usePage(students, query);
  return (
    <>
      <div className="section-heading">
        <div>
          <h2>Student accounts</h2>
        </div>
        <button
          className="button primary"
          disabled={!data.current_period_id}
          onClick={() => setOpen((v) => !v)}
        >
          <Plus size={16} />
          Add student
        </button>
      </div>
      {!data.current_period_id && (
        <p className="notice">
          Set up the current academic period in College calendar before adding
          students.
        </p>
      )}
      {open && data.current_period_id && (
        <div>
          <form
            className="editor"
            onSubmit={async (e) => {
              e.preventDefault();
              setBusy(true);
              try {
                const payload = {
                  email,
                  first_name: first,
                  last_name: last,
                  registration,
                  admission_year: admissionYear,
                  batch,
                  placement_exception: placementException,
                  ...(starts ? { starts: collegeMoment(starts) } : {}),
                };
                await api(
                  "academic/students",
                  z.object({ id: z.number() }),
                  payload,
                );
                setPlacementException(false);
                setAdmissionYear(0);
                setBatch(0);
                setStarts("");
                setEmail("");
                setFirst("");
                setLast("");
                setRegistration("");
                setOpen(false);
                await changed();
                setMessage(
                  "Student account created. They can sign in with their registered Google account.",
                );
              } catch (e) {
                setMessage(errorMessage(e));
              } finally {
                setBusy(false);
              }
            }}
          >
            <h3>Add a student</h3>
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
              Roll number
              <input
                value={registration}
                onChange={(e) => setRegistration(e.target.value)}
                required
                maxLength={40}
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
              <span className="muted small">
                The student uses this address to sign in with Google.
              </span>
            </label>
            <Picker
              label="Admission year"
              placeholder="Choose when the student joined"
              nodes={groupedOptions(
                data.admission_years.map((item) => ({
                  id: item.year,
                  label: item.study_year
                    ? `${item.name} · Year ${item.study_year}`
                    : item.name,
                })),
              )}
              selected={singleValue(admissionYear)}
              onChange={([year]) => {
                setAdmissionYear(Number(year));
                setBatch(0);
                setPlacementException(false);
              }}
            />
            {admission && (
              <>
                <p className="muted small">
                  {standardYear
                    ? `Expected placement: Year ${standardYear}`
                    : "This admission year has no standard placement in the current academic period."}
                </p>
                <label className="choice">
                  <input
                    type="checkbox"
                    checked={placementException}
                    onChange={(event) => {
                      setPlacementException(event.target.checked);
                      setBatch(0);
                    }}
                  />
                  Place in a different study year
                </label>
                {(placementYear || placementException) && (
                  <Picker
                    label="Batch"
                    placeholder={
                      placementYear
                        ? `Choose a Year ${placementYear} batch`
                        : "Choose a year and batch"
                    }
                    nodes={academicOptions(data, data.current_period_id, {
                      yearNumber: placementYear ?? undefined,
                      showYear: !placementYear,
                    })}
                    selected={singleValue(batch)}
                    onChange={([id]) => setBatch(Number(id))}
                  />
                )}
              </>
            )}
            <label className="field">
              Batch membership begins (optional)
              <input
                type="datetime-local"
                value={starts}
                onChange={(e) => setStarts(e.target.value)}
                onInput={(e) => setStarts(e.currentTarget.value)}
              />
            </label>
            <p className="fine-print">
              Dates and times are college time ({data.time_zone}).
            </p>
            <button
              className="button primary"
              disabled={busy || !admissionYear || !batch}
            >
              {busy ? "Creating…" : "Create student account"}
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
        className="table-wrap"
        role="region"
        aria-label="Student accounts"
        tabIndex={0}
      >
        <table className="stacked-table">
          <thead>
            <tr>
              <th>Student</th>
              <th>Admission year</th>
              <th>Current batch</th>
              <th>Account</th>
            </tr>
          </thead>
          <tbody>
            {page.rows.map((s) => (
              <tr key={s.id}>
                <td>
                  <strong>{s.name}</strong>
                  <small>{s.registration}</small>
                  <small>{s.email}</small>
                </td>
                <td data-label="Admission year">{s.cohort}</td>
                <td data-label="Current batch">
                  {s.batch ?? "No current membership"}
                  {s.status && <small>{capital(s.status)}</small>}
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
                            · {capital(m.status)}
                          </span>
                          <small>
                            {m.cancelled_at ? (
                              `Planned for ${moment(m.starts)}; cancelled ${moment(m.cancelled_at)}`
                            ) : (
                              <>
                                {moment(m.starts)} to{" "}
                                {m.ends ? moment(m.ends) : "ongoing"}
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
                <td data-label="Account">
                  <span className={`badge ${s.active ? "green" : "purple"}`}>
                    {s.active ? "Active" : "Inactive"}
                  </span>
                  <div className="account-links">
                    <button
                      type="button"
                      className="text-button"
                      disabled={busy}
                      aria-label={`Edit ${s.name}`}
                      onClick={() => setEditing(s)}
                    >
                      Edit
                    </button>
                    <button
                      className="text-button"
                      disabled={busy}
                      aria-label={`${s.active ? "Deactivate" : "Reactivate"} ${s.name}`}
                      onClick={() => setStatusFor(s)}
                    >
                      {s.active ? "Deactivate" : "Reactivate"}
                    </button>
                  </div>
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
      {page.more}
      {editing && (
        <EditStudent
          student={editing}
          changed={changed}
          close={() => setEditing(null)}
        />
      )}
      {statusFor && (
        <StudentStatusDialog
          student={statusFor}
          onClose={() => setStatusFor(null)}
          saved={async (text) => {
            await changed();
            setStatusFor(null);
            setMessage(text);
          }}
        />
      )}
    </>
  );
}

type StudentRecord = AcademicData["students"][number];

function EditStudent({
  student,
  changed,
  close,
}: {
  student: StudentRecord;
  changed: () => Promise<void>;
  close: () => void;
}) {
  const [first, setFirst] = useState(student.first_name);
  const [last, setLast] = useState(student.last_name);
  const [registration, setRegistration] = useState(student.registration);
  const [reason, setReason] = useState("");
  return (
    <FormDialog
      title="Edit student"
      confirm="Save changes"
      close={close}
      save={async () => {
        await api("academic/student-edit", z.object({ id: z.number() }), {
          student: student.id,
          first_name: first.trim(),
          last_name: last.trim(),
          registration: registration.trim(),
          reason: reason.trim(),
        });
        await changed();
      }}
    >
      <label className="field">
        First name
        <input
          required
          maxLength={150}
          value={first}
          onChange={(event) => setFirst(event.target.value)}
        />
      </label>
      <label className="field">
        Last name
        <input
          maxLength={150}
          value={last}
          onChange={(event) => setLast(event.target.value)}
        />
      </label>
      <label className="field">
        Roll number
        <input
          required
          maxLength={40}
          value={registration}
          onChange={(event) => setRegistration(event.target.value)}
        />
      </label>
      <label className="field">
        Reason
        <input
          required
          maxLength={500}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
      </label>
    </FormDialog>
  );
}

function StudentStatusDialog({
  student,
  onClose,
  saved,
}: {
  student: StudentRecord;
  onClose: () => void;
  saved: (message: string) => Promise<void>;
}) {
  const heading = useId();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const verb = student.active ? "Deactivate" : "Reactivate";
  return (
    <Dialog heading={heading} onDismiss={busy ? undefined : onClose}>
      <form
        className="move-form"
        onSubmit={async (event) => {
          event.preventDefault();
          setBusy(true);
          setError("");
          try {
            await api("academic/student-status", z.object({ id: z.number() }), {
              student: student.id,
              active: !student.active,
              reason: reason.trim(),
            });
            await saved(
              `${student.name}’s account is now ${student.active ? "inactive" : "active"}.`,
            );
          } catch (failure) {
            setError(errorMessage(failure));
            setBusy(false);
          }
        }}
      >
        <h2 id={heading}>
          {verb} {student.name}?
        </h2>
        <p className="muted small">
          {student.active
            ? "They are signed out, cannot sign in and get no new notices. Their history stays, and you can reactivate the account later."
            : "They can sign in again and get new notices from now on."}
        </p>
        <label className="field">
          Reason
          <input
            required
            data-initial-focus
            maxLength={500}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </label>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={onClose}
          >
            Cancel
          </button>
          <button className="button primary" disabled={busy || !reason.trim()}>
            {busy ? "Saving…" : `${verb} account`}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
