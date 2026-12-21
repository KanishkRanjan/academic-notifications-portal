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
import { usePortalTab } from "../lib/portal-location";
import { LoadError, SectionTabs } from "./interaction";
import { AccountOnboarding, AccountAccess } from "./onboarding";
import { RosterManager } from "./roster";
import { academicOptions, groupedOptions, Picker, singleValue } from "./picker";

import { MinorAllocations } from "./student-groups";
import { DocumentImports } from "./document-import";

const tabSchema = z.enum([
  "students",
  "structure",
  "calendar",
  "transfers",
  "onboarding",
  "minors",
  "accounts",
  "documents",
]);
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
        id: "transfers",
        label: "Transfers & promotions",
        allowed: can("roster.manage"),
      },
      {
        id: "documents",
        label: "Seating plans & timetables",
        allowed: can("documents.import"),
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
          ? "transfers"
          : "documents",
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
  const periodKey = data?.current_period_id ?? "no-current-period";
  const current = tabs.find((item) => item.id === tab)?.id ?? tabs[0]?.id;
  return (
    <section>
      <div className="page-heading">
        <div>
          <h1>Academic administration</h1>
        </div>
      </div>
      {current && (
        <SectionTabs
          label="Academic administration"
          items={tabs}
          selected={current}
          onSelect={(next) => setTab(next, ["onboarding", "progression"])}
        >
          {current === "documents" ? (
            // Needs no academic records, so it works for staff who only import documents.
            <DocumentImports canCalendar={can("calendar.manage")} />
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
              compose={compose}
            />
          ) : current === "calendar" ? (
            <CollegeCalendar data={data} changed={refresh} />
          ) : (
            <RosterManager data={data} changed={refresh} />
          )}
        </SectionTabs>
      )}
    </section>
  );
}

