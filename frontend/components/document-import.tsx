"use client";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { z } from "zod";
import { FileUp } from "lucide-react";
import { api, postFiles } from "../lib/api";
import {
  calendarStatusSchema,
  DAYS,
  documentDetailSchema,
  documentSummarySchema,
  groupLabel,
  type CalendarStatus,
  type DocumentDetail,
  type DocumentSummary,
  type Group,
  type Issue,
  type Row,
  type Source,
} from "../lib/documents";
import { Dialog, LoadError } from "./interaction";
import { PdfPreview } from "./pdf-preview";

const KIND_LABEL = { seating: "Seating plan", timetable: "Timetable" };
const STATUS_LABEL = {
  scanning: "Waiting for malware scan",
  review: "In review",
  failed: "Could not be read",
  published: "Published",
  discarded: "Discarded",
};
const PAGE = 50;

function message(err: unknown) {
  return err instanceof Error ? err.message : "Something went wrong.";
}
function when(value: string) {
  return new Date(value).toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function DocumentImports({ canCalendar }: { canCalendar: boolean }) {
  const [list, setList] = useState<DocumentSummary[] | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  async function load() {
    setError("");
    try {
      setList(await api("documents", z.array(documentSummarySchema)));
    } catch (err) {
      setError(message(err));
    }
  }
  useEffect(() => {
    void load();
  }, []);
  if (open)
    return (
      <DocumentReview
        id={open}
        back={() => {
          setOpen(null);
          void load();
        }}
      />
    );
  return (
    <div className="stack document-imports">
      <UploadDocument
        published={(list ?? []).filter(
          (d) => d.status === "published" && !d.replaced,
        )}
        created={(id) => setOpen(id)}
      />
      {canCalendar && <CalendarPanel />}
      <section className="panel" aria-labelledby="document-list-heading">
        <h2 id="document-list-heading">Imported documents</h2>
        {error ? (
          <LoadError message={error} retry={() => void load()} />
        ) : !list ? (
          <p role="status">Loading documents…</p>
        ) : !list.length ? (
          <p className="empty">No seating plans or timetables yet.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Document</th>
                  <th scope="col">Kind</th>
                  <th scope="col">Status</th>
                  <th scope="col">Uploaded</th>
                  <th scope="col">
                    <span className="visually-hidden">Open</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {list.map((d) => (
                  <tr key={d.id}>
                    <td>
                      <strong>{d.title}</strong>
                      {d.replaces && (
                        <span className="fine-print"> · new version</span>
                      )}
                      {d.replaced && (
                        <span className="fine-print"> · replaced</span>
                      )}
                    </td>
                    <td>{KIND_LABEL[d.kind]}</td>
                    <td>
                      <span className={`status-pill doc-${d.status}`}>
                        {STATUS_LABEL[d.status]}
                      </span>
                    </td>
                    <td>
                      {d.author} · {when(d.created)}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="button"
                        onClick={() => setOpen(d.id)}
                      >
                        Open
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

function UploadDocument({
  published,
  created,
}: {
  published: DocumentSummary[];
  created: (id: string) => void;
}) {
  const [kind, setKind] = useState<"seating" | "timetable">("seating");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const earlier = published.filter((d) => d.kind === kind);
  return (
    <section className="panel" aria-labelledby="document-upload-heading">
      <h2 id="document-upload-heading">Import a seating plan or timetable</h2>
      <p className="fine-print">
        Upload the PDF exported from the sheet, the original .xlsx, or both.
        With both, every cell is compared and any difference must be fixed
        before publishing. Scanned or photographed pages cannot be read.
      </p>
      <form
        className="document-upload-form"
        onSubmit={async (event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          const chosen = form
            .getAll("files")
            .filter((f): f is File => f instanceof File && f.size > 0);
          if (!chosen.length) {
            setError("Choose a PDF or .xlsx file.");
            return;
          }
          setBusy(true);
          setError("");
          try {
            const fields: Record<string, string> = {
              kind,
              title: String(form.get("title") ?? ""),
            };
            const replaces = String(form.get("replaces") ?? "");
            if (replaces) fields.replaces = replaces;
            const done = await postFiles(
              "documents",
              chosen,
              fields,
              documentSummarySchema,
            );
            created(done.id);
          } catch (err) {
            setError(message(err));
            setBusy(false);
          }
        }}
      >
        <label className="field">
          Kind
          <select
            name="kind"
            value={kind}
            onChange={(e) =>
              setKind(e.target.value === "timetable" ? "timetable" : "seating")
            }
          >
            <option value="seating">Exam seating plan</option>
            <option value="timetable">Weekly timetable</option>
          </select>
        </label>
        <label className="field">
          Title
          <input
            name="title"
            required
            maxLength={200}
            placeholder={
              kind === "seating"
                ? "End-semester exam · Mathematics III"
                : "Semester 3 timetable"
            }
          />
        </label>
        <label className="field">
          Files
          <input
            name="files"
            type="file"
            multiple
            required
            accept=".pdf,.xlsx,application/pdf,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          />
        </label>
        {earlier.length > 0 && (
          <label className="field">
            Replaces
            <select name="replaces" defaultValue="">
              <option value="">Nothing: a new document</option>
              {earlier.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.title} (published {when(d.published_at ?? d.created)})
                </option>
              ))}
            </select>
          </label>
        )}
        {error && (
          <p className="notice" role="alert">
            {error}
          </p>
        )}
        <button className="button primary" disabled={busy}>
          <FileUp size={16} aria-hidden="true" />{" "}
          {busy ? "Uploading…" : "Upload and read"}
        </button>
      </form>
    </section>
  );
}

function CalendarPanel() {
  const [state, setState] = useState<CalendarStatus | null>(null);
  const [error, setError] = useState("");
  async function load() {
    try {
      setState(await api("calendar/status", calendarStatusSchema));
    } catch (err) {
      setError(message(err));
    }
  }
  useEffect(() => {
    void load();
  }, []);
  if (error) return <LoadError message={error} retry={() => void load()} />;
  if (!state) return null;
  const counts = Object.entries(state.events).filter(([, n]) => n > 0);
  return (
    <section className="panel" aria-labelledby="calendar-sync-heading">
      <h2 id="calendar-sync-heading">Google Calendar sync</h2>
      <p className={state.configured ? "" : "notice"}>{state.detail}</p>
      {counts.length > 0 && (
        <p className="fine-print">
          Events: {counts.map(([k, n]) => `${n} ${k}`).join(" · ")}
        </p>
      )}
      {state.failures.length > 0 && (
        <>
          <ul>
            {state.failures.map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
          <button
            type="button"
            className="button"
            onClick={async () => {
              await api("calendar/retry", z.object({ queued: z.number() }), {});
              await load();
            }}
          >
            Retry failed
          </button>
        </>
      )}
    </section>
  );
}

function DocumentReview({ id, back }: { id: string; back: () => void }) {
  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [busy, setBusy] = useState(false);
  const [focus, setFocus] = useState<Source>(null);
  const [editing, setEditing] = useState<Row | "new" | null>(null);
  const [asking, setAsking] = useState<{
    heading: string;
    body: string;
    required: boolean;
    run: (reason: string) => Promise<void>;
  } | null>(null);

  async function load() {
    setError("");
    try {
      setDoc(await api(`documents/${id}`, documentDetailSchema));
    } catch (err) {
      setError(message(err));
    }
  }
  useEffect(() => {
    void load();
  }, [id]);
  useEffect(() => {
    if (doc?.status !== "scanning") return;
    const timer = setTimeout(() => void load(), 3000);
    return () => clearTimeout(timer);
  }, [doc]);

  async function run(action: string, body: unknown) {
    setBusy(true);
    setActionError("");
    try {
      setDoc(
        await api(`documents/${id}/${action}`, documentDetailSchema, body),
      );
    } catch (err) {
      setActionError(message(err));
      throw err;
    } finally {
      setBusy(false);
    }
  }

  if (error) return <LoadError message={error} retry={() => void load()} />;
  if (!doc) return <p role="status">Loading the document…</p>;
  const editable = doc.status === "review";
  const pdf = doc.files.find(
    (f) => f.filename.toLowerCase().endsWith(".pdf") && f.scan === "clean",
  );
  const highlight =
    doc.format === "pdf" && focus ? { page: focus.page, box: focus.box } : null;
  return (
    <div className="stack document-review">
      <div className="document-review-head">
        <button type="button" className="button" onClick={back}>
          ← All documents
        </button>
        <div>
          <h2>{doc.title}</h2>
          <p className="fine-print">
            {KIND_LABEL[doc.kind]} · {STATUS_LABEL[doc.status]} · uploaded by{" "}
            {doc.author}
            {doc.format &&
              ` · read from the ${doc.format.toUpperCase()}${
                doc.compared_with
                  ? `, checked cell by cell against the ${doc.compared_with.toUpperCase()}`
                  : ""
              }`}
          </p>
        </div>
      </div>
      {actionError && (
        <p className="notice" role="alert">
          {actionError}
        </p>
      )}
      {doc.status === "scanning" && (
        <p className="notice" role="status">
          The files are being checked for malware. Reading starts as soon as
          they are clean.
        </p>
      )}
      {doc.status === "failed" && (
        <p className="notice" role="alert">
          {doc.error || "The document could not be read."}
        </p>
      )}
      {doc.rows && doc.issues && (
        <>
          <Summary doc={doc} />
          {editable && <Details doc={doc} run={run} busy={busy} />}
          {doc.kind === "timetable" && doc.mapping && (
            <Mapping doc={doc} run={run} editable={editable} />
          )}
          <Issues
            issues={doc.issues}
            editable={editable}
            show={(issue) => setFocus(issue.source ?? null)}
            resolve={(issue) =>
              issue.resolution
                ? run("resolve", { issue: issue.id, reason: null })
                : setAsking({
                    heading:
                      issue.level === "blocking"
                        ? "Accept a blocking issue"
                        : "Acknowledge a warning",
                    body: issue.message,
                    required: issue.level === "blocking",
                    run: (reason) =>
                      run("resolve", { issue: issue.id, reason }),
                  })
            }
          />
          <div className="document-workspace">
            <Rows
              doc={doc}
              editable={editable}
              focus={focus}
              show={(row) => setFocus(row.source ?? null)}
              edit={(row) => setEditing(row)}
              exclude={(row) =>
                row.excluded
                  ? run("exclude", { key: row.key, reason: null })
                  : setAsking({
                      heading: "Leave this row out",
                      body:
                        doc.kind === "seating"
                          ? `${row.roll} will get no seat and no notice from this plan.`
                          : `${row.subject} on ${row.day_label} will not be published.`,
                      required: true,
                      run: (reason) => run("exclude", { key: row.key, reason }),
                    })
              }
            />
            <aside className="document-source" aria-label="Source document">
              {focus?.ref && (
                <p className="fine-print">
                  Source: {doc.format === "xlsx" ? "cell" : "page"}{" "}
                  {doc.format === "xlsx" ? focus.ref : focus.page}
                </p>
              )}
              {pdf ? (
                <PdfPreview
                  src={`/api/documents/${doc.id}/source/${pdf.id}`}
                  filename={pdf.filename}
                  highlight={highlight}
                />
              ) : (
                <p className="fine-print">
                  Only the sheet was uploaded. Use the cell references to find
                  each value in it.
                </p>
              )}
            </aside>
          </div>
          {editable && (
            <Publish
              doc={doc}
              busy={busy}
              publish={() => run("publish", { fingerprint: doc.fingerprint })}
              discard={() =>
                setAsking({
                  heading: "Discard this import",
                  body: "Nothing from it will be published. The upload stays in the audit trail.",
                  required: true,
                  run: (reason) => run("discard", { reason }),
                })
              }
            />
          )}
        </>
      )}
      {asking && <ReasonDialog {...asking} close={() => setAsking(null)} />}
      {editing && (
        <RowEditor
          doc={doc}
          row={editing === "new" ? null : editing}
          close={() => setEditing(null)}
          save={(key, values, reason) => run("rows", { key, values, reason })}
        />
      )}
      {editable && (
        <button
          type="button"
          className="button"
          onClick={() => setEditing("new")}
        >
          Add a row the document missed
        </button>
      )}
    </div>
  );
}

function Summary({ doc }: { doc: DocumentDetail }) {
  const plan = doc.plan ?? {};
  const facts: [string, ReactNode][] =
    doc.kind === "seating"
      ? [
          ["Rooms", doc.rooms?.length ?? 0],
          ["Seats read", doc.rows?.length ?? 0],
          ["Students to notify", plan.notify ?? 0],
          ["Not in the portal", plan.not_in_portal ?? 0],
        ]
      : [
          ["Sessions", plan.sessions ?? 0],
          ["Batches", plan.batches ?? 0],
          ["Batches to notify", plan.notify_batches ?? 0],
          ["Week of", String(doc.context.week_start ?? "not set")],
        ];
  return (
    <section className="document-facts" aria-label="Summary">
      {facts.map(([label, value]) => (
        <div key={label} className="panel">
          <span className="fine-print">{label}</span>
          <strong>{value}</strong>
        </div>
      ))}
      {doc.kind === "seating" && doc.rooms && (
        <p className="fine-print document-rooms">
          {doc.rooms.map((r) => `Room ${r.name}: ${r.seats}`).join(" · ")}
        </p>
      )}
    </section>
  );
}

function Details({
  doc,
  run,
  busy,
}: {
  doc: DocumentDetail;
  run: (action: string, body: unknown) => Promise<void>;
  busy: boolean;
}) {
  const c = doc.context;
  const text = (key: string) => (c[key] === undefined ? "" : String(c[key]));
  return (
    <section className="panel" aria-labelledby="document-details-heading">
      <h3 id="document-details-heading">
        {doc.kind === "seating" ? "Exam details" : "Week and class cards"}
      </h3>
      <form
        className="document-details"
        onSubmit={async (event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          const values: Record<string, string | number> = {};
          for (const [key, value] of form.entries())
            if (typeof value === "string" && value !== "")
              values[key] = ["area", "category"].includes(key)
                ? Number(value)
                : value;
          await run("details", values).catch(() => {});
        }}
      >
        <label className="field">
          Title
          <input name="title" defaultValue={doc.title} maxLength={200} />
        </label>
        {doc.kind === "seating" ? (
          <>
            <label className="field">
              Exam date
              <input name="date" type="date" defaultValue={text("date")} />
            </label>
            <label className="field">
              Starts
              <input name="starts" type="time" defaultValue={text("starts")} />
            </label>
            <label className="field">
              Ends
              <input name="ends" type="time" defaultValue={text("ends")} />
            </label>
            <label className="field">
              Publish the notice in
              <select name="area" defaultValue={text("area")}>
                <option value="">Choose an area</option>
                {doc.options?.areas?.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.label}
                  </option>
                ))}
              </select>
            </label>
          </>
        ) : (
          <>
            <label className="field">
              Week starting (Monday)
              <input
                name="week_start"
                type="date"
                defaultValue={text("week_start")}
              />
            </label>
            <label className="field">
              Class card category
              <select name="category" defaultValue={text("category")}>
                <option value="">Choose a category</option>
                {doc.options?.categories?.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.label}
                  </option>
                ))}
              </select>
            </label>
          </>
        )}
        <button className="button" disabled={busy}>
          Save details
        </button>
      </form>
    </section>
  );
}

