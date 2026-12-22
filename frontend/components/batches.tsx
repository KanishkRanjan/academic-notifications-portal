"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { ArrowRightLeft, Search, Undo2 } from "lucide-react";
import { api } from "../lib/api";
import {
  batchDirectorySchema,
  batchStudentsSchema,
  errorMessage,
  moveCheckSchema,
  movedSchema,
  recentMovesSchema,
  undoneSchema,
  type AcademicData,
  type BatchDirectory,
  type BatchStudent,
  type MoveCheck,
  type RecentMove,
} from "../lib/academic";
import {
  updatePortalParams,
  usePortalLocation,
  usePortalTab,
} from "../lib/portal-location";
import { Dialog, LoadError, SectionTabs } from "./interaction";
import { Picker, singleValue, type PickerNode } from "./picker";
import { AnnualRollover, ScheduledChanges } from "./roster";

type Outcome = NonNullable<BatchStudent["status"]>;

const statusBadge: Partial<Record<Outcome, string>> = {
  repeat: "Repeating",
  leave: "On leave",
  defer: "Deferred",
  withdraw: "Withdrawn",
  graduate: "Graduated",
};

const outcomes: { value: Outcome; label: string }[] = [
  { value: "active", label: "Move to a batch or lab group" },
  { value: "repeat", label: "Repeat a year" },
  { value: "leave", label: "Put on leave" },
  { value: "defer", label: "Defer" },
  { value: "withdraw", label: "Record as withdrawn" },
  { value: "graduate", label: "Record as graduated" },
];

function people(count: number) {
  return `${count} ${count === 1 ? "student" : "students"}`;
}

export function BatchesPage({
  data,
  changed,
}: {
  data: AcademicData;
  changed: () => Promise<void>;
}) {
  const [view, setView] = usePortalTab(
    "batches",
    ["students", "moves", "annual", "scheduled"] as const,
    "students",
  );
  return (
    <SectionTabs
      label="Batches"
      items={[
        { id: "students", label: "Students" },
        { id: "moves", label: "Recent moves" },
        { id: "annual", label: "Annual rollover" },
        { id: "scheduled", label: "Scheduled changes" },
      ]}
      selected={view}
      onSelect={(next) => setView(next, ["batch"])}
    >
      {view === "students" ? (
        <BatchStudents timeZone={data.time_zone} changed={changed} />
      ) : view === "moves" ? (
        <RecentMoves timeZone={data.time_zone} changed={changed} />
      ) : view === "annual" ? (
        <AnnualRollover data={data} changed={changed} />
      ) : (
        <ScheduledChanges data={data} changed={changed} />
      )}
    </SectionTabs>
  );
}

