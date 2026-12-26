"use client";
import { plural } from "../lib/reports";
import { useEffect, useMemo, useState } from "react";
import { z } from "zod";
import { ArrowLeft, FileUp } from "lucide-react";
import { api, postFiles } from "../lib/api";
import {
  calendarStatusSchema,
  dateLabel,
  documentDetailSchema,
  documentSummarySchema,
  type CalendarStatus,
  type DocumentDetail,
  type DocumentSummary,
  type Row,
  type Source,
} from "../lib/documents";
import {
  Issues,
  message,
  ReasonDialog,
  ScanState,
  settling,
  SourceDocument,
  useDocument,
  type Asking,
} from "./document-review";
import { updatePortalParams, usePortalLocation } from "../lib/portal-location";
import { Dialog, LoadError, FileField } from "./interaction";
import { moment } from "../lib/reports";
import { reread } from "../lib/reread";

const STATUS_LABEL = {
  scanning: "Waiting for malware scan",
  review: "In review",
  failed: "Could not be read",
  published: "Published",
  discarded: "Discarded",
  withdrawn: "Taken down",
};
const PAGE = 50;

export function DocumentImports({ canCalendar }: { canCalendar: boolean }) {
  const [list, setList] = useState<DocumentSummary[] | null>(null);
  const [error, setError] = useState("");
  // The open plan is part of the address, so it can be linked to and survives a reload.
  const open = usePortalLocation().params.get("plan");
  const show = (plan: string | null) => updatePortalParams({ plan });
  async function load() {
    setError("");
    try {
      setList(
        await api("documents?kind=seating", z.array(documentSummarySchema)),
      );
    } catch (err) {
      setError(message(err));
    }
  }
  useEffect(() => {
    if (!open) void load();
  }, [open]);
  if (open)
    return <DocumentReview key={open} id={open} back={() => show(null)} />;
  return (
    <div className="stack document-imports">
      <UploadDocument
        published={(list ?? []).filter(
          (d) => d.status === "published" && !d.replaced,
        )}
        created={show}
      />
      {canCalendar && <CalendarPanel />}
      <section className="panel" aria-labelledby="document-list-heading">
        <h2 id="document-list-heading">Seating plans</h2>
        {error ? (
          <LoadError message={error} retry={() => void load()} />
        ) : !list ? (
          <p role="status">Loading documents…</p>
        ) : !list.length ? (
          <p className="empty">No seating plans yet.</p>
        ) : (
          <div className="table-wrap">
            <table className="stacked-table">
              <thead>
                <tr>
                  <th scope="col">Seating plan</th>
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
                    <td data-label="Status">
                      <span className={`status-pill doc-${d.status}`}>
                        {STATUS_LABEL[d.status]}
                      </span>
                    </td>
                    <td data-label="Uploaded">
                      {d.author} · {moment(d.created)}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="button"
                        onClick={() => show(d.id)}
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
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <section className="panel" aria-labelledby="document-upload-heading">
      <h2 id="document-upload-heading">Import a seating plan</h2>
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
              kind: "seating",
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
          Title
          <input
            name="title"
            required
            maxLength={200}
            placeholder="e.g. End-semester exam"
          />
        </label>
        <label className="field">
          Files
          <FileField
            name="files"
            multiple
            required
            accept=".pdf,.xlsx,application/pdf,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          />
        </label>
        {published.length > 0 && (
          <label className="field">
            Replaces
            <select name="replaces" defaultValue="">
              <option value="">Nothing: a new document</option>
              {published.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.title} (published {moment(d.published_at ?? d.created)})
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

export function CalendarPanel() {
  const [state, setState] = useState<CalendarStatus | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [retryError, setRetryError] = useState("");
  const read = async () =>
    setState(await api("calendar/status", calendarStatusSchema));
  async function load() {
    setError("");
    try {
      await read();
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
      {state.configured ? (
        <p>{state.detail}</p>
      ) : (
        <>
          <p className="notice">
            Calendar sync is off. Students still see their seats and classes in
            the portal.
          </p>
          <details className="setup-help">
            <summary>How to turn it on</summary>
            <p className="fine-print">
              Someone who runs the portal’s server sets these, then restarts it:
            </p>
            <ul className="setting-names">
              {(state.detail.match(/[A-Z]+(?:_[A-Z]+)+/g) ?? []).map((name) => (
                <li key={name}>
                  <code>{name}</code>
                </li>
              ))}
            </ul>
          </details>
        </>
      )}
      {counts.length > 0 && (
        <p className="fine-print">
          Events: {counts.map(([k, n]) => `${n} ${k}`).join(" · ")}
        </p>
      )}
      {state.without_groups.length > 0 && (
        <p>
          Classes reach Google calendars through lab groups. These batches have
          none, so their students see classes only in Campus:{" "}
          {state.without_groups.join(", ")}.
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
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              setRetryError("");
              try {
                await api(
                  "calendar/retry",
                  z.object({ queued: z.number() }),
                  {},
                );
                await reread(read);
              } catch (err) {
                setRetryError(message(err));
              }
              setBusy(false);
            }}
          >
            Retry failed
          </button>
          {retryError && (
            <p className="notice" role="alert">
              {retryError}
            </p>
          )}
        </>
      )}
    </section>
  );
}

function DocumentReview({ id, back }: { id: string; back: () => void }) {
  const { doc, error, load, actionError, busy, run } = useDocument(
    id,
    documentDetailSchema,
  );
  const [focus, setFocus] = useState<Source>(null);
  const [editing, setEditing] = useState<Row | "new" | null>(null);
  const [asking, setAsking] = useState<Asking | null>(null);
  const [unsaved, setUnsaved] = useState(false);
  const [refused, setRefused] = useState("");

  async function publish(fingerprint?: string) {
    setRefused("");
    try {
      await run("publish", { fingerprint });
    } catch (err) {
      setRefused(message(err));
      // The plan may have changed meanwhile, so show it as it is now.
      await load();
    }
  }
  const toList = (
    <button type="button" className="button" onClick={back}>
      <ArrowLeft size={16} aria-hidden="true" /> All seating plans
    </button>
  );
  if (error)
    return (
      <div className="stack">
        <div>{toList}</div>
        <LoadError
          message={
            doc
              ? error
              : "This seating plan could not be opened. It may not exist, or you may not have access to it."
          }
          retry={() => void load()}
        />
      </div>
    );
  if (!doc) return <p role="status">Loading the document…</p>;
  const editable = doc.status === "review";
  const discard = () =>
    setAsking({
      heading: "Discard this import",
      body: "Nothing from it will be published. The upload stays in the audit trail.",
      required: true,
      run: (reason) => run("discard", { reason }),
    });
  const takeDown = () =>
    setAsking({
      heading: "Take down this seating plan",
      body: "Its students no longer see their seats. Unless the exam is over, they get a message with your reason. To use the plan again, upload it once more.",
      required: true,
      confirm: "Take down",
      label: "Reason",
      run: (reason) => run("withdraw", { reason }),
    });
  return (
    <div className="stack document-review">
      <div className="document-review-head">
        {toList}
        <div>
          <h2>{doc.title}</h2>
          <p className="fine-print">
            {STATUS_LABEL[doc.status]} · uploaded by {doc.author}
            {doc.format &&
              ` · read from the ${doc.format.toUpperCase()}${
                doc.compared_with
                  ? `, checked cell by cell against the ${doc.compared_with.toUpperCase()}`
                  : ""
              }`}
          </p>
        </div>
      </div>
      {actionError && !(editable && actionError === refused) && (
        <p className="notice" role="alert">
          {actionError}
        </p>
      )}
      <ScanState doc={doc} reload={load} />
      {(doc.status === "scanning" || doc.status === "failed") && (
        <div>
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={discard}
          >
            Discard import
          </button>
        </div>
      )}
      {doc.status === "published" && !doc.replaced && (
        <div>
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={takeDown}
          >
            Take down
          </button>
        </div>
      )}
      {doc.rows && doc.issues && (
        <>
          <Summary doc={doc} />
          {editable && (
            <Details
              key={JSON.stringify([doc.title, doc.context])}
              doc={doc}
              run={run}
              busy={busy}
              unsaved={setUnsaved}
            />
          )}
          <Issues
            issues={doc.issues}
            editable={editable}
            show={(issue) => setFocus(issue.source ?? null)}
            resolve={(issue) =>
              issue.resolution
                ? run("resolve", { issue: issue.id, reason: null })
                : setAsking(settling(issue, run))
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
                      body: `${row.roll} will get no seat and no notice from this plan.`,
                      required: true,
                      run: (reason) => run("exclude", { key: row.key, reason }),
                    })
              }
            />
            <SourceDocument doc={doc} focus={focus} />
          </div>
          {editable && (
            <Publish
              doc={doc}
              busy={busy}
              unsaved={unsaved}
              problem={actionError === refused ? refused : ""}
              publish={() => void publish(doc.fingerprint)}
              discard={discard}
            />
          )}
        </>
      )}
      {asking && <ReasonDialog {...asking} close={() => setAsking(null)} />}
      {editing && (
        <RowEditor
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
  const facts: [string, number][] = [
    ["Rooms", doc.rooms?.length ?? 0],
    ["Seats read", doc.rows?.length ?? 0],
    doc.status === "review"
      ? ["Students to notify", plan.notify ?? 0]
      : ["Students with a seat", plan.students ?? 0],
    ["Not in the portal", plan.not_in_portal ?? 0],
  ];
  return (
    <section className="document-facts" aria-label="Summary">
      {facts.map(([label, value]) => (
        <div key={label} className="panel">
          <span className="fine-print">{label}</span>
          <strong>{value}</strong>
        </div>
      ))}
      {doc.rooms && (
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
  unsaved,
}: {
  doc: DocumentDetail;
  run: (action: string, body: unknown) => Promise<unknown>;
  busy: boolean;
  unsaved: (changed: boolean) => void;
}) {
  // What is typed goes with this form, which opens anew for every saved change.
  useEffect(() => () => unsaved(false), []);
  const c = doc.context;
  const text = (key: string) => (c[key] === undefined ? "" : String(c[key]));
  const saved: Record<string, string> = {
    title: doc.title,
    date: text("date"),
    starts: text("starts"),
    ends: text("ends"),
  };
  return (
    <section className="panel" aria-labelledby="document-details-heading">
      <h3 id="document-details-heading">Exam details</h3>
      <form
        className="document-details"
        onInput={(event) =>
          unsaved(
            Object.keys(changedFields(new FormData(event.currentTarget), saved))
              .length > 0,
          )
        }
        onSubmit={async (event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          // Only what was changed here, so that it does not undo what somebody else saved.
          const values = changedFields(form, saved);
          if (Object.keys(values).length)
            await run("details", values).catch(() => {});
        }}
      >
        <label className="field">
          Title
          <input
            name="title"
            required
            defaultValue={saved.title}
            maxLength={200}
          />
        </label>
        <label className="field">
          Exam date
          <input name="date" type="date" defaultValue={saved.date} />
        </label>
        <label className="field">
          Starts
          <input name="starts" type="time" defaultValue={saved.starts} />
        </label>
        <label className="field">
          Ends
          <input name="ends" type="time" defaultValue={saved.ends} />
        </label>
        <button className="button" disabled={busy}>
          Save details
        </button>
      </form>
      <p className="fine-print">
        The notice is filed under Examinations for the seated students’ batches,
        and only seated students are notified.
      </p>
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
  const needle = search.trim().toLowerCase();
  const rows = (doc.rows ?? []).filter((r) => {
    if (filter === "flagged" && !flagged.has(r.key)) return false;
    if (filter === "edited" && !r.edited.length) return false;
    if (filter === "excluded" && !r.excluded) return false;
    if (filter === "unknown" && (r.student || r.excluded)) return false;
    if (!needle) return true;
    return JSON.stringify([r.roll, r.name, r.room, r.position])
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
        <h3 id="document-rows-heading">Seats · {rows.length}</h3>
        <div className="document-row-filters">
          <label className="field">
            <span className="visually-hidden">Search rows</span>
            <input
              type="search"
              placeholder="Roll, name or room"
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
              <option value="unknown">Not in the portal</option>
            </select>
          </label>
        </div>
      </div>
      <div className="table-wrap">
        <table className="stacked-table">
          <thead>
            <tr>
              <th scope="col">Roll number</th>
              <th scope="col">Name in the plan</th>
              <th scope="col">Room · seat</th>
              <th scope="col">Portal student</th>
              <th scope="col">
                <span className="visually-hidden">Actions</span>
              </th>
            </tr>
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
                <td>
                  <code>{r.roll}</code>
                  {r.edited.length > 0 && (
                    <span className="fine-print"> · corrected</span>
                  )}
                </td>
                <td data-label="Name in the plan">{r.name}</td>
                <td data-label="Room and seat">
                  Room {r.room} · {r.position}
                </td>
                <td data-label="Portal student">
                  {r.student ? (
                    r.student.name
                  ) : (
                    <span className="fine-print">Not in the portal</span>
                  )}
                </td>
                <td>
                  <div className="document-row-actions">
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
                  </div>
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

/** The fields of a form that differ from what it was opened with. */
function changedFields(form: FormData, before: Record<string, string>) {
  const values: Record<string, string> = {};
  for (const [name, old] of Object.entries(before)) {
    // The portal keeps single spaces, so more of them are no change.
    const value = String(form.get(name) ?? "")
      .replace(/\s+/g, " ")
      .trim();
    if (value !== old) values[name] = value;
  }
  return values;
}

function Publish({
  doc,
  busy,
  unsaved,
  problem,
  publish,
  discard,
}: {
  doc: DocumentDetail;
  busy: boolean;
  /** Whether the exam details hold something that is not saved. */
  unsaved: boolean;
  problem: string;
  publish: () => void;
  discard: () => void;
}) {
  const plan = doc.plan ?? {};
  const blocked = (doc.open_blocking ?? 0) + (doc.open_warnings ?? 0);
  const { date, starts, ends } = doc.context;
  return (
    <section className="panel" aria-labelledby="document-publish-heading">
      <h3 id="document-publish-heading">Publish</h3>
      {date && starts && ends && (
        <p>
          <strong>
            {dateLabel(String(date), {
              weekday: "long",
              day: "numeric",
              month: "long",
              year: "numeric",
            })}
            , {starts} to {ends}
          </strong>
        </p>
      )}
      <p>
        {plural(plan.notify ?? 0, "student")} will be told their room and seat
        {doc.replaces
          ? ` (${plan.changed ?? 0} with a new seat, time or exam name, ${plan.removed ?? 0} no longer seated; everyone else keeps the earlier notice)`
          : ""}
        .
        {(plan.not_in_portal ?? 0) > 0 &&
          ` ${plural(plan.not_in_portal ?? 0, "roll number")} ${plan.not_in_portal === 1 ? "is" : "are"} not in the portal and will get no seat and no notice. Add missing students through the roster import first.`}
      </p>
      {blocked > 0 && (
        <p className="notice" role="status">
          Settle {plural(doc.open_blocking ?? 0, "blocking issue")} and{" "}
          {plural(doc.open_warnings ?? 0, "warning")} first.
        </p>
      )}
      {unsaved && (
        <p className="notice" role="status">
          You changed the exam details. Press Save details first.
        </p>
      )}
      {problem && (
        <p className="notice" role="alert">
          {problem}
        </p>
      )}
      <div className="document-publish-actions">
        <button
          type="button"
          className="button primary"
          disabled={busy || unsaved || blocked > 0}
          onClick={publish}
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

function RowEditor({
  row,
  close,
  save,
}: {
  row: Row | null;
  close: () => void;
  save: (key: string, values: unknown, reason: string) => Promise<unknown>;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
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
          const before = {
            roll: row?.roll ?? "",
            name: row?.name ?? "",
            room: row?.room ?? "",
            position: row?.position ?? "",
          };
          // A new row needs every field. Otherwise only what was changed here, so that a window
          // opened earlier does not undo what somebody else corrected.
          const typed = changedFields(form, before);
          const values = row ? typed : { ...before, ...typed };
          if (row && !Object.keys(typed).length) {
            setError("Change at least one value.");
            return;
          }
          setBusy(true);
          setError("");
          try {
            await save(
              row?.key ?? "new",
              values,
              String(form.get("reason") ?? "").trim(),
            );
            close();
          } catch (err) {
            setError(message(err));
            setBusy(false);
          }
        }}
      >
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
            <input
              name="room"
              required
              maxLength={40}
              defaultValue={row?.room}
            />
          </label>
          <label className="field">
            Seat position
            <input
              name="position"
              required
              maxLength={200}
              defaultValue={row?.position}
            />
          </label>
        </div>
        <label className="field">
          Reason (kept in the activity log)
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
