"use client";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ArrowLeft, Plus, X } from "lucide-react";
import { z } from "zod";
import { api, postFiles } from "../lib/api";
import {
  workspacePath,
  type PublicationStatus,
} from "../lib/content-navigation";
import {
  addDays,
  changedFields,
  classTitle,
  collegeToday,
  dateLabel,
  daysOffWithin,
  documentSummarySchema,
  groupLabel,
  mondayOf,
  timetableDetailSchema,
  timetableDirectorySchema,
  timetablePlanSchema,
  timetableSummarySchema,
  validDate,
  WEEKDAYS,
  type Group,
  type Issue,
  type Period,
  type Row,
  type Source,
  type TimetableDetail,
  type TimetableSummary,
} from "../lib/documents";
import {
  updatePortalLocation,
  updatePortalParams,
  usePortalLocation,
} from "../lib/portal-location";
import { useRoute } from "./class-cards";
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
import { Dialog, LoadError, SectionTabs, FileField } from "./interaction";
import { Picker, type PickerNode } from "./picker";
import { moment } from "../lib/reports";
import { asking, draftOf, keepDraft } from "../lib/saved";

const listSchema = z.array(timetableSummarySchema);
const tabs = [
  { id: "drafts", label: "Unpublished" },
  { id: "published", label: "Published" },
] as const;
const steps = [
  { id: "add", label: "Batches and dates" },
  { id: "check", label: "Classes" },
  { id: "publish", label: "Publish" },
] as const;
type Step = (typeof steps)[number]["id"];

function dates(first: string | null, last: string | null) {
  if (!first || !last) return "No dates yet";
  const day = { day: "numeric", month: "short" } as const;
  return `${dateLabel(first, first.slice(0, 4) === last.slice(0, 4) ? day : { ...day, year: "numeric" })} – ${dateLabel(last, { ...day, year: "numeric" })}`;
}
function students(count: number) {
  return `${count} ${count === 1 ? "student" : "students"}`;
}
function openTimetable(id: string, step: Step) {
  updatePortalLocation(
    `${workspacePath("timetable", "drafts")}?timetable=${id}&step=${step}`,
  );
  window.scrollTo({ top: 0 });
}
export function addTimetablePath(batch?: number) {
  return `${workspacePath("timetable", "drafts")}?timetable=new${batch ? `&batches=${batch}` : ""}`;
}
/** Opens a copy of a published timetable; the published one stays until the copy replaces it. */
export async function changeTimetable(id: string) {
  const copy = await api(`documents/${id}/copy`, timetableDetailSchema, {});
  openTimetable(copy.id, "check");
}

export function Timetables({
  publication,
  changed,
}: {
  publication: PublicationStatus;
  changed: () => void;
}) {
  const { params } = usePortalLocation();
  const open = params.get("timetable");
  const [done, setDone] = useState("");
  const show = (next: PublicationStatus) =>
    updatePortalLocation(workspacePath("timetable", next));
  if (open)
    return (
      <Editor
        key={open}
        id={open}
        close={(next, text) => {
          setDone(text ?? "");
          show(next);
          if (text) changed();
        }}
      />
    );
  return (
    <SectionTabs
      label="Publication status"
      items={[...tabs]}
      selected={publication}
      onSelect={(next) => {
        setDone("");
        show(next);
      }}
    >
      {done && (
        <p className="notice" role="status">
          {done}
        </p>
      )}
      <TimetableList publication={publication} />
    </SectionTabs>
  );
}

const STATE_LABEL = {
  draft: "Draft",
  now: "Showing now",
  later: "Starts later",
  past: "Ended",
  replaced: "Replaced by a newer one",
  withdrawn: "Taken down",
};

function TimetableList({ publication }: { publication: PublicationStatus }) {
  const { data, error, retry } = useRoute(
    "documents?kind=timetable",
    listSchema,
  );
  const [asking, setAsking] = useState<Asking | null>(null);
  const [problem, setProblem] = useState("");
  if (error) return <LoadError message={error} retry={retry} />;
  if (!data) return <p role="status">Loading timetables…</p>;
  const published = publication === "published";
  const shown = data.filter((t) => (t.state !== "draft") === published);

  async function send(t: TimetableSummary, action: string, reason: string) {
    await api(`documents/${t.id}/${action}`, timetableDetailSchema, { reason });
    retry();
  }
  return (
    <div className="workspace-list">
      {problem && (
        <p className="notice" role="alert">
          {problem}
        </p>
      )}
      {!shown.length && (
        <p className="empty">
          {published
            ? "No timetable has been published yet."
            : "No unpublished timetables. Choose Add timetable to start one."}
        </p>
      )}
      {shown.map((t) => (
        <article className="draft-row" key={t.id}>
          <div>
            <span className={`badge ${t.state === "now" ? "green" : ""}`}>
              {t.status === "scanning"
                ? "Reading the sheet"
                : t.status === "failed"
                  ? "Could not be read"
                  : STATE_LABEL[t.state]}
            </span>
            <h3>{t.title}</h3>
            <p className="muted small">
              {dates(t.starts_on, t.ends_on)}
              {!t.batches.includes(t.title) &&
                t.batches.length > 0 &&
                t.batches.join(", ") !== t.title &&
                ` · ${t.batches.join(", ")}`}
              {` · ${t.author}, ${moment(t.published_at ?? t.created)}`}
            </p>
          </div>
          <div className="draft-actions">
            <button
              type="button"
              className="button"
              aria-label={`${published ? "View" : "Continue"} ${t.title}`}
              onClick={() => openTimetable(t.id, "check")}
            >
              {published ? "View" : "Continue"}
            </button>
            {published && t.can_write && (
              <button
                type="button"
                className="button"
                aria-label={`${t.state === "withdrawn" ? "Use again" : "Change"} ${t.title}`}
                onClick={() => {
                  setProblem("");
                  changeTimetable(t.id).catch((err: unknown) =>
                    setProblem(message(err)),
                  );
                }}
              >
                {t.state === "withdrawn" ? "Use again" : "Change"}
              </button>
            )}
            {published && t.can_publish && t.status === "published" && (
              <button
                type="button"
                className="button"
                aria-label={`Take down ${t.title}`}
                onClick={() =>
                  setAsking({
                    heading: "Take down this timetable",
                    body: `Its classes disappear for ${t.batches.join(", ")}. An earlier timetable for the same dates shows again. Students are not notified.`,
                    required: true,
                    confirm: "Take down",
                    run: (reason) => send(t, "withdraw", reason),
                  })
                }
              >
                Take down
              </button>
            )}
            {!published && (
              <button
                type="button"
                className="button"
                aria-label={`Discard ${t.title}`}
                onClick={() =>
                  setAsking({
                    heading: "Discard this draft",
                    body: "Nothing from it will be published.",
                    required: false,
                    confirm: "Discard",
                    run: (reason) => send(t, "discard", reason),
                  })
                }
              >
                Discard
              </button>
            )}
          </div>
        </article>
      ))}
      {asking && <ReasonDialog {...asking} close={() => setAsking(null)} />}
    </div>
  );
}