function BatchStudents({
  timeZone,
  changed,
}: {
  timeZone: string;
  changed: () => Promise<void>;
}) {
  const { params } = usePortalLocation();
  const chosen = params.get("batch");
  const [directory, setDirectory] = useState<BatchDirectory | null>(null);
  const [query, setQuery] = useState("");
  const [list, setList] = useState<{
    key: string;
    total: number;
    students: BatchStudent[];
  } | null>(null);
  const [selected, setSelected] = useState<BatchStudent[]>([]);
  const [moving, setMoving] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const loadDirectory = useCallback(async () => {
    try {
      setDirectory(await api("roster/batches", batchDirectorySchema));
      setError("");
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }, []);
  useEffect(() => {
    void loadDirectory();
  }, [loadDirectory]);

  const batches = directory?.batches ?? [];
  const batch =
    batches.find((item) => String(item.id) === chosen) ??
    batches.find((item) => item.students > 0) ??
    batches[0];
  const unplaced = chosen === "none" && !!directory?.unplaced;
  const term = query.trim();
  const source = term
    ? `q=${encodeURIComponent(term)}`
    : unplaced
      ? "unplaced=1"
      : batch
        ? `batch=${batch.id}`
        : "";

  const loadStudents = useCallback(async (from: string) => {
    if (!from) return;
    try {
      const found = await api(`roster/students?${from}`, batchStudentsSchema);
      setList({ key: from, ...found });
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }, []);
  useEffect(() => {
    const timer = setTimeout(() => void loadStudents(source), term ? 250 : 0);
    return () => clearTimeout(timer);
  }, [source, term, loadStudents]);

  if (error)
    return (
      <LoadError
        message={error}
        retry={() => {
          void loadDirectory();
          void loadStudents(source);
        }}
      />
    );
  if (!directory) return <p role="status">Loading batches…</p>;
  if (!directory.period)
    return (
      <p className="notice">
        No academic period covers today. Add one in College calendar.
      </p>
    );

  const years = [...new Set(batches.map((item) => item.year))];
  const students = list?.key === source ? list.students : null;
  const chosenIds = new Set(selected.map((student) => student.id));
  const allChosen =
    !!students?.length &&
    students.every((student) => chosenIds.has(student.id));

  function open(id: string) {
    setQuery("");
    setMessage("");
    updatePortalParams({ batch: id }, true);
  }
  function toggle(student: BatchStudent) {
    setSelected((current) =>
      current.some((item) => item.id === student.id)
        ? current.filter((item) => item.id !== student.id)
        : [...current, student],
    );
  }

  return (
    <div className="batch-page">
      <div className="section-heading">
        <div>
          <h2>Batches {directory.period.name}</h2>
          <p className="muted small">
            Choose a batch, tick students, then move them.
          </p>
        </div>
      </div>
      <label className="search-box batch-search">
        <Search size={16} aria-hidden="true" />
        <input
          type="search"
          aria-label="Find a student in any batch"
          placeholder="Find a student by name or roll number"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </label>
      {!term && (
        <>
          <div className="batch-years" role="group" aria-label="Study year">
            {years.map((year) => {
              const first = batches.find((item) => item.year === year)!;
              const current = !unplaced && batch?.year === year;
              return (
                <button
                  key={year}
                  type="button"
                  className="button"
                  aria-pressed={current}
                  onClick={() => open(String(first.id))}
                >
                  Year {year}
                </button>
              );
            })}
            {directory.unplaced > 0 && (
              <button
                type="button"
                className="button"
                aria-pressed={unplaced}
                onClick={() => open("none")}
              >
                No batch this year ({directory.unplaced})
              </button>
            )}
          </div>
          {!unplaced && (
            <div className="batch-cards" role="group" aria-label="Batch">
              {batches
                .filter((item) => item.year === batch?.year)
                .map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className="batch-card"
                    aria-pressed={item.id === batch?.id}
                    onClick={() => open(String(item.id))}
                  >
                    <strong>Batch {item.name}</strong>
                    <span>
                      {people(item.students)}
                      {item.away > 0 && ` · ${item.away} away`}
                    </span>
                    {item.labs.length > 0 && (
                      <span>
                        {item.labs
                          .map((lab) => `${lab.name} ${lab.students}`)
                          .join(" · ")}
                      </span>
                    )}
                  </button>
                ))}
            </div>
          )}
        </>
      )}
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      <div className="batch-toolbar">
        <span aria-live="polite">
          {selected.length
            ? `${people(selected.length)} selected`
            : term && students
              ? `${people(list!.total)} found`
              : "Nobody selected"}
        </span>
        {selected.length > 0 && (
          <button
            type="button"
            className="text-button"
            onClick={() => setSelected([])}
          >
            Clear
          </button>
        )}
        <button
          type="button"
          className="button primary"
          disabled={!selected.length}
          onClick={() => setMoving(true)}
        >
          <ArrowRightLeft size={16} aria-hidden="true" /> Move…
        </button>
      </div>
      {!students ? (
        <p role="status">Loading students…</p>
      ) : !students.length ? (
        <div className="empty">
          {term ? "No students match your search." : "No students here yet."}
        </div>
      ) : (
        <ul className="batch-list">
          {!term && (
            <li>
              <label>
                <input
                  type="checkbox"
                  checked={allChosen}
                  onChange={() =>
                    setSelected(
                      allChosen
                        ? selected.filter(
                            (item) => !students.some((s) => s.id === item.id),
                          )
                        : [
                            ...selected,
                            ...students.filter((s) => !chosenIds.has(s.id)),
                          ],
                    )
                  }
                />
                <span className="muted">Select everyone listed</span>
              </label>
            </li>
          )}
          {students.map((student) => {
            const badge = student.status && statusBadge[student.status];
            return (
              <li key={student.id}>
                <label>
                  <input
                    type="checkbox"
                    checked={chosenIds.has(student.id)}
                    onChange={() => toggle(student)}
                  />
                  <span className="batch-person">
                    <strong>{student.name}</strong>
                    <span className="muted">
                      {[
                        student.registration,
                        (term || unplaced) &&
                          (student.placement ?? "No batch yet"),
                        student.lab ? `Lab ${student.lab}` : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                    {student.planned && (
                      <span className="muted">
                        Planned: {student.planned.label} from{" "}
                        {day(student.planned.starts, timeZone)}
                      </span>
                    )}
                  </span>
                  {badge && <span className="badge">{badge}</span>}
                </label>
              </li>
            );
          })}
        </ul>
      )}
      {term && students && list!.total > students.length && (
        <p className="muted small">
          Showing {students.length} of {list!.total}. Type more to narrow it.
        </p>
      )}
      {moving && (
        <MoveDialog
          students={selected}
          batches={batches}
          timeZone={timeZone}
          onClose={() => setMoving(false)}
          moved={async (text) => {
            setMoving(false);
            setSelected([]);
            setMessage(text);
            await Promise.all([loadDirectory(), loadStudents(source)]);
            await changed();
          }}
        />
      )}
    </div>
  );
}

function day(value: string, timeZone: string) {
  return new Date(value).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone,
  });
}