function Mapping({
  doc,
  run,
  editable,
}: {
  doc: DocumentDetail;
  run: (action: string, body: unknown) => Promise<void>;
  editable: boolean;
}) {
  const mapping = doc.mapping!;
  const options = doc.options ?? {};
  const sections: {
    kind: "batch" | "group" | "subject";
    title: string;
    choices: (batchId?: number | null) => { id: number; label: string }[];
  }[] = [
    { kind: "batch", title: "Batches", choices: () => options.batches ?? [] },
    {
      kind: "group",
      title: "Sub-batches (lab groups)",
      choices: (batchId) =>
        (options.groups ?? []).filter((g) => g.batch_id === batchId),
    },
    {
      kind: "subject",
      title: "Subjects (optional links)",
      choices: () => options.subjects ?? [],
    },
  ];
  return (
    <section className="panel" aria-labelledby="document-mapping-heading">
      <h3 id="document-mapping-heading">Names in the timetable</h3>
      <p className="fine-print">
        Each batch and sub-batch must point to one in the portal. A choice is
        remembered for later imports.
      </p>
      <div className="document-mapping">
        {sections.map((section) => (
          <fieldset key={section.kind}>
            <legend>{section.title}</legend>
            {Object.entries(mapping[section.kind]).map(([key, entry]) => (
              <label key={key} className="field">
                <span>
                  {entry.label}
                  {entry.alias && <span className="fine-print"> · saved</span>}
                </span>
                <select
                  value={entry.id ?? ""}
                  disabled={!editable}
                  aria-invalid={section.kind !== "subject" && !entry.id}
                  onChange={(e) =>
                    void run("map", {
                      kind: section.kind,
                      label: key,
                      target: e.target.value ? Number(e.target.value) : null,
                    }).catch(() => {})
                  }
                >
                  <option value="">
                    {section.kind === "subject" ? "No link" : "Choose…"}
                  </option>
                  {section.choices(entry.batch_id).map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </label>
            ))}
          </fieldset>
        ))}
      </div>
    </section>
  );
}

function Issues({
  issues,
  editable,
  show,
  resolve,
}: {
  issues: Issue[];
  editable: boolean;
  show: (issue: Issue) => void;
  resolve: (issue: Issue) => void;
}) {
  const [notes, setNotes] = useState(false);
  const order = { blocking: 0, warning: 1, note: 2 };
  const shown = issues
    .filter((i) => notes || i.level !== "note")
    .sort((a, b) => order[a.level] - order[b.level]);
  const open = issues.filter((i) => i.level !== "note" && !i.resolution).length;
  return (
    <section className="panel" aria-labelledby="document-issues-heading">
      <div className="document-section-head">
        <h3 id="document-issues-heading">
          Checks {open ? `· ${open} to settle` : "· all settled"}
        </h3>
        <label className="document-toggle">
          <input
            type="checkbox"
            checked={notes}
            onChange={(e) => setNotes(e.target.checked)}
          />{" "}
          Show notes
        </label>
      </div>
      {!shown.length ? (
        <p className="empty">Nothing to check.</p>
      ) : (
        <ul className="document-issues">
          {shown.map((issue) => (
            <li
              key={issue.id}
              className={`issue-${issue.level}${issue.resolution ? " resolved" : ""}`}
            >
              <span className={`badge issue-badge-${issue.level}`}>
                {issue.level}
              </span>
              <div>
                <p>{issue.message}</p>
                {issue.resolution && (
                  <p className="fine-print">
                    Settled by {issue.resolution.by}
                    {issue.resolution.reason && `: ${issue.resolution.reason}`}
                  </p>
                )}
              </div>
              <div className="document-issue-actions">
                {issue.source && (
                  <button
                    type="button"
                    className="button"
                    onClick={() => show(issue)}
                  >
                    Show source
                  </button>
                )}
                {editable && issue.level !== "note" && (
                  <button
                    type="button"
                    className="button"
                    onClick={() => resolve(issue)}
                  >
                    {issue.resolution
                      ? "Reopen"
                      : issue.level === "blocking"
                        ? "Accept…"
                        : "Acknowledge"}
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Rows({
  doc,
  editable,
  focus,
  show,
  edit,
  exclude,
}: {
  doc: DocumentDetail;
  editable: boolean;
  focus: Source;
  show: (row: Row) => void;
  edit: (row: Row) => void;
  exclude: (row: Row) => void;
}) {
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const flagged = useMemo(
    () =>
      new Set(
        (doc.issues ?? [])
          .filter((i) => i.row && i.level !== "note" && !i.resolution)
          .map((i) => i.row),
      ),
    [doc.issues],
  );
  const seating = doc.kind === "seating";
  const needle = search.trim().toLowerCase();
  const rows = (doc.rows ?? []).filter((r) => {
    if (filter === "flagged" && !flagged.has(r.key)) return false;
    if (filter === "edited" && !r.edited.length) return false;
    if (filter === "excluded" && !r.excluded) return false;
    if (filter === "unknown" && (!seating || r.student)) return false;
    if (!needle) return true;
    return JSON.stringify([
      r.roll,
      r.name,
      r.room,
      r.position,
      r.subject,
      r.rooms,
      r.groups,
      r.day_label,
    ])
      .toLowerCase()
      .includes(needle);
  });
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const current = Math.min(page, pages - 1);
  const visible = rows.slice(current * PAGE, current * PAGE + PAGE);
  const sameSource = (s: Source) =>
    !!s &&
    !!focus &&
    s.page === focus.page &&
    s.box.join() === focus.box.join();
  return (
    <section
      className="panel document-rows"
      aria-labelledby="document-rows-heading"
    >
      <div className="document-section-head">
        <h3 id="document-rows-heading">
          {seating ? "Seats" : "Sessions"} · {rows.length}
        </h3>
        <div className="document-row-filters">
          <label className="field">
            <span className="visually-hidden">Search rows</span>
            <input
              type="search"
              placeholder={
                seating ? "Roll, name or room" : "Subject, room or group"
              }
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(0);
              }}
            />
          </label>
          <label className="field">
            <span className="visually-hidden">Show</span>
            <select
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value);
                setPage(0);
              }}
            >
              <option value="all">All rows</option>
              <option value="flagged">Rows with open checks</option>
              <option value="edited">Corrected rows</option>
              <option value="excluded">Left-out rows</option>
              {seating && <option value="unknown">Not in the portal</option>}
            </select>
          </label>
        </div>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            {seating ? (
              <tr>
                <th scope="col">Roll number</th>
                <th scope="col">Name in the plan</th>
                <th scope="col">Room · seat</th>
                <th scope="col">Portal student</th>
                <th scope="col">
                  <span className="visually-hidden">Actions</span>
                </th>
              </tr>
            ) : (
              <tr>
                <th scope="col">When</th>
                <th scope="col">Class</th>
                <th scope="col">Rooms</th>
                <th scope="col">Groups</th>
                <th scope="col">
                  <span className="visually-hidden">Actions</span>
                </th>
              </tr>
            )}
          </thead>
          <tbody>
            {visible.map((r) => (
              <tr
                key={r.key}
                className={[
                  flagged.has(r.key) ? "row-flagged" : "",
                  r.excluded ? "row-excluded" : "",
                  sameSource(r.source) ? "row-focused" : "",
                ].join(" ")}
              >
                {seating ? (
                  <>
                    <td>
                      <code>{r.roll}</code>
                      {r.edited.length > 0 && (
                        <span className="fine-print"> · corrected</span>
                      )}
                    </td>
                    <td>{r.name}</td>
                    <td>
                      Room {r.room} · {r.position}
                    </td>
                    <td>
                      {r.student ? (
                        r.student.name
                      ) : (
                        <span className="fine-print">Not in the portal</span>
                      )}
                    </td>
                  </>
                ) : (
                  <>
                    <td>
                      {r.day_label} {r.start}–{r.end}
                    </td>
                    <td>
                      {r.subject} {r.kind}
                      {r.edited.length > 0 && (
                        <span className="fine-print"> · corrected</span>
                      )}
                    </td>
                    <td>{r.rooms?.join(", ") || "—"}</td>
                    <td>{r.groups?.map(groupLabel).join(", ")}</td>
                  </>
                )}
                <td className="document-row-actions">
                  {r.source && (
                    <button
                      type="button"
                      className="button"
                      onClick={() => show(r)}
                    >
                      Source
                    </button>
                  )}
                  {editable && (
                    <>
                      <button
                        type="button"
                        className="button"
                        onClick={() => edit(r)}
                      >
                        Correct
                      </button>
                      <button
                        type="button"
                        className="button"
                        onClick={() => exclude(r)}
                      >
                        {r.excluded ? "Include" : "Leave out"}
                      </button>
                    </>
                  )}
                  {r.excluded && (
                    <span className="fine-print">
                      Left out: {r.excluded.reason}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pages > 1 && (
        <div className="document-pager">
          <button
            type="button"
            className="button"
            disabled={current === 0}
            onClick={() => setPage(current - 1)}
          >
            Previous
          </button>
          <span>
            Page {current + 1} of {pages}
          </span>
          <button
            type="button"
            className="button"
            disabled={current >= pages - 1}
            onClick={() => setPage(current + 1)}
          >
            Next
          </button>
        </div>
      )}
    </section>
  );
}

function Publish({
  doc,
  busy,
  publish,
  discard,
}: {
  doc: DocumentDetail;
  busy: boolean;
  publish: () => Promise<void>;
  discard: () => void;
}) {
  const plan = doc.plan ?? {};
  const blocked = (doc.open_blocking ?? 0) + (doc.open_warnings ?? 0);
  return (
    <section className="panel" aria-labelledby="document-publish-heading">
      <h3 id="document-publish-heading">Publish</h3>
      {doc.kind === "seating" ? (
        <p>
          {plan.notify ?? 0} students will be told their room and seat
          {doc.replaces
            ? ` (${plan.changed ?? 0} moved, ${plan.removed ?? 0} no longer seated; everyone else keeps the earlier notice)`
            : ""}
          . {plan.not_in_portal ?? 0} roll numbers are not in the portal and
          will not be notified: add them through roster import first.
        </p>
      ) : (
        <p>
          {plan.sessions ?? 0} sessions. Class cards will be updated for{" "}
          {plan.notify_batches ?? 0} of {plan.batches ?? 0} batches
          {doc.replaces ? " whose classes changed" : ""}.
        </p>
      )}
      {blocked > 0 && (
        <p className="notice" role="status">
          Settle {doc.open_blocking ?? 0} blocking issues and{" "}
          {doc.open_warnings ?? 0} warnings first.
        </p>
      )}
      <div className="document-publish-actions">
        <button
          type="button"
          className="button primary"
          disabled={busy || blocked > 0}
          onClick={() => void publish().catch(() => {})}
        >
          Publish and notify
        </button>
        <button type="button" className="button" onClick={discard}>
          Discard import
        </button>
      </div>
    </section>
  );
}

function ReasonDialog({
  heading,
  body,
  required,
  run,
  close,
}: {
  heading: string;
  body: string;
  required: boolean;
  run: (reason: string) => Promise<void>;
  close: () => void;
}) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Dialog heading="document-reason-heading" onDismiss={close}>
      <h2 id="document-reason-heading">{heading}</h2>
      <p className="muted">{body}</p>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await run(reason);
            close();
          } catch (err) {
            setError(message(err));
            setBusy(false);
          }
        }}
      >
        <label className="field">
          {required ? "Reason (kept in the audit log)" : "Note (optional)"}
          <textarea
            data-initial-focus
            required={required}
            minLength={required ? 5 : undefined}
            maxLength={500}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
        {error && (
          <p className="notice" role="alert">
            {error}
          </p>
        )}
        <div className="document-publish-actions">
          <button className="button primary" disabled={busy}>
            Confirm
          </button>
          <button type="button" className="button" onClick={close}>
            Cancel
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function RowEditor({
  doc,
  row,
  close,
  save,
}: {
  doc: DocumentDetail;
  row: Row | null;
  close: () => void;
  save: (key: string, values: unknown, reason: string) => Promise<void>;
}) {
  const seating = doc.kind === "seating";
  const options = doc.timetable_rows ?? [];
  const [chosen, setChosen] = useState<Group[]>(row?.groups ?? []);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const has = (g: { batch: string; group: string }) =>
    chosen.some((c) => c.batch === g.batch && c.group === g.group);
  return (
    <Dialog heading="document-row-heading" onDismiss={close}>
      <h2 id="document-row-heading">
        {row ? "Correct this row" : "Add a missing row"}
      </h2>
      <p className="muted">
        The value read from the document is kept beside your correction.
      </p>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const form = new FormData(e.currentTarget);
          const get = (k: string) => String(form.get(k) ?? "").trim();
          const values = seating
            ? {
                roll: get("roll"),
                name: get("name"),
                room: get("room"),
                position: get("position"),
              }
            : {
                day: Number(get("day")),
                start: get("start"),
                end: get("end"),
                subject: get("subject"),
                kind: get("kind"),
                rooms: get("rooms")
                  .split(/[,&]/)
                  .map((r) => r.trim())
                  .filter(Boolean),
                groups: chosen.map((g) => ({ batch: g.batch, group: g.group })),
              };
          setBusy(true);
          try {
            await save(row?.key ?? "new", values, get("reason"));
            close();
          } catch (err) {
            setError(message(err));
            setBusy(false);
          }
        }}
      >
        {seating ? (
          <div className="document-editor-grid">
            <label className="field">
              Roll number
              <input
                name="roll"
                required
                defaultValue={row?.roll}
                data-initial-focus
              />
            </label>
            <label className="field">
              Name
              <input name="name" defaultValue={row?.name} />
            </label>
            <label className="field">
              Room
              <input name="room" required defaultValue={row?.room} />
            </label>
            <label className="field">
              Seat position
              <input name="position" required defaultValue={row?.position} />
            </label>
          </div>
        ) : (
          <div className="document-editor-grid">
            <label className="field">
              Day
              <select
                name="day"
                defaultValue={row?.day ?? 0}
                data-initial-focus
              >
                {DAYS.map((d, i) => (
                  <option key={d} value={i}>
                    {d}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              Starts
              <input
                name="start"
                type="time"
                required
                defaultValue={row?.start}
              />
            </label>
            <label className="field">
              Ends
              <input name="end" type="time" required defaultValue={row?.end} />
            </label>
            <label className="field">
              Subject
              <input name="subject" required defaultValue={row?.subject} />
            </label>
            <label className="field">
              Type
              <input name="kind" required defaultValue={row?.kind ?? "Class"} />
            </label>
            <label className="field">
              Rooms (comma separated)
              <input name="rooms" defaultValue={row?.rooms?.join(", ")} />
            </label>
            <fieldset className="document-groups">
              <legend>Groups</legend>
              {options.map((g) => (
                <label key={`${g.batch}/${g.group}`}>
                  <input
                    type="checkbox"
                    checked={has(g)}
                    onChange={(e) =>
                      setChosen(
                        e.target.checked
                          ? [...chosen, { ...g, all: false }]
                          : chosen.filter(
                              (c) =>
                                !(c.batch === g.batch && c.group === g.group),
                            ),
                      )
                    }
                  />{" "}
                  {groupLabel({ ...g, all: false })}
                </label>
              ))}
            </fieldset>
          </div>
        )}
        <label className="field">
          Reason (kept in the audit log)
          <textarea name="reason" required minLength={5} maxLength={500} />
        </label>
        {error && (
          <p className="notice" role="alert">
            {error}
          </p>
        )}
        <div className="document-publish-actions">
          <button className="button primary" disabled={busy}>
            Save
          </button>
          <button type="button" className="button" onClick={close}>
            Cancel
          </button>
        </div>
      </form>
    </Dialog>
  );
}