// Adding and changing one timetable ---------------------------------------------------------------

function Editor({
  id,
  close,
}: {
  id: string;
  close: (publication: PublicationStatus, done?: string) => void;
}) {
  if (id === "new")
    return (
      <Frame
        title="Add timetable"
        step="add"
        ready={false}
        back={() => close("drafts")}
      >
        <NewTimetable />
      </Frame>
    );
  return <Draft id={id} close={close} />;
}

function Frame({
  title,
  detail,
  step,
  ready,
  back,
  children,
}: {
  title: string;
  detail?: ReactNode;
  step?: Step;
  ready: boolean;
  back: () => void;
  children: ReactNode;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  // The button that opened this step is gone, so keyboard users start again from its heading.
  useEffect(() => {
    if (document.activeElement === document.body) heading.current?.focus();
  }, [step]);
  return (
    <div className="stack timetable-editor">
      <div className="document-review-head">
        <button type="button" className="button" onClick={back}>
          <ArrowLeft size={16} aria-hidden="true" /> All timetables
        </button>
        <div>
          <h2 ref={heading} tabIndex={-1}>
            {title}
          </h2>
          {detail && <p className="fine-print">{detail}</p>}
        </div>
      </div>
      {step && (
        <ol className="timetable-steps" aria-label="Steps">
          {steps.map((item, index) => (
            <li key={item.id}>
              <button
                type="button"
                className="button"
                aria-current={item.id === step ? "step" : undefined}
                disabled={!ready && item.id !== step}
                onClick={() => updatePortalParams({ step: item.id })}
              >
                {index + 1}. {item.label}
              </button>
            </li>
          ))}
        </ol>
      )}
      {children}
    </div>
  );
}

type Values = { starts_on: string; ends_on: string; days_off: string[] };

/** The first and last date, with shortcuts, and any days without classes. */
function DateFields({
  values,
  onChange,
  period,
  limits = period,
  optional = false,
}: {
  values: Values;
  onChange: (values: Values) => void;
  period?: Period | null;
  /** The dates to choose from, when they can also be in another year than `period`. */
  limits?: Pick<Period, "starts" | "ends"> | null;
  optional?: boolean;
}) {
  const [day, setDay] = useState("");
  const monday = mondayOf(collegeToday());
  const set = (change: Partial<Values>) => onChange({ ...values, ...change });
  const off = daysOffWithin(values);
  const within = (date: string) =>
    limits
      ? date < limits.starts
        ? limits.starts
        : date > limits.ends
          ? limits.ends
          : date
      : date;
  const range = !!values.starts_on && !!values.ends_on;
  const early = !!period && addDays(monday, 6) < period.starts;
  const week = early ? mondayOf(period.starts) : monday;
  return (
    <fieldset className="timetable-fieldset">
      <legend>Which dates?</legend>
      <p className="fine-print">
        The same classes repeat every week between these dates.
        {optional && " Leave them empty to use the week written in the sheet."}
      </p>
      <div className="timetable-dates">
        <label className="field">
          From
          <input
            type="date"
            required={!optional || !!values.ends_on}
            min={limits?.starts}
            max={limits?.ends}
            value={values.starts_on}
            onChange={(e) => set({ starts_on: e.target.value })}
          />
        </label>
        <label className="field">
          To
          <input
            type="date"
            required={!optional || !!values.starts_on}
            min={values.starts_on || limits?.starts}
            max={limits?.ends}
            value={values.ends_on}
            onChange={(e) => set({ ends_on: e.target.value })}
          />
        </label>
        <button
          type="button"
          className="button"
          onClick={() =>
            set({
              starts_on: within(week),
              ends_on: within(addDays(week, 6)),
            })
          }
        >
          {early ? "Just the first week" : "Just this week"}
        </button>
        {period && (
          <button
            type="button"
            className="button"
            onClick={() =>
              set({
                starts_on: values.starts_on || within(monday),
                ends_on: period.ends,
              })
            }
          >
            Until the end of the academic year
          </button>
        )}
      </div>
      {range && (
        <details open={off.length > 0 || undefined}>
          <summary>Days off (optional)</summary>
          <div className="timetable-dates">
            <label className="field">
              A day without classes
              <input
                type="date"
                min={values.starts_on}
                max={values.ends_on}
                value={day}
                onChange={(e) => setDay(e.target.value)}
              />
            </label>
            <button
              type="button"
              className="button"
              disabled={
                !validDate(day) ||
                day < values.starts_on ||
                day > values.ends_on ||
                off.includes(day)
              }
              onClick={() => {
                set({ days_off: [...values.days_off, day].sort() });
                setDay("");
              }}
            >
              Add day off
            </button>
          </div>
          {off.length > 0 && (
            <ul className="timetable-days-off">
              {off.map((day) => (
                <li key={day}>
                  {dateLabel(day, {
                    weekday: "short",
                    day: "numeric",
                    month: "short",
                    year: "numeric",
                  })}
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={`Remove ${dateLabel(day, { day: "numeric", month: "long" })}`}
                    onClick={() =>
                      set({
                        days_off: values.days_off.filter((d) => d !== day),
                      })
                    }
                  >
                    <X size={16} aria-hidden="true" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </details>
      )}
    </fieldset>
  );
}

type Batches = z.infer<typeof timetableDirectorySchema>["batches"];

function batchNodes(batches: Batches): PickerNode[] {
  const years = [...new Set(batches.map((b) => b.year))];
  return years.map((year) => ({
    label: `Year ${year}`,
    children: batches
      .filter((b) => b.year === year)
      .map((b) => ({
        value: String(b.id),
        label: `Batch ${b.name}`,
        summary: `Year ${year} · Batch ${b.name}`,
      })),
  }));
}

function NewTimetable() {
  const { params } = usePortalLocation();
  const directory = useRoute("timetables", timetableDirectorySchema);
  const asked = (params.get("batches") ?? "").split(",").filter(Boolean);
  const [way, setWay] = useState<"type" | "upload">("type");
  const [chosen, setChosen] = useState<string[]>(asked);
  const [wanted, setWanted] = useState<"now" | "next" | null>(null);
  const [values, setValues] = useState<Values | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const may = (found?: Batches) => (found ?? []).filter((b) => b.can_write);
  const years = {
    now: {
      period: directory.data?.period,
      batches: may(directory.data?.batches),
    },
    next: {
      period: directory.data?.next?.period,
      batches: may(directory.data?.next?.batches),
    },
  };
  const both = !!years.now.batches.length && !!years.next.batches.length;
  const year =
    (both && wanted) ||
    (years.next.batches.some((b) => asked.includes(String(b.id))) ||
    !years.now.batches.length
      ? "next"
      : "now");
  const { period, batches: writable } = years[year];
  const monday = mondayOf(collegeToday());
  const usual: Values = {
    starts_on: period && monday < period.starts ? period.starts : monday,
    ends_on: period?.ends ?? "",
    days_off: [],
  };
  const current =
    values ??
    (way === "type" ? usual : { starts_on: "", ends_on: "", days_off: [] });
  if (directory.error)
    return <LoadError message={directory.error} retry={directory.retry} />;
  if (!directory.data) return <p role="status">Loading batches…</p>;
  if (!writable.length)
    return (
      <p className="empty">
        You cannot add timetables for any batch this academic year. Ask someone
        who manages roles.
      </p>
    );
  const batches = chosen.filter((id) =>
    writable.some((b) => String(b.id) === id),
  );
  return (
    <form
      className="panel stack"
      onSubmit={async (event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        setError("");
        if (way === "type" && !batches.length) {
          setError("Choose at least one batch.");
          return;
        }
        setBusy(true);
        try {
          const made =
            way === "type"
              ? await api("documents", documentSummarySchema, {
                  kind: "timetable",
                  batches: batches.map(Number),
                  ...current,
                  days_off: daysOffWithin(current),
                })
              : await postFiles(
                  "documents",
                  form
                    .getAll("files")
                    .filter((f): f is File => f instanceof File && f.size > 0),
                  {
                    kind: "timetable",
                    ...(current.starts_on && {
                      starts_on: current.starts_on,
                      ends_on: current.ends_on,
                      days_off: daysOffWithin(current).join(","),
                    }),
                  },
                  documentSummarySchema,
                );
          updatePortalParams(
            { timetable: made.id, step: "check", batches: null },
            true,
          );
          window.scrollTo({ top: 0 });
        } catch (err) {
          setError(message(err));
          setBusy(false);
        }
      }}
    >
      <fieldset className="timetable-fieldset">
        <legend>How do you want to add it?</legend>
        <div className="timetable-ways">
          <label className="choice">
            <input
              type="radio"
              name="way"
              checked={way === "type"}
              onChange={() => setWay("type")}
            />
            <span>
              <strong>Type it in</strong>
              <small>Choose the batches, then add each class.</small>
            </span>
          </label>
          <label className="choice">
            <input
              type="radio"
              name="way"
              checked={way === "upload"}
              onChange={() => setWay("upload")}
            />
            <span>
              <strong>Upload a sheet</strong>
              <small>The portal reads the classes from a PDF or Excel.</small>
            </span>
          </label>
        </div>
      </fieldset>
      {both && (
        <label className="field">
          Academic year
          <select
            value={year}
            onChange={(e) => {
              setWanted(e.target.value === "next" ? "next" : "now");
              setChosen([]);
              setValues(null);
            }}
          >
            <option value="now">{years.now.period?.name} (this year)</option>
            <option value="next">{years.next.period?.name} (next year)</option>
          </select>
        </label>
      )}
      {way === "type" ? (
        <div className="field">
          <Picker
            label="Batches"
            nodes={batchNodes(writable)}
            selected={batches}
            onChange={setChosen}
            multiple
            placeholder="Choose one or more batches"
          />
        </div>
      ) : (
        <label className="field">
          Sheet
          <FileField
            name="files"
            multiple
            required
            accept=".pdf,.xlsx,application/pdf,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          />
          <span className="fine-print">
            Choose the PDF saved from the sheet, the .xlsx file, or both. With
            both, every class is compared. Photos and scans cannot be read.
          </span>
        </label>
      )}
      <DateFields
        values={current}
        onChange={setValues}
        period={period}
        optional={way === "upload"}
      />
      {error && (
        <p className="notice" role="alert">
          {error}
        </p>
      )}
      <div className="document-publish-actions">
        <button className="button primary" disabled={busy}>
          {busy
            ? "Saving…"
            : way === "type"
              ? "Continue to classes"
              : "Upload and read"}
        </button>
      </div>
    </form>
  );
}

function Draft({
  id,
  close,
}: {
  id: string;
  close: (publication: PublicationStatus, done?: string) => void;
}) {
  const { params } = usePortalLocation();
  const { doc, error, load, actionError, busy, run } = useDocument(
    id,
    timetableDetailSchema,
  );
  if (error) return <LoadError message={error} retry={() => void load()} />;
  if (!doc) return <p role="status">Opening the timetable…</p>;
  const editable = doc.status === "review";
  const asked = params.get("step");
  const step = steps.find((s) => s.id === asked)?.id ?? "check";
  const back = () => close(doc.published_at ? "published" : "drafts");
  return (
    <Frame
      title={doc.title}
      detail={
        <>
          {dates(doc.starts_on, doc.ends_on)}
          {doc.batches.length > 0 &&
            doc.batches.join(", ") !== doc.title &&
            ` · ${doc.batches.join(", ")}`}
          {doc.replaces_shown &&
            editable &&
            " · Students see the published timetable until you publish this one."}
          {!editable && doc.published_at && ` · ${STATE_LABEL[doc.state]}`}
        </>
      }
      step={editable ? step : undefined}
      ready={editable}
      back={back}
    >
      {actionError && (
        <p className="notice" role="alert">
          {actionError}
        </p>
      )}
      <ScanState doc={doc} reload={load} />
      {doc.rows &&
        doc.issues &&
        (!editable || step === "check" ? (
          <Classes doc={doc} editable={editable} busy={busy} run={run} />
        ) : step === "add" ? (
          <DraftDetails doc={doc} busy={busy} run={run} />
        ) : (
          <Publish
            doc={doc}
            busy={busy}
            run={run}
            reload={() => void load()}
            done={(told) => close("published", `Published. ${told}`)}
          />
        ))}
    </Frame>
  );
}

type Run = (
  action: string,
  body: unknown,
  quietly?: boolean,
) => Promise<TimetableDetail>;

/** The draft's batches with these added or left out. One that somebody else added meanwhile stays. */
async function batchesWith(
  doc: TimetableDetail,
  added: number[],
  dropped: number[],
) {
  const now = await api(`documents/${doc.id}`, timetableDetailSchema).catch(
    () => doc,
  );
  return [
    ...new Set([
      ...now.context.batches.filter((b) => !dropped.includes(b)),
      ...added,
    ]),
  ];
}

function DraftDetails({
  doc,
  busy,
  run,
}: {
  doc: TimetableDetail;
  busy: boolean;
  run: Run;
}) {
  const directory = useRoute("timetables", timetableDirectorySchema);
  const [saved] = useState<Values>({
    starts_on: doc.starts_on ?? "",
    ends_on: doc.ends_on ?? "",
    days_off: doc.context.days_off,
  });
  const [values, setValues] = useState(saved);
  const [chosen, setChosen] = useState(doc.context.batches.map(String));
  const [title, setTitle] = useState(doc.title);
  const next = directory.data?.next?.batches ?? [];
  // A timetable is for the batches of one academic year.
  const known = next.some((b) => doc.context.batches.includes(b.id))
    ? next
    : (directory.data?.batches ?? []);
  // A sheet is for whichever year its dates are in, so the dates of every open year can be chosen.
  const years = [
    directory.data?.period,
    directory.data?.next?.period,
    doc.period,
  ].filter((year): year is Period => !!year);
  const period = doc.typed
    ? doc.period
    : (years.find(
        (y) => y.starts <= values.starts_on && values.starts_on <= y.ends,
      ) ?? years[0]);
  const limits =
    doc.typed || !years.length
      ? doc.period
      : {
          starts: years.map((y) => y.starts).sort()[0],
          ends: years.map((y) => y.ends).sort()[years.length - 1],
        };
  return (
    <form
      className="panel stack"
      onSubmit={async (event) => {
        event.preventDefault();
        const before = doc.context.batches;
        const now = chosen.map(Number);
        const added = now.filter((b) => !before.includes(b));
        const dropped = before.filter((b) => !now.includes(b));
        await run("details", {
          ...changedFields(saved, {
            ...values,
            days_off: daysOffWithin(values),
          }),
          ...(title !== doc.title && { title }),
          ...(added.length + dropped.length > 0 && {
            batches: await batchesWith(doc, added, dropped),
          }),
        }).then(
          () => updatePortalParams({ step: "check" }),
          () => {},
        );
      }}
    >
      {doc.typed && (
        <div className="field">
          <Picker
            label="Batches"
            nodes={batchNodes(
              known.filter((b) => b.can_write || chosen.includes(String(b.id))),
            )}
            selected={chosen}
            onChange={setChosen}
            multiple
            disabled={!known.length}
            placeholder="Choose one or more batches"
          />
          <span className="fine-print">
            Leaving a batch out also removes its classes from this draft.
          </span>
        </div>
      )}
      <DateFields
        values={values}
        onChange={setValues}
        period={period}
        limits={limits}
      />
      <label className="field">
        Name (only staff see it)
        <input
          required
          maxLength={200}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
      </label>
      <div className="document-publish-actions">
        <button
          className="button primary"
          disabled={busy || (doc.typed && !chosen.length)}
        >
          Save and check classes
        </button>
      </div>
    </form>
  );
}

function Classes({
  doc,
  editable,
  busy,
  run,
}: {
  doc: TimetableDetail;
  editable: boolean;
  busy: boolean;
  run: Run;
}) {
  const [focus, setFocus] = useState<Source>(null);
  const [asking, setAsking] = useState<Asking | null>(null);
  const [editing, setEditing] = useState<Row | { day: number } | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const rows = [...(doc.rows ?? [])].sort((a, b) =>
    `${a.day}${a.start}${a.end}`.localeCompare(`${b.day}${b.start}${b.end}`),
  );
  // Names the portal could not match are asked about once, in their own panel.
  const issues = (doc.issues ?? []).filter(
    (i) => !i.code.startsWith("unmapped_"),
  );
  const settle = issues.filter((i) => i.level !== "note" && !i.resolution);
  const flagged = new Map(settle.map((i) => [i.row, i.message]));
  const days = WEEKDAYS.map((name, day) => ({ name, day })).filter(
    ({ day }) => day < 5 || rows.some((r) => r.day === day),
  );
  const next = [0, 1, 2, 3, 4].find((d) => !rows.some((r) => r.day === d)) ?? 0;

  function remove(row: Row) {
    if (row.excluded)
      return void run("exclude", { key: row.key, reason: null }).catch(
        () => {},
      );
    if (row.key.startsWith("m"))
      return void run("exclude", { key: row.key, reason: "" }).then(
        () => heading.current?.focus(),
        () => {},
      );
    setAsking({
      heading: "Leave this class out",
      body: `${row.subject} on ${WEEKDAYS[row.day ?? 0]} will not be published.`,
      required: true,
      confirm: "Leave out",
      run: (reason) => run("exclude", { key: row.key, reason }),
    });
  }

  const list = (
    <section className="panel" aria-labelledby="timetable-classes-heading">
      <div className="document-section-head">
        <h3 id="timetable-classes-heading" ref={heading} tabIndex={-1}>
          Every week ·{" "}
          {rows.filter((r) => !r.excluded).length === 1
            ? "1 class"
            : `${rows.filter((r) => !r.excluded).length} classes`}
        </h3>
        {editable && (
          <button
            type="button"
            className="button primary"
            onClick={() => setEditing({ day: next })}
          >
            <Plus size={16} aria-hidden="true" /> Add class
          </button>
        )}
      </div>
      {days.map(({ name, day }) => {
        const classes = rows.filter((r) => r.day === day);
        if (!classes.length && !editable) return null;
        return (
          <div key={name} className="my-day timetable-day">
            <div className="document-section-head">
              <h4>{name}</h4>
              {editable && (
                <button
                  type="button"
                  className="text-button"
                  aria-label={`Add a class on ${name}`}
                  onClick={() => setEditing({ day })}
                >
                  Add
                </button>
              )}
            </div>
            {!classes.length ? (
              <p className="muted small">No classes</p>
            ) : (
              <ul>
                {classes.map((r) => (
                  <li
                    key={r.key}
                    className={r.excluded ? "row-excluded" : undefined}
                  >
                    <span className="my-time">
                      {r.start}–{r.end}
                    </span>
                    <div>
                      <strong>{classTitle(r.subject, r.kind)}</strong>
                      <span className="muted small timetable-where">
                        {r.rooms?.length
                          ? `Room ${r.rooms.join(", ")}`
                          : "Room to be announced"}{" "}
                        · {who(r.groups ?? [], doc)}
                      </span>
                      {flagged.has(r.key) && (
                        <span className="room-overlap small">
                          {flagged.get(r.key)}
                        </span>
                      )}
                      {r.excluded && (
                        <span className="muted small">
                          Left out: {r.excluded.reason}
                        </span>
                      )}
                    </div>
                    <div className="document-row-actions">
                      {r.source && editable && (
                        <button
                          type="button"
                          className="button"
                          aria-label={`Show ${r.subject} on ${name} in the sheet`}
                          onClick={() => setFocus(r.source ?? null)}
                        >
                          Show in sheet
                        </button>
                      )}
                      {editable && !r.excluded && (
                        <button
                          type="button"
                          className="button"
                          aria-label={`Edit ${r.subject} on ${name}`}
                          onClick={() => setEditing(r)}
                        >
                          Edit
                        </button>
                      )}
                      {editable && (
                        <button
                          type="button"
                          className="button"
                          disabled={busy}
                          aria-label={`${r.excluded ? "Put back" : "Remove"} ${r.subject} on ${name}`}
                          onClick={() => remove(r)}
                        >
                          {r.excluded ? "Put back" : "Remove"}
                        </button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </section>
  );

  return (
    <>
      {editable && !doc.typed && <Names doc={doc} busy={busy} run={run} />}
      {editable &&
        (doc.typed
          ? settle.length > 0
          : issues.some((i) => i.level !== "note")) && (
          <Issues
            issues={issues}
            editable
            show={(issue) => setFocus(issue.source ?? null)}
            resolve={(issue) =>
              issue.resolution
                ? void run("resolve", { issue: issue.id, reason: null }).catch(
                    () => {},
                  )
                : issue.level === "warning"
                  ? void run("resolve", { issue: issue.id, reason: "" }).catch(
                      () => {},
                    )
                  : setAsking(settling(issue, run))
            }
            action={(issue) => (
              <Fix
                issue={issue}
                doc={doc}
                run={run}
                edit={(row) => setEditing(row)}
              />
            )}
          />
        )}
      {doc.typed || !editable ? (
        list
      ) : (
        <div className="document-workspace">
          {list}
          <SourceDocument doc={doc} focus={focus} />
        </div>
      )}
      {editable && (
        <div className="document-publish-actions">
          <button
            type="button"
            className="button primary"
            disabled={!rows.some((r) => !r.excluded)}
            onClick={() => {
              updatePortalParams({ step: "publish" });
              window.scrollTo({ top: 0 });
            }}
          >
            Continue to publish
          </button>
          <span className="fine-print">
            Your draft is saved. You can leave and come back to it.
          </span>
        </div>
      )}
      {asking && <ReasonDialog {...asking} close={() => setAsking(null)} />}
      {editing && (
        <ClassEditor
          doc={doc}
          row={"key" in editing ? editing : null}
          day={editing.day ?? 0}
          close={() => setEditing(null)}
          save={(key, values, reason) => run("rows", { key, values, reason })}
        />
      )}
    </>
  );
}

/** Who a class is for, without repeating the batch when the timetable has only one. */
function who(groups: Group[], doc: TimetableDetail) {
  if (groups[0]?.batch_id === undefined)
    return groups.map(groupLabel).join(", ");
  return groups
    .map((g) =>
      doc.batches.length === 1 ? g.group || "Whole batch" : groupLabel(g),
    )
    .join(", ");
}

/** The button that puts an issue right, where one press or one form does it. */
function Fix({
  issue,
  doc,
  run,
  edit,
}: {
  issue: Issue;
  doc: TimetableDetail;
  run: Run;
  edit: (row: Row) => void;
}) {
  const row = doc.rows?.find((r) => r.key === issue.row);
  if (row)
    return (
      <button type="button" className="button" onClick={() => edit(row)}>
        Edit class
      </button>
    );
  if (issue.code === "missing_dates" || issue.code === "outside_year")
    return (
      <button
        type="button"
        className="button"
        onClick={() => updatePortalParams({ step: "add" })}
      >
        Choose dates
      </button>
    );
  const refused = issue.code.match(/^no_permission_(.*)$/)?.[1];
  if (refused === undefined) return null;
  return (
    <button
      type="button"
      className="button"
      onClick={async () =>
        void run(
          "details",
          doc.typed
            ? { batches: await batchesWith(doc, [], [Number(refused)]) }
            : { left_out: [...doc.context.left_out, refused] },
        ).catch(() => {})
      }
    >
      Leave this batch out
    </button>
  );
}

/** Names in a sheet that the portal could not match, and every match under a fold. */
function Names({
  doc,
  busy,
  run,
}: {
  doc: TimetableDetail;
  busy: boolean;
  run: Run;
}) {
  const mapping = doc.mapping;
  // A name stays listed after an answer, so the choice does not vanish under the reader's cursor.
  const asked = useRef(new Set<string>());
  if (!mapping) return null;
  const entries = (["batch", "group", "subject"] as const).flatMap((kind) =>
    Object.entries(mapping[kind]).map(([key, entry]) => ({
      kind,
      key,
      entry,
    })),
  );
  for (const { kind, key, entry } of entries)
    if (kind !== "subject" && !entry.id) asked.current.add(`${kind}:${key}`);
  const open = entries.filter((e) => asked.current.has(`${e.kind}:${e.key}`));
  const rest = entries.filter((e) => !asked.current.has(`${e.kind}:${e.key}`));
  const field = ({ kind, key, entry }: (typeof entries)[number]) => {
    const choices =
      kind === "batch"
        ? doc.options.batches
        : kind === "group"
          ? doc.options.groups.filter((g) => g.batch_id === entry.batch_id)
          : doc.options.subjects;
    return (
      <div key={`${kind}:${key}`} className="timetable-name">
        <label className="field">
          {kind === "batch"
            ? `Which batch is “${entry.label}”?`
            : kind === "group"
              ? `Which lab group is “${entry.label}”?`
              : `Subject “${entry.label}”`}
          <select
            value={entry.id ?? ""}
            disabled={busy || (kind === "group" && !entry.batch_id)}
            aria-invalid={kind !== "subject" && !entry.id}
            onChange={(e) =>
              void run("map", {
                kind,
                label: key,
                target: e.target.value ? Number(e.target.value) : null,
              }).catch(() => {})
            }
          >
            <option value="">
              {kind === "subject"
                ? "No link"
                : kind === "group" && !entry.batch_id
                  ? "Choose its batch first"
                  : choices.length
                    ? "Choose…"
                    : "This batch has no lab groups"}
            </option>
            {entry.id && !choices.some((o) => o.id === entry.id) && (
              <option value={entry.id}>Another batch</option>
            )}
            {choices.map((o) => (
              <option key={o.id} value={o.id}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
        {kind === "batch" && (
          <button
            type="button"
            className="text-button"
            disabled={busy}
            aria-label={`Leave out ${entry.label}`}
            onClick={() =>
              void run("details", {
                left_out: [...doc.context.left_out, key],
              }).catch(() => {})
            }
          >
            Leave out
          </button>
        )}
      </div>
    );
  };
  return (
    <section className="panel" aria-labelledby="timetable-names-heading">
      <h3 id="timetable-names-heading">Names in the sheet</h3>
      {open.length > 0 ? (
        <>
          <p className="fine-print">
            The portal has no batch or lab group with these names. Your answers
            are remembered for the next sheet.
          </p>
          <div className="document-mapping">{open.map(field)}</div>
        </>
      ) : (
        <p className="fine-print">Every batch and lab group was matched.</p>
      )}
      {doc.left_out.length > 0 && (
        <ul className="timetable-days-off">
          {doc.left_out.map((b) => (
            <li key={b.key}>
              {b.label} is left out
              <button
                type="button"
                className="text-button"
                disabled={busy}
                onClick={() =>
                  void run("details", {
                    left_out: doc.context.left_out.filter((k) => k !== b.key),
                  }).catch(() => {})
                }
              >
                Put back
              </button>
            </li>
          ))}
        </ul>
      )}
      {rest.length > 0 && (
        <details>
          <summary>See how the other names were matched</summary>
          <div className="document-mapping">{rest.map(field)}</div>
        </details>
      )}
    </section>
  );
}

const sameGroup = (a: Group, b: Group) =>
  a.batch_id === undefined
    ? a.batch === b.batch && a.group === b.group
    : a.batch_id === b.batch_id && a.lab_id === b.lab_id;

function ClassEditor({
  doc,
  row,
  day,
  close,
  save,
}: {
  doc: TimetableDetail;
  row: Row | null;
  day: number;
  close: () => void;
  save: (key: string, values: unknown, reason: string) => Promise<unknown>;
}) {
  const id = useId();
  const options = doc.timetable_rows;
  const batches = [...new Set(options.map((g) => g.batch))];
  const whole = options.filter((g) => !g.group);
  const [chosen, setChosen] = useState<Group[]>(
    row?.groups?.filter((g) => !g.gone) ?? (whole.length === 1 ? whole : []),
  );
  const [opened] = useState({
    day: row?.day ?? day,
    start: row?.start ?? "",
    end: row?.end ?? "",
    subject: row?.subject ?? "",
    kind: row?.kind ?? "Lecture",
    rooms: row?.rooms?.join(", ") ?? "",
    reason: "",
  });
  const [fields, setFields] = useState(opened);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [busy, setBusy] = useState(false);
  const first = useRef<HTMLSelectElement>(null);
  const again = useRef(false);
  // What a sheet says keeps a reason beside every correction; a typed class does not need one.
  const read = !!row && !row.key.startsWith("m");
  const has = (g: Group) => chosen.some((c) => sameGroup(c, g));
  const covered = (g: Group) =>
    !!g.group && chosen.some((c) => c.batch === g.batch && !c.group);
  const set = (change: Partial<typeof fields>) =>
    setFields((current) => ({ ...current, ...change }));
  const values = (from: typeof fields, groups: Group[]) => ({
    day: from.day,
    start: from.start,
    end: from.end,
    subject: from.subject,
    kind: from.kind,
    rooms: from.rooms
      .split(/[,&]/)
      .map((r) => r.trim())
      .filter(Boolean),
    groups: groups.map((g) =>
      g.batch_id === undefined
        ? { batch: g.batch, group: g.group }
        : { batch_id: g.batch_id, lab_id: g.lab_id ?? null },
    ),
  });

  return (
    <Dialog heading="timetable-class-heading" onDismiss={close}>
      <h2 id="timetable-class-heading">{row ? "Edit class" : "Add class"}</h2>
      {saved && (
        <p className="muted" role="status">
          {saved}
        </p>
      )}
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setError("");
          setSaved("");
          if (!chosen.length) {
            setError("Choose who the class is for.");
            return;
          }
          const entered = values(fields, chosen);
          const changes = row
            ? changedFields(values(opened, row.groups ?? []), entered)
            : entered;
          if (!Object.keys(changes).length) return close();
          setBusy(true);
          try {
            await save(row?.key ?? "new", changes, fields.reason);
            if (!again.current) return close();
            setSaved(
              `Added ${fields.subject} on ${WEEKDAYS[fields.day]}, ${fields.start}–${fields.end}.`,
            );
            // The next class usually starts when this one ends.
            set({ start: fields.end, end: "", subject: "", rooms: "" });
            setBusy(false);
            first.current?.focus();
          } catch (err) {
            setError(message(err));
            setBusy(false);
          }
        }}
      >
        <div className="timetable-when">
          <label className="field">
            Day
            <select
              ref={first}
              data-initial-focus
              value={fields.day}
              onChange={(e) => set({ day: Number(e.target.value) })}
            >
              {WEEKDAYS.map((name, i) => (
                <option key={name} value={i}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Starts
            <input
              type="time"
              required
              value={fields.start}
              onChange={(e) => set({ start: e.target.value })}
            />
          </label>
          <label className="field">
            Ends
            <input
              type="time"
              required
              value={fields.end}
              onChange={(e) => set({ end: e.target.value })}
            />
          </label>
        </div>
        <div className="document-editor-grid">
          <label className="field">
            Subject
            <input
              required
              maxLength={120}
              list={`${id}-subjects`}
              value={fields.subject}
              onChange={(e) => set({ subject: e.target.value })}
            />
          </label>
          <label className="field">
            Type
            <input
              required
              maxLength={20}
              list={`${id}-kinds`}
              value={fields.kind}
              onChange={(e) => set({ kind: e.target.value })}
            />
          </label>
          <label className="field">
            Room (optional)
            <input
              value={fields.rooms}
              placeholder="601, or 605, 606"
              onChange={(e) => set({ rooms: e.target.value })}
            />
          </label>
          <datalist id={`${id}-subjects`}>
            {doc.options.subjects.map((s) => (
              <option key={s.id} value={s.name}>
                {s.label}
              </option>
            ))}
          </datalist>
          <datalist id={`${id}-kinds`}>
            {["Lecture", "Tutorial", "Lab", "Class"].map((kind) => (
              <option key={kind} value={kind} />
            ))}
          </datalist>
        </div>
        <fieldset className="class-groups">
          <legend>Who has this class?</legend>
          {batches.map((batch) => (
            <div key={batch} role="group" aria-label={batch}>
              <strong>{batch}</strong>
              <div>
                {options
                  .filter((g) => g.batch === batch)
                  .map((g) => (
                    <label key={g.group} className="choice">
                      <input
                        type="checkbox"
                        checked={has(g) || covered(g)}
                        disabled={covered(g)}
                        onChange={(e) =>
                          setChosen(
                            e.target.checked
                              ? [
                                  ...chosen.filter(
                                    (c) => g.group || c.batch !== g.batch,
                                  ),
                                  g,
                                ]
                              : chosen.filter((c) => !sameGroup(c, g)),
                          )
                        }
                      />
                      <span>{g.group || "Whole batch"}</span>
                    </label>
                  ))}
              </div>
            </div>
          ))}
        </fieldset>
        {read && (
          <label className="field">
            Why does it differ from the sheet? (kept in the activity log)
            <textarea
              required
              maxLength={500}
              value={fields.reason}
              onChange={(e) => set({ reason: e.target.value })}
            />
          </label>
        )}
        {error && (
          <p className="notice" role="alert">
            {error}
          </p>
        )}
        <div className="document-publish-actions timetable-class-actions">
          <button
            className="button primary"
            disabled={busy}
            onClick={() => (again.current = false)}
          >
            Save
          </button>
          {!row && (
            <button
              className="button"
              disabled={busy}
              onClick={() => (again.current = true)}
            >
              Save and add another
            </button>
          )}
          <button type="button" className="button" onClick={close}>
            {saved ? "Done" : "Cancel"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

/** What was on screen when somebody pressed Publish. Anything else changing needs another look. */
function reviewed(doc: TimetableDetail) {
  return JSON.stringify([
    doc.rows,
    doc.batches,
    doc.starts_on,
    doc.ends_on,
    doc.context.days_off,
    doc.covers,
  ]);
}

function Publish({
  doc,
  busy,
  run,
  reload,
  done,
}: {
  doc: TimetableDetail;
  busy: boolean;
  run: Run;
  reload: () => void;
  done: (told: string) => void;
}) {
  const { data, error, retry } = useRoute(
    `documents/${doc.id}/plan`,
    timetablePlanSchema,
  );
  const person = asking() || 0;
  const draft = `timetable-note:${doc.id}`;
  // A note whose own save failed waits on this device.
  const [note, setNote] = useState(() => {
    const words = person ? draftOf(draft, person, "")?.note : null;
    return typeof words === "string" ? words : doc.context.note;
  });
  const [problem, setProblem] = useState("");
  const kept = useRef(doc.context.note);
  /** Save the note. Tells whether the rest of the timetable is still what was on screen. */
  async function keep(quietly = false) {
    const before = kept.current;
    kept.current = note.trim();
    try {
      const next = await run("details", { note }, quietly);
      keepDraft(draft, person, null);
      const same = reviewed(next) === reviewed(doc);
      if (!same) {
        setProblem(
          "Someone else changed this timetable, or published another one for the same batches, while it was open here. Check it again, then publish.",
        );
        retry();
      }
      return { next, same };
    } catch (err) {
      kept.current = before;
      if (person) keepDraft(draft, person, { note });
      throw err;
    }
  }
  // The note saves itself, also for those who cannot publish and when another step is opened.
  const leave = () => {
    const changed = note.trim() !== kept.current;
    if (changed) void keep(true).catch(() => {});
    return changed;
  };
  const leaving = useRef(leave);
  useEffect(() => {
    leaving.current = leave;
  });
  useEffect(() => {
    // Closing the tab is too quick for that, so the browser asks while the note is saved.
    const closing = (event: BeforeUnloadEvent) => {
      if (leaving.current()) event.preventDefault();
    };
    window.addEventListener("beforeunload", closing);
    return () => {
      window.removeEventListener("beforeunload", closing);
      leaving.current();
    };
  }, []);
  if (error) return <LoadError message={error} retry={retry} />;
  if (!data) return <p role="status">Checking who is affected…</p>;
  const { plan } = data;
  const open = (doc.open_blocking ?? 0) + (doc.open_warnings ?? 0);
  const told = plan.notify
    ? `${students(plan.notify)} will be notified.`
    : plan.batches.some((b) => b.changed)
      ? "The batches have no students yet, so no one is notified."
      : "Nobody’s classes change, so no one is notified.";

  async function publish() {
    setProblem("");
    try {
      let current = doc;
      if (note.trim() !== doc.context.note) {
        const { next, same } = await keep();
        if (!same) return;
        current = next;
      }
      await run("publish", { fingerprint: current.fingerprint });
      done(told);
    } catch {
      // The reason is shown above; the draft may have moved on, so read it again.
      reload();
      retry();
    }
  }
  return (
    <section
      className="panel stack"
      aria-labelledby="timetable-publish-heading"
    >
      <h3 id="timetable-publish-heading">Ready to publish?</h3>
      <dl className="timetable-summary">
        <div>
          <dt>Batches</dt>
          <dd>
            {plan.batches.length
              ? plan.batches.map((b) => (
                  <span key={b.id}>
                    {b.label} · {students(b.students)}
                    {!b.changed && " · nothing changes"}
                  </span>
                ))
              : "None"}
          </dd>
        </div>
        <div>
          <dt>Dates</dt>
          <dd>
            <span>
              {dates(doc.starts_on, doc.ends_on)}, {plan.classes}{" "}
              {plan.classes === 1 ? "class" : "classes"} every week
            </span>
            {doc.context.days_off.length > 0 && (
              <span>
                No classes on{" "}
                {doc.context.days_off
                  .map((d) => dateLabel(d, { day: "numeric", month: "short" }))
                  .join(", ")}
              </span>
            )}
          </dd>
        </div>
        <div>
          <dt>Replaces</dt>
          <dd>
            {plan.replaces.length
              ? plan.replaces.map((r) => (
                  <span key={r.title + r.starts_on}>
                    {r.batches.join(", ")}: the timetable for{" "}
                    {dates(r.starts_on, r.ends_on)}, only on the dates above
                  </span>
                ))
              : "Nothing. These batches have no timetable on these dates."}
          </dd>
        </div>
        <div>
          <dt>Notifies</dt>
          <dd>
            {plan.notify
              ? students(plan.notify)
              : plan.batches.some((b) => b.changed)
                ? "No one. The batches have no students yet."
                : "No one. Nobody’s classes change."}
          </dd>
        </div>
      </dl>
      <label className="field">
        Note to students (optional)
        <textarea
          maxLength={1000}
          value={note}
          placeholder="For example: Thursday’s lab moves to room 605."
          onChange={(e) => setNote(e.target.value)}
          onBlur={leave}
        />
        <span className="fine-print">
          Shown above their classes and in the notification.
        </span>
      </label>
      {problem && (
        <p className="notice" role="alert">
          {problem}
        </p>
      )}
      {open > 0 && (
        <p className="notice" role="status">
          {open === 1 ? "One problem needs" : `${open} problems need`} an answer
          first.{" "}
          <button
            type="button"
            className="text-button"
            onClick={() => updatePortalParams({ step: "check" })}
          >
            Go to classes
          </button>
        </p>
      )}
      {!doc.can_publish && (
        <p className="notice" role="status">
          You can prepare this timetable but not publish it. It is saved under
          Unpublished, where someone who publishes for{" "}
          {plan.batches.length === 1 ? "this batch" : "these batches"} can open
          it.
        </p>
      )}
      <div className="document-publish-actions">
        <button
          type="button"
          className="button primary"
          disabled={busy || open > 0 || !doc.can_publish || !plan.classes}
          onClick={() => void publish()}
        >
          {busy
            ? "Publishing…"
            : plan.notify
              ? "Publish and notify"
              : "Publish"}
        </button>
      </div>
    </section>
  );
}