function MoveDialog({
  students,
  batches,
  timeZone,
  onClose,
  moved,
}: {
  students: BatchStudent[];
  batches: BatchDirectory["batches"];
  timeZone: string;
  onClose: () => void;
  moved: (message: string) => Promise<void>;
}) {
  const heading = useId();
  const [status, setStatus] = useState<Outcome>("active");
  const [batchId, setBatchId] = useState(0);
  const [labId, setLabId] = useState(0);
  const [starts, setStarts] = useState("");
  const [reason, setReason] = useState("");
  const [check, setCheck] = useState<{ key: string; result: MoveCheck }>();
  const [problem, setProblem] = useState<{ key: string; text: string }>();
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  // One ID per distinct request, so a retry after a lost reply never moves anyone twice.
  const attempt = useRef({ key: "", id: "" });
  const back = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    // Pressing Enter twice must not confirm a serious change.
    if (confirming) back.current?.focus();
  }, [confirming]);

  const studying = status === "active" || status === "repeat";
  const batch = batches.find((item) => item.id === batchId);
  const choice = {
    students: students.map((student) => student.id),
    status,
    batch: studying ? batchId || null : null,
    lab: studying ? labId || null : null,
    starts: starts ? new Date(starts).toISOString() : null,
  };
  const ready = !studying || !!batchId;
  const key = JSON.stringify(choice);

  useEffect(() => {
    if (!ready) return;
    let current = true;
    api("roster/move-check", moveCheckSchema, JSON.parse(key))
      .then((result) => current && setCheck({ key, result }))
      .catch(
        (failure) =>
          current && setProblem({ key, text: errorMessage(failure) }),
      );
    return () => {
      current = false;
    };
  }, [key, ready]);

  const result = ready && check?.key === key ? check.result : null;
  const text = ready && problem?.key === key ? problem.text : "";
  const serious = !!result?.needs_confirmation;
  const who =
    students.length === 1 ? students[0].name : people(students.length);
  const options = (year: number): PickerNode[] =>
    batches
      .filter((item) => item.year === year)
      .map((item) => ({
        value: String(item.id),
        label: `Batch ${item.name}`,
        summary: `Year ${year} · Batch ${item.name}`,
        hint: people(item.students),
      }));
  // Batches in the students' own year come first; changing year is a deliberate extra step.
  const own = new Set(students.map((student) => student.year));
  const ownYear = own.size === 1 ? students[0].year : null;
  const others = [...new Set(batches.map((item) => item.year))]
    .filter((year) => year !== ownYear)
    .map((year) => ({ label: `Year ${year}`, children: options(year) }));
  const nodes = ownYear
    ? [...options(ownYear), { label: "Another year", children: others }]
    : others;

  async function submit() {
    if (!result) return;
    if (serious && !confirming) {
      setConfirming(true);
      return;
    }
    const request = JSON.stringify({ key, reason: reason.trim() });
    if (attempt.current.key !== request)
      attempt.current = { key: request, id: crypto.randomUUID() };
    setBusy(true);
    try {
      await api("roster/move", movedSchema, {
        ...choice,
        operation_id: attempt.current.id,
        reason: reason.trim(),
        acknowledged: confirming,
      });
      const places = new Set(result.changes.map((change) => change.after));
      const place =
        places.size === 1
          ? result.changes[0].after
          : batch
            ? `Year ${batch.year} · Batch ${batch.name}`
            : "";
      await moved(
        [
          `${who}: ${place}`,
          status === "active" ? "" : statusBadge[status],
          starts ? `from ${day(result.at, timeZone)}` : "",
        ]
          .filter(Boolean)
          .join(" · ") + ". You can undo this in Recent moves.",
      );
    } catch (failure) {
      setProblem({ key, text: errorMessage(failure) });
      setConfirming(false);
      setBusy(false);
    }
  }

  return (
    <Dialog heading={heading} onDismiss={busy ? undefined : onClose}>
      <form
        className="move-form"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <h2 id={heading}>
          {confirming ? `Are you sure about ${who}?` : `Move ${who}`}
        </h2>
        {confirming && result ? (
          <>
            <Change change={result.changes[0]} timeZone={timeZone} />
            <ul className="move-warnings">
              {result.changes[0].warnings.map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
            <p>
              <strong>Reason:</strong> {reason.trim()}
            </p>
            <p className="muted small">
              You can undo this for 14 days after it takes effect.
            </p>
          </>
        ) : (
          <>
            <label className="field">
              What is changing?
              <select
                value={status}
                onChange={(event) => {
                  const next = outcomes.find(
                    (item) => item.value === event.target.value,
                  );
                  if (next) setStatus(next.value);
                }}
              >
                {outcomes.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            {studying && (
              <>
                <Picker
                  label="New batch"
                  placeholder="Choose a batch"
                  nodes={nodes}
                  selected={singleValue(batchId)}
                  onChange={([id]) => {
                    setBatchId(Number(id));
                    setLabId(0);
                  }}
                />
                {!!batch?.labs.length && (
                  <label className="field">
                    Lab group
                    <select
                      value={labId}
                      onChange={(event) => setLabId(Number(event.target.value))}
                    >
                      <option value={0}>Same lab name, if there is one</option>
                      {batch.labs.map((lab) => (
                        <option key={lab.id} value={lab.id}>
                          {lab.name} ({people(lab.students)})
                        </option>
                      ))}
                    </select>
                  </label>
                )}
              </>
            )}
            <label className="field">
              Starts (leave empty for now)
              <input
                type="datetime-local"
                value={starts}
                onChange={(event) => setStarts(event.target.value)}
              />
            </label>
            <label className="field">
              Reason
              <input
                required
                maxLength={500}
                value={reason}
                onChange={(event) => setReason(event.target.value)}
                placeholder="For example: asked to change batch"
              />
            </label>
            {result && (
              <div className="move-changes" aria-live="polite">
                {result.changes.slice(0, 5).map((change) => (
                  <Change
                    key={change.student_id}
                    change={change}
                    timeZone={timeZone}
                    named={students.length > 1}
                  />
                ))}
                {result.changes.length > 5 && (
                  <p className="muted small">
                    and {result.changes.length - 5} more.
                  </p>
                )}
              </div>
            )}
          </>
        )}
        {text && (
          <p className="field-error" role="alert">
            {text}
          </p>
        )}
        <div className="dialog-actions">
          <button
            ref={back}
            type="button"
            className="button"
            disabled={busy}
            onClick={() => (confirming ? setConfirming(false) : onClose())}
          >
            {confirming ? "Go back" : "Cancel"}
          </button>
          <button
            className="button primary"
            disabled={busy || !result || !reason.trim()}
          >
            {busy
              ? "Saving…"
              : confirming
                ? `Yes, change ${who}`
                : serious
                  ? "Review change"
                  : `Move ${who}`}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function Change({
  change,
  timeZone,
  named = false,
}: {
  change: MoveCheck["changes"][number];
  timeZone: string;
  named?: boolean;
}) {
  const same = change.before === change.after;
  return (
    <div className="move-change">
      <p>
        {named && <strong>{change.name}: </strong>}
        {same ? (
          <>{change.after} (batch stays the same)</>
        ) : (
          <>
            {change.before ?? "No batch"} → {change.after}
          </>
        )}
      </p>
      {(change.subjects_end.length > 0 || change.subjects_start.length > 0) && (
        <p className="muted small">
          {change.subjects_end.length > 0 &&
            `Subjects ending: ${change.subjects_end.join(", ")}. `}
          {change.subjects_start.length > 0 &&
            `Subjects starting: ${change.subjects_start.join(", ")}.`}
        </p>
      )}
      {change.planned && (
        <p className="muted small">
          Still planned after this: {change.planned.label} from{" "}
          {day(change.planned.starts, timeZone)}.
        </p>
      )}
    </div>
  );
}

function RecentMoves({
  timeZone,
  changed,
}: {
  timeZone: string;
  changed: () => Promise<void>;
}) {
  const [moves, setMoves] = useState<RecentMove[] | null>(null);
  const [undoing, setUndoing] = useState<RecentMove | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const load = useCallback(async () => {
    try {
      setMoves(await api("roster/moves", recentMovesSchema));
      setError("");
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  if (error) return <LoadError message={error} retry={() => void load()} />;
  if (!moves) return <p role="status">Loading recent moves…</p>;
  return (
    <section>
      <h2>Recent moves</h2>
      <p className="muted small">
        A move can be undone until 14 days after it takes effect.
      </p>
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      {!moves.length ? (
        <div className="empty">No moves yet.</div>
      ) : (
        <ul className="move-history">
          {moves.map((move) => (
            <li key={move.id}>
              <div>
                <strong>{moveTitle(move)}</strong>
                {move.reason && <p>{move.reason}</p>}
                <p className="muted small">
                  {move.by} · {day(move.at, timeZone)}
                  {new Date(move.starts) > new Date() &&
                    ` · starts ${day(move.starts, timeZone)}`}
                  {move.can_undo &&
                    ` · undo until ${day(move.undo_until, timeZone)}`}
                </p>
              </div>
              {move.can_undo && (
                <button
                  type="button"
                  className="button compact"
                  aria-label={`Undo: ${moveTitle(move)}`}
                  onClick={() => setUndoing(move)}
                >
                  <Undo2 size={14} aria-hidden="true" /> Undo
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {undoing && (
        <UndoDialog
          move={undoing}
          onClose={() => setUndoing(null)}
          undone={async (text) => {
            setUndoing(null);
            setMessage(text);
            await load();
            await changed();
          }}
        />
      )}
    </section>
  );
}

function moveTitle(move: RecentMove) {
  const extra = move.count - move.names.length;
  const names = move.names.join(", ") + (extra > 0 ? ` and ${extra} more` : "");
  const outcome =
    move.status && move.status !== "active"
      ? ` · ${statusBadge[move.status]}`
      : "";
  if (move.kind === "undo") return `Undone: ${names}`;
  if (move.kind === "year") return `Annual rollover: ${people(move.count)}`;
  return `${names} → ${move.to ?? "batch"}${outcome}`;
}

function UndoDialog({
  move,
  onClose,
  undone,
}: {
  move: RecentMove;
  onClose: () => void;
  undone: (message: string) => Promise<void>;
}) {
  const heading = useId();
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const attempt = useRef({ reason: "", id: "" });
  return (
    <Dialog heading={heading} onDismiss={busy ? undefined : onClose}>
      <form
        className="move-form"
        onSubmit={async (event) => {
          event.preventDefault();
          if (attempt.current.reason !== reason.trim())
            attempt.current = {
              reason: reason.trim(),
              id: crypto.randomUUID(),
            };
          setBusy(true);
          setError("");
          try {
            const result = await api("roster/undo", undoneSchema, {
              operation_id: attempt.current.id,
              undoes: move.id,
              reason: reason.trim(),
            });
            const left = result.skipped
              .map((item) => `${item.name} (${item.why})`)
              .join(", ");
            await undone(
              `Undone for ${people(result.count)}.${left ? ` Not changed: ${left}.` : ""}`,
            );
          } catch (failure) {
            setError(errorMessage(failure));
            setBusy(false);
          }
        }}
      >
        <h2 id={heading}>Undo this move?</h2>
        <p>
          <strong>{moveTitle(move)}</strong>
        </p>
        <p className="muted small">
          {new Date(move.starts) > new Date()
            ? "It has not started, so it will be cancelled."
            : "Students go back to their earlier batch and lab from now. The history keeps both moves."}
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
            Keep the move
          </button>
          <button className="button primary" disabled={busy || !reason.trim()}>
            {busy ? "Undoing…" : "Undo move"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