const setupSchema = z.enum(["years", "batches", "subjects", "offerings"]);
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
  const needsPeriod = kind === "batches" || kind === "offerings";
  const [subject, setSubject] = useState(0);
  const [selected, setSelected] = useState<string[]>([]);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const labels = {
    years: "Study year",
    batches: "Batch",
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
        case "batches":
          payload = { name, year, period };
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
  function classCard(batch: AcademicData["batches"][number]) {
    const areaId = batch.areas.find(
      (a) => a.category__name === "Timetable",
    )?.id;
    const area = session.areas.find((a) => a.id === areaId);
    if (area && contentAllowed(area, "write", "timetable"))
      compose({
        type: "targeted",
        kind: "timetable",
        audience: `batch:${batch.id}`,
      });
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
              Batches and subject offerings are added to the current academic
              period.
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
          {["batches", "subjects"].includes(kind) && (
            <label className="field">
              {labels[kind]} name
              <input
                required
                value={name}
                maxLength={kind === "batches" ? 40 : 100}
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
            {batches.map((b) => (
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
                  ) : historyPeriod ? (
                    "Unavailable"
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
                  {historyPeriod ? (
                    "—"
                  ) : (
                    <button
                      className="text-button"
                      disabled={!b.area_count}
                      onClick={() => classCard(b)}
                    >
                      Create class card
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
        <h2>Subject offerings</h2>
        <table>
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
                <td>{data.periods.find((p) => p.id === o.period)?.name}</td>
                <td>{o.audience.join(", ")}</td>
                {!historyPeriod && <td>{o.enrolled}</td>}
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

function CollegeCalendar({
  data,
  changed,
}: {
  data: AcademicData;
  changed: () => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const upcoming = data.periods.filter(
    (period) => period.starts > data.calendar_date,
  );

  async function save(
    event: React.FormEvent<HTMLFormElement>,
    action: "periods" | "batches",
  ) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const name = String(values.get("name"));
    const body =
      action === "periods"
        ? { name, starts: values.get("starts"), ends: values.get("ends") }
        : {
            name,
            year: Number(values.get("year")),
            period: Number(values.get("period")),
          };
    setBusy(true);
    setMessage("");
    try {
      await api(`academic/${action}`, z.object({ id: z.number() }), body);
      form.reset();
      await changed();
      setMessage(
        action === "periods"
          ? "Academic period added."
          : "Batch added for the upcoming period.",
      );
    } catch (error) {
      setMessage(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div
        className="table-wrap"
        role="region"
        aria-label="College calendar"
        tabIndex={0}
      >
        <h2>College calendar</h2>
        <p className="muted small">
          These dates determine which period the portal uses for student setup,
          batches, and subject offerings.
        </p>
        <table>
          <thead>
            <tr>
              <th>Academic period</th>
              <th>Starts</th>
              <th>Ends</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {data.periods.map((period) => (
              <tr key={period.id}>
                <td>
                  <strong>{period.name}</strong>
                </td>
                <td>{period.starts}</td>
                <td>{period.ends}</td>
                <td>
                  {period.id === data.current_period_id
                    ? "Current"
                    : period.starts > data.calendar_date
                      ? "Upcoming"
                      : "Past"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!data.current_period_id && (
          <p className="notice">No academic period covers today.</p>
        )}
      </div>
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      <div className="two-columns section-spaced">
        <form
          className="panel editor"
          onSubmit={(event) => void save(event, "periods")}
        >
          <h3>Add an academic period</h3>
          <label className="field">
            Period name
            <input
              name="name"
              required
              maxLength={80}
              placeholder="e.g. 2027–28"
            />
          </label>
          <div className="two-columns">
            <label className="field">
              Starts on
              <input type="date" name="starts" required />
            </label>
            <label className="field">
              Ends on
              <input type="date" name="ends" required />
            </label>
          </div>
          <button className="button primary" disabled={busy}>
            Add academic period
          </button>
        </form>
        {!!upcoming.length && (
          <form
            className="panel editor"
            onSubmit={(event) => void save(event, "batches")}
          >
            <h3>Prepare an upcoming batch</h3>
            <p className="muted small">
              Add destination batches before planning promotions.
            </p>
            <label className="field">
              Upcoming academic period
              <select name="period" defaultValue="" required>
                <option value="">Choose an upcoming period</option>
                {upcoming.map((period) => (
                  <option key={period.id} value={period.id}>
                    {period.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              Study year
              <select name="year" defaultValue="" required>
                <option value="">Choose a year</option>
                {data.years.map((year) => (
                  <option key={year.id} value={year.id}>
                    Year {year.number}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              Batch name
              <input name="name" required maxLength={40} />
            </label>
            <button className="button primary" disabled={busy}>
              Add upcoming batch
            </button>
          </form>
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
  const [cohort, setCohort] = useState(0);
  const [batch, setBatch] = useState(0);
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [placementException, setPlacementException] = useState(false);
  const [email, setEmail] = useState("");
  const [registration, setRegistration] = useState("");
  const [starts, setStarts] = useState("");
  const [query, setQuery] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const admission = data.cohorts.find((item) => item.id === cohort);
  const standardYear = admission?.study_year;
  const placementYear = placementException ? undefined : standardYear;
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
                  admission_cohort: cohort,
                  batch,
                  placement_exception: placementException,
                  ...(starts ? { starts: new Date(starts).toISOString() } : {}),
                };
                await api(
                  "academic/students",
                  z.object({ id: z.number() }),
                  payload,
                );
                setPlacementException(false);
                setCohort(0);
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
                data.cohorts.map((item) => ({ id: item.id, label: item.name })),
              )}
              selected={singleValue(cohort)}
              onChange={([id]) => {
                setCohort(Number(id));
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
              Times use your device timezone. Academic dates are checked in{" "}
              {data.time_zone}.
            </p>
            <button
              className="button primary"
              disabled={busy || !cohort || !batch}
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
        <table>
          <thead>
            <tr>
              <th>Student</th>
              <th>Admission year</th>
              <th>Current batch</th>
              <th>Account</th>
            </tr>
          </thead>
          <tbody>
            {students.map((s) => (
              <tr key={s.id}>
                <td>
                  <strong>{s.name}</strong>
                  <small>{s.registration}</small>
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
