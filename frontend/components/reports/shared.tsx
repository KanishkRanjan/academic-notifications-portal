"use client";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { ZodType } from "zod";
import { ArrowLeft } from "lucide-react";
import { api } from "../../lib/api";
import { errorMessage } from "../../lib/academic";
import {
  routeId,
  updatePortalParams,
  usePortalLocation,
} from "../../lib/portal-location";
import { choicesSchema, plural, type Choices } from "../../lib/reports";
import { LoadError } from "../interaction";
import { Picker } from "../picker";

type Loaded<T> = {
  data: T | null;
  error: string;
  busy: boolean;
  reload: () => Promise<void>;
};

/** Load a report. The previous one stays on screen while a new one loads. */
export function useReport<T>(route: string, schema: ZodType<T>): Loaded<T> {
  const [state, setState] = useState<{
    route: string;
    data: T | null;
    error: string;
    busy: boolean;
  }>({ route: "", data: null, error: "", busy: true });
  const latest = useRef(0);
  async function reload() {
    const request = ++latest.current;
    setState((s) => ({ ...s, busy: true, error: "" }));
    try {
      const data = await api(route, schema);
      if (request === latest.current)
        setState({ route, data, error: "", busy: false });
    } catch (err) {
      if (request === latest.current)
        setState({ route, data: null, error: errorMessage(err), busy: false });
    }
  }
  useEffect(() => {
    void reload();
    return () => {
      latest.current++;
    };
  }, [route]);
  return { ...state, reload };
}

export function Loading({
  report,
  children,
}: {
  report: Loaded<unknown>;
  children: ReactNode;
}) {
  if (report.error)
    return (
      <LoadError message={report.error} retry={() => void report.reload()} />
    );
  if (!report.data) return <p role="status">Loading the report…</p>;
  return (
    <div className={report.busy ? "report-stale" : ""} aria-busy={report.busy}>
      {children}
    </div>
  );
}

const PERIODS = [
  { id: "year", label: "This academic year" },
  { id: "30", label: "Last 30 days" },
  { id: "7", label: "Last 7 days" },
  { id: "all", label: "Any time" },
];

/** The filters shared by every post and student list. They live in the page address. */
export function useFilters() {
  const { params } = usePortalLocation();
  const query = new URLSearchParams();
  for (const key of ["since", "batch", "kind"]) {
    const value = params.get(key);
    // "none" is a batch filter only forms and polls use.
    if (value && value !== "none") query.set(key, value);
  }
  return query.size ? `?${query}` : "";
}

export function Filters() {
  const { params } = usePortalLocation();
  const choices = useReport<Choices>("reports/choices", choicesSchema);
  const batches = choices.data?.batches ?? [];
  const several = new Set(batches.map((b) => b.period)).size > 1;
  return (
    <div className="report-filters">
      <label className="field">
        Posted
        <select
          value={params.get("since") ?? "year"}
          onChange={(e) =>
            updatePortalParams({
              since: e.target.value === "year" ? null : e.target.value,
            })
          }
        >
          {PERIODS.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
        </select>
      </label>
      <Picker
        label="Batch"
        nodes={[
          { value: "all", label: "All batches" },
          ...batches.map((b) => ({
            value: String(b.id),
            label: b.label,
            hint: several ? b.period : undefined,
          })),
        ]}
        selected={[String(routeId(params, "batch") ?? "all")]}
        onChange={([value]) =>
          updatePortalParams({ batch: value === "all" ? null : value })
        }
      />
      <label className="field">
        Type of post
        <select
          value={params.get("kind") ?? ""}
          onChange={(e) => updatePortalParams({ kind: e.target.value || null })}
        >
          <option value="">All types</option>
          {choices.data?.kinds.map((k) => (
            <option key={k.id} value={k.id}>
              {k.label}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}

export function percent(part: number, whole: number) {
  return whole ? Math.round((part / whole) * 100) : 0;
}

/** One share as a thin bar. The number is always written beside it. */
export function ShareBar({
  part,
  whole,
  label,
}: {
  part: number;
  whole: number;
  label: string;
}) {
  return (
    <div className="share" title={`${label}: ${part} of ${whole}`}>
      <span className="share-label">
        {label}{" "}
        <strong>{whole ? `${percent(part, whole)}%` : "None sent"}</strong>
      </span>
      <span className="share-track" aria-hidden="true">
        <span style={{ width: `${percent(part, whole)}%` }} />
      </span>
    </div>
  );
}

export function Stat({
  value,
  label,
  hint,
}: {
  value: string | number;
  label: string;
  hint?: string;
}) {
  return (
    <div className="report-stat">
      <dt>{label}</dt>
      <dd>
        {typeof value === "number" ? value.toLocaleString("en-IN") : value}
        {hint && <small>{hint}</small>}
      </dd>
    </div>
  );
}

/** A name that opens the student's own report, with their roll number and batch under it. */
export function StudentName({
  person,
  hideBatch = false,
}: {
  person: {
    user_id: number;
    name: string;
    username: string;
    registration: string;
    batch: string;
  };
  hideBatch?: boolean;
}) {
  return (
    <>
      <button
        type="button"
        className="text-button report-name"
        onClick={() =>
          updatePortalParams({
            tab: "students",
            student: String(person.user_id),
            notice: null,
            edition: null,
            form: null,
            poll: null,
          })
        }
      >
        {person.name}
      </button>
      <small>
        {[person.registration || person.username, !hideBatch && person.batch]
          .filter(Boolean)
          .join(" · ")}
      </small>
    </>
  );
}

/** Which list is showing, with how many are in each. */
export function ListChoice<T extends string>({
  label,
  options,
  selected,
  onSelect,
}: {
  label: string;
  options: { id: T; label: string; count: number }[];
  selected: T;
  onSelect: (id: T) => void;
}) {
  return (
    <div className="list-choice" role="group" aria-label={label}>
      {options.map((o) => (
        <button
          type="button"
          key={o.id}
          aria-pressed={o.id === selected}
          onClick={() => onSelect(o.id)}
        >
          {o.label} <span>{o.count.toLocaleString("en-IN")}</span>
        </button>
      ))}
    </div>
  );
}

export function matches(
  person: { name: string; username: string; registration: string },
  term: string,
) {
  return `${person.name} ${person.username} ${person.registration}`
    .toLowerCase()
    .includes(term.trim().toLowerCase());
}

const PAGE = 50;

/** Show long lists a page at a time. Starts again when `reset` changes. */
export function usePage<T>(rows: T[], reset: string) {
  const [shown, setShown] = useState({ reset, count: PAGE });
  const count = shown.reset === reset ? shown.count : PAGE;
  return {
    rows: rows.slice(0, count),
    more: rows.length > count && (
      <button
        type="button"
        className="button report-more"
        onClick={() => setShown({ reset, count: count + PAGE })}
      >
        Show {plural(Math.min(PAGE, rows.length - count), "more", "more")} of{" "}
        {rows.length.toLocaleString("en-IN")}
      </button>
    ),
  };
}

/** The heading of one post, student, form or poll, which takes focus so keyboard users start here. */
export function DetailHeading({
  title,
  back,
  close,
  children,
}: {
  title: string;
  back: string;
  close: () => void;
  children?: ReactNode;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  return (
    <header className="report-heading">
      <button type="button" className="text-button" onClick={close}>
        <ArrowLeft size={16} aria-hidden="true" /> {back}
      </button>
      <h2 ref={heading} tabIndex={-1}>
        {title}
      </h2>
      {children}
    </header>
  );
}
