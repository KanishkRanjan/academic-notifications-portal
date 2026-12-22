"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";
import {
  ArrowRightLeft,
  CalendarPlus,
  ChevronDown,
  ChevronRight,
  Plus,
  Search,
  Trash2,
  Undo2,
} from "lucide-react";
import { api } from "../lib/api";
import {
  batchDirectorySchema,
  batchStudentsSchema,
  errorMessage,
  moveCheckSchema,
  movedSchema,
  recentMovesSchema,
  undoneSchema,
  yearConfirmedSchema,
  yearReplySchema,
  yearStudentsSchema,
  type AcademicData,
  type BatchDirectory,
  type BatchStudent,
  type MoveCheck,
  type RecentMove,
  type YearDraft,
  type YearStudent,
} from "../lib/academic";
import {
  updatePortalParams,
  usePortalLocation,
  usePortalTab,
} from "../lib/portal-location";
import { Dialog, LoadError, SectionTabs } from "./interaction";
import { Picker, singleValue, type PickerNode } from "./picker";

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
    ["students", "moves", "year"] as const,
    "students",
  );
  if (view === "year")
    return (
      <YearChange
        timeZone={data.time_zone}
        close={() => setView("students", ["batch", "step"])}
        changed={changed}
      />
    );
  return (
    <SectionTabs
      label="Batches"
      items={[
        { id: "students", label: "Students" },
        { id: "moves", label: "Recent moves" },
      ]}
      selected={view}
      onSelect={(next) => setView(next, ["batch"])}
    >
      {view === "students" ? (
        <BatchStudents
          timeZone={data.time_zone}
          changed={changed}
          startYear={() => setView("year", ["batch"])}
        />
      ) : (
        <RecentMoves timeZone={data.time_zone} changed={changed} />
      )}
    </SectionTabs>
  );
}

function BatchStudents({
  timeZone,
  changed,
  startYear,
}: {
  timeZone: string;
  changed: () => Promise<void>;
  startYear: () => void;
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

  const [undoing, setUndoing] = useState<RecentMove | null>(null);
  const upcoming = directory?.upcoming?.batches.length
    ? directory.upcoming
    : null;
  // Next year's batches show the students planned into them; moving one there changes the plan.
  const next = !!upcoming?.batches.some((item) => String(item.id) === chosen);
  const batches = (next ? upcoming?.batches : directory?.batches) ?? [];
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
  const change = directory.year_change;
  const banner =
    change?.state === "confirmed" ? (
      <div className="notice year-banner">
        <p>
          <strong>
            {new Date(change.starts) > new Date()
              ? `${change.name} starts ${day(change.starts, timeZone)}`
              : `${change.name} started ${day(change.starts, timeZone)}`}
          </strong>{" "}
          · {people(change.count)}{" "}
          {new Date(change.starts) > new Date() ? "moving" : "moved"}. Undo
          until {day(change.undo_until, timeZone)}.
        </p>
        <button
          type="button"
          className="button"
          onClick={() =>
            setUndoing({
              id: change.operation,
              kind: "year",
              count: change.count,
              names: [],
              to: null,
              status: null,
              starts: change.starts,
              at: change.starts,
              by: "",
              reason: "",
              undo_until: change.undo_until,
              can_undo: true,
            })
          }
        >
          <Undo2 size={16} aria-hidden="true" /> Undo year change
        </button>
      </div>
    ) : null;
  const undoDialog = undoing && (
    <UndoDialog
      move={undoing}
      onClose={() => setUndoing(null)}
      undone={async (text) => {
        setUndoing(null);
        updatePortalParams({ batch: null }, true);
        await loadDirectory();
        setMessage(text);
        await changed();
      }}
    />
  );
  const yearButton = change?.state !== "confirmed" && (
    <button type="button" className="button" onClick={startYear}>
      <CalendarPlus size={16} aria-hidden="true" />{" "}
      {change?.state === "draft" ? `Continue ${change.name}` : "Start new year"}
    </button>
  );
  if (!directory.period && !next)
    return (
      <div className="batch-page">
        {banner}
        {message && (
          <p className="notice" role="status">
            {message}
          </p>
        )}
        <p className="notice">
          No academic period covers today. Start the new year here, or add the
          current one in College calendar.
        </p>
        <div>{yearButton}</div>
        {undoDialog}
      </div>
    );

  const years = [...new Set(batches.map((item) => item.year))];
  const students = list?.key === source ? list.students : null;
  const chosenIds = new Set(selected.map((student) => student.id));
  const allChosen =
    !!students?.length &&
    students.every((student) => chosenIds.has(student.id));

  function open(id: string | null) {
    setQuery("");
    setMessage("");
    setSelected([]);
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
          <h2>Batches {next ? upcoming?.name : directory.period?.name}</h2>
          <p className="muted small">
            {next
              ? "The plan for next year. Moving a student here changes only their plan."
              : "Choose a batch, tick students, then move them."}
          </p>
        </div>
        {yearButton}
      </div>
      {banner}
      {upcoming && directory.period && (
        <div className="batch-years" role="group" aria-label="Academic year">
          <button
            type="button"
            className="button"
            aria-pressed={!next}
            onClick={() => open(null)}
          >
            This year · {directory.period.name}
          </button>
          <button
            type="button"
            className="button"
            aria-pressed={next}
            onClick={() =>
              open(
                String(
                  (
                    upcoming.batches.find((item) => item.students > 0) ??
                    upcoming.batches[0]
                  ).id,
                ),
              )
            }
          >
            Next year · {upcoming.name}
          </button>
        </div>
      )}
      {!next && (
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
      )}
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
            {!next && directory.unplaced > 0 && (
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
          planned={next ? upcoming!.name : null}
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
      {undoDialog}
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
  planned,
  timeZone,
  onClose,
  moved,
}: {
  students: BatchStudent[];
  batches: BatchDirectory["batches"];
  /** The next year's name, when changing what is planned for it. */
  planned: string | null;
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
    starts: starts && !planned ? new Date(starts).toISOString() : null,
    planned: !!planned,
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
          starts || planned ? `from ${day(result.at, timeZone)}` : "",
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
          {confirming
            ? `Are you sure about ${who}?`
            : planned
              ? `Change the ${planned} plan for ${who}`
              : `Move ${who}`}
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
            {!planned && (
              <label className="field">
                Starts (leave empty for now)
                <input
                  type="datetime-local"
                  value={starts}
                  onChange={(event) => setStarts(event.target.value)}
                />
              </label>
            )}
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
                  : planned
                    ? "Change plan"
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
  if (move.kind === "year") return `New academic year: ${people(move.count)}`;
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
            ? move.kind === "year"
              ? "Nobody moves up, and this year carries on. Next year's batches and subjects stay, so you can start again."
              : "It has not started, so it will be cancelled."
            : move.kind === "year"
              ? "Everyone goes back to their earlier study year and batch from now, recorded as repeating. The history keeps both moves."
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

// Start new year -----------------------------------------------------------------------------------

const steps = ["setup", "review", "confirm"] as const;
type Step = (typeof steps)[number];

function YearChange({
  timeZone,
  close,
  changed,
}: {
  timeZone: string;
  close: () => void;
  changed: () => Promise<void>;
}) {
  const [draft, setDraft] = useState<YearDraft | null | undefined>();
  const [step, setStep] = usePortalTab("step", steps, "setup");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    try {
      setDraft((await api("roster/year", yearReplySchema)).draft);
      setError("");
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  /** Sends one change and shows the draft Django returns. Resolves to whether it worked. */
  async function send(action: string, body: unknown) {
    setBusy(true);
    setMessage("");
    try {
      setDraft(
        (await api(`roster/year/${action}`, yearReplySchema, body)).draft,
      );
      return true;
    } catch (failure) {
      setMessage(errorMessage(failure));
      return false;
    } finally {
      setBusy(false);
    }
  }

  const heading = (
    <div className="section-heading">
      <div>
        <h2>{draft ? `Start ${draft.name}` : "Start new year"}</h2>
        {draft && (
          <p className="muted small">
            Started by {draft.by}. Each step is saved when you continue, last on{" "}
            {day(draft.updated, timeZone)}.
          </p>
        )}
      </div>
      <button type="button" className="button" onClick={close}>
        Back to batches
      </button>
    </div>
  );
  if (error) return <LoadError message={error} retry={() => void load()} />;
  if (draft === undefined) return <p role="status">Loading…</p>;
  if (!draft)
    return (
      <div className="batch-page">
        {heading}
        <p>
          Once a year, move everyone up together. The portal copies this
          year&rsquo;s batches, lab groups and subjects, and each student keeps
          their batch letter and lab unless you change it. Nothing happens until
          you confirm.
        </p>
        {message && (
          <p className="notice" role="alert">
            {message}
          </p>
        )}
        <div>
          <button
            type="button"
            className="button primary"
            disabled={busy}
            onClick={() => void send("start", {})}
          >
            {busy ? "Preparing…" : "Prepare next year"}
          </button>
        </div>
      </div>
    );
  return (
    <div className="batch-page">
      {heading}
      <ol className="year-steps">
        {(
          [
            ["setup", "Set up"],
            ["review", "Review students"],
            ["confirm", "Confirm"],
          ] satisfies [Step, string][]
        ).map(([id, label], index) => (
          <li key={id}>
            <button
              // Leaving the set-up saves it first.
              type={step === "setup" && id !== "setup" ? "submit" : "button"}
              form={
                step === "setup" && id !== "setup" ? "year-setup" : undefined
              }
              aria-current={step === id ? "step" : undefined}
              onClick={() => {
                if (step !== "setup") setStep(id);
              }}
            >
              {index + 1}. {label}
            </button>
          </li>
        ))}
      </ol>
      {message && (
        <p className="notice" role="alert">
          {message}
        </p>
      )}
      {step === "setup" ? (
        <YearSetup
          key={draft.updated}
          draft={draft}
          busy={busy}
          save={async (body) => {
            if (await send("setup", body)) setStep("review");
          }}
          discard={async () => {
            if (await send("discard", {})) close();
          }}
        />
      ) : step === "review" ? (
        <YearReview
          draft={draft}
          busy={busy}
          change={(body) => send("students", body)}
          next={() => setStep("confirm")}
        />
      ) : (
        <YearConfirm
          draft={draft}
          timeZone={timeZone}
          busy={busy}
          review={() => setStep("review")}
          confirm={async (reason) => {
            setBusy(true);
            setMessage("");
            try {
              await api("roster/year/confirm", yearConfirmedSchema, {
                id: draft.id,
                reviewed: draft.reviewed,
                reason,
              });
              await changed();
              close();
            } catch (failure) {
              const text = errorMessage(failure);
              await load();
              setMessage(text);
              setBusy(false);
            }
          }}
        />
      )}
    </div>
  );
}

type BatchDraft = { key: string; year: number; name: string; labs: string };

function YearSetup({
  draft,
  busy,
  save,
  discard,
}: {
  draft: YearDraft;
  busy: boolean;
  save: (body: unknown) => Promise<void>;
  discard: () => Promise<void>;
}) {
  const [name, setName] = useState(draft.name);
  const [starts, setStarts] = useState(draft.starts);
  const [ends, setEnds] = useState(draft.ends);
  const [batches, setBatches] = useState<BatchDraft[]>(
    draft.batches.map((item) => ({ ...item, labs: item.labs.join(", ") })),
  );
  const [subjects, setSubjects] = useState(
    draft.subjects.filter((item) => item.copy).map((item) => item.id),
  );
  const [discarding, setDiscarding] = useState(false);
  const edit = (key: string, values: Partial<BatchDraft>) =>
    setBatches((items) =>
      items.map((item) => (item.key === key ? { ...item, ...values } : item)),
    );
  const problems = draft.subjects.filter((item) => item.problem);
  return (
    <form
      id="year-setup"
      className="year-setup"
      onSubmit={(event) => {
        event.preventDefault();
        void save({
          name: name.trim(),
          starts,
          ends,
          batches: batches.map(({ key, year, name: title, labs }) => ({
            key,
            year,
            name: title.trim(),
            labs: labs
              .split(",")
              .map((lab) => lab.trim())
              .filter(Boolean),
          })),
          subjects,
        });
      }}
    >
      <fieldset disabled={busy}>
        <div className="year-dates">
          <label className="field">
            Name
            <input
              required
              maxLength={80}
              disabled={draft.locked}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </label>
          <label className="field">
            Starts
            <input
              type="date"
              required
              disabled={draft.locked}
              value={starts}
              onChange={(event) => setStarts(event.target.value)}
            />
          </label>
          <label className="field">
            Ends
            <input
              type="date"
              required
              disabled={draft.locked}
              value={ends}
              onChange={(event) => setEnds(event.target.value)}
            />
          </label>
        </div>
        {draft.locked && (
          <p className="muted small">
            Students are already planned into this year, so its dates stay as
            they are. Undo those moves first to change them.
          </p>
        )}
        <h3>Batches and lab groups</h3>
        <p className="muted small">
          Copied from {draft.source}. Labs follow the students: next
          year&rsquo;s Year 3 A has this year&rsquo;s Year 2 A labs.
        </p>
        <div className="year-batches">
          {[1, 2, 3, 4].map((year) => (
            <section key={year} aria-label={`Year ${year}`}>
              <h4>Year {year}</h4>
              {batches
                .filter((item) => item.year === year)
                .map((item) => (
                  <div className="year-batch" key={item.key}>
                    <label className="field">
                      Batch
                      <input
                        required
                        maxLength={40}
                        value={item.name}
                        onChange={(event) =>
                          edit(item.key, { name: event.target.value })
                        }
                      />
                    </label>
                    <label className="field">
                      Labs, separated by commas
                      <input
                        value={item.labs}
                        placeholder="None"
                        onChange={(event) =>
                          edit(item.key, { labs: event.target.value })
                        }
                      />
                    </label>
                    <button
                      type="button"
                      className="button"
                      aria-label={`Remove Year ${year} Batch ${item.name}`}
                      onClick={() =>
                        setBatches(batches.filter((b) => b.key !== item.key))
                      }
                    >
                      <Trash2 size={16} aria-hidden="true" />
                    </button>
                  </div>
                ))}
              <button
                type="button"
                className="text-button"
                onClick={() =>
                  setBatches([
                    ...batches,
                    {
                      key: crypto.randomUUID().slice(0, 12),
                      year,
                      name: "",
                      labs: "",
                    },
                  ])
                }
              >
                <Plus size={14} aria-hidden="true" /> Add a batch
              </button>
            </section>
          ))}
        </div>
        <h3>Subjects to copy</h3>
        {!draft.subjects.length && (
          <p className="muted small">{draft.source} has no subjects to copy.</p>
        )}
        <div className="choices">
          {draft.subjects
            .filter((item) => !item.problem)
            .map((item) => (
              <label className="choice" key={item.id}>
                <input
                  type="checkbox"
                  checked={subjects.includes(item.id)}
                  onChange={(event) =>
                    setSubjects(
                      event.target.checked
                        ? [...subjects, item.id]
                        : subjects.filter((id) => id !== item.id),
                    )
                  }
                />
                <span>
                  {item.label} <span className="muted">· {item.audience}</span>
                </span>
              </label>
            ))}
        </div>
        {problems.length > 0 && (
          <div className="move-warnings year-problems">
            <strong>These can&rsquo;t be copied:</strong>
            {problems.map((item) => (
              <p key={item.id}>
                {item.label}: {item.problem}
              </p>
            ))}
          </div>
        )}
        <div className="dialog-actions">
          {discarding ? (
            <>
              <span>Discard everything prepared here?</span>
              <button
                type="button"
                className="button"
                onClick={() => setDiscarding(false)}
              >
                Keep it
              </button>
              <button
                type="button"
                className="button"
                onClick={() => void discard()}
              >
                Discard
              </button>
            </>
          ) : (
            <button
              type="button"
              className="button"
              onClick={() => setDiscarding(true)}
            >
              Discard…
            </button>
          )}
          <button className="button primary">
            {busy ? "Saving…" : "Save and review students"}
          </button>
        </div>
      </fieldset>
    </form>
  );
}

function YearReview({
  draft,
  busy,
  change,
  next,
}: {
  draft: YearDraft;
  busy: boolean;
  change: (body: unknown) => Promise<boolean>;
  next: () => void;
}) {
  const [open, setOpen] = useState<number | null>(null);
  return (
    <>
      <p>
        Everyone moves up with their batch. Open a batch to change the
        exceptions, such as students who repeat or switch batch.
      </p>
      <ul className="year-groups">
        {draft.groups.map((group) => (
          <li key={group.batch}>
            <button
              type="button"
              className="year-group"
              aria-expanded={open === group.batch}
              onClick={() => setOpen(open === group.batch ? null : group.batch)}
            >
              {open === group.batch ? (
                <ChevronDown size={18} aria-hidden="true" />
              ) : (
                <ChevronRight size={18} aria-hidden="true" />
              )}
              <strong>
                {group.label} → {group.to ?? "No batch"}
              </strong>
              <span className="muted">
                {people(group.moving)}
                {group.exceptions > 0 &&
                  ` · ${group.exceptions} ${group.exceptions === 1 ? "exception" : "exceptions"}`}
              </span>
              {group.problems > 0 && (
                <span className="badge exam">{group.problems} to decide</span>
              )}
            </button>
            {open === group.batch && (
              <YearGroup
                key={draft.reviewed[group.batch]}
                batch={group.batch}
                year={group.year}
                draft={draft}
                busy={busy}
                change={change}
              />
            )}
          </li>
        ))}
      </ul>
      {draft.away.length > 0 && (
        <p className="muted small">
          <strong>Already away, and not moved:</strong>{" "}
          {draft.away
            .map((item) => `${item.name} (${item.placement})`)
            .join(", ")}
          . Open their batch if someone is returning.
        </p>
      )}
      {draft.planned.length > 0 && (
        <p className="muted small">
          <strong>Already have a later move, and are left as they are:</strong>{" "}
          {draft.planned.join(", ")}.
        </p>
      )}
      <div className="dialog-actions">
        <button type="button" className="button primary" onClick={next}>
          Continue to confirm
        </button>
      </div>
    </>
  );
}

function YearGroup({
  batch,
  year,
  draft,
  busy,
  change,
}: {
  batch: number;
  year: number;
  draft: YearDraft;
  busy: boolean;
  change: (body: unknown) => Promise<boolean>;
}) {
  const [students, setStudents] = useState<YearStudent[] | null>(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<number[]>([]);
  const [status, setStatus] = useState<Outcome>("active");
  const [target, setTarget] = useState("");
  const [lab, setLab] = useState("");
  const [filter, setFilter] = useState("");
  useEffect(() => {
    let current = true;
    api(`roster/year/students?batch=${batch}`, yearStudentsSchema)
      .then((rows) => current && setStudents(rows))
      .catch((failure) => current && setError(errorMessage(failure)));
    return () => {
      current = false;
    };
  }, [batch]);
  if (error) return <p role="alert">{error}</p>;
  if (!students) return <p role="status">Loading students…</p>;
  const final = year === 4;
  const choices = outcomes.filter(
    (item) => !(final && item.value === "active"),
  );
  const outcome = final && status === "active" ? "graduate" : status;
  const options = draft.batches.filter(
    (item) => item.year === (outcome === "repeat" || final ? year : year + 1),
  );
  const chosen = options.find((item) => item.key === target);
  const placed = !["withdraw", "graduate"].includes(outcome);
  const movable = students.filter((student) => !student.planned);
  const words = filter.trim().toLowerCase().split(/\s+/);
  const shown = students.filter((student) =>
    words.every((word) =>
      `${student.name} ${student.registration}`.toLowerCase().includes(word),
    ),
  );
  const send = (body: object) =>
    void change({ students: selected, batch: null, lab: null, ...body });
  return (
    <div className="year-students">
      <div className="year-change-bar">
        <input
          type="search"
          aria-label="Find a student in this batch"
          placeholder="Find a student"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
        />
        <span aria-live="polite">
          {selected.length
            ? `${people(selected.length)} selected`
            : "Tick students to change them"}
        </span>
        {selected.length > 0 && (
          <>
            <select
              aria-label="What happens"
              value={outcome}
              onChange={(event) => {
                const value = outcomes.find(
                  (item) => item.value === event.target.value,
                );
                if (value) setStatus(value.value);
                setTarget("");
                setLab("");
              }}
            >
              {choices.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.value === "active"
                    ? "Move up to another batch or lab"
                    : item.label}
                </option>
              ))}
            </select>
            {placed && (
              <select
                aria-label="Batch next year"
                value={target}
                onChange={(event) => {
                  setTarget(event.target.value);
                  setLab("");
                }}
              >
                <option value="">Same batch letter</option>
                {options.map((item) => (
                  <option key={item.key} value={item.key}>
                    Year {item.year} · Batch {item.name}
                  </option>
                ))}
              </select>
            )}
            {placed && !!chosen?.labs.length && (
              <select
                aria-label="Lab next year"
                value={lab}
                onChange={(event) => setLab(event.target.value)}
              >
                <option value="">Same lab, if there is one</option>
                {chosen.labs.map((item) => (
                  <option key={item}>{item}</option>
                ))}
              </select>
            )}
            <button
              type="button"
              className="button primary"
              disabled={busy || (outcome === "active" && !target)}
              onClick={() =>
                send({
                  status: outcome,
                  batch: placed ? target || null : null,
                  lab: placed ? lab || null : null,
                })
              }
            >
              Apply
            </button>
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() => send({ status: "default" })}
            >
              Reset
            </button>
          </>
        )}
      </div>
      <ul className="batch-list">
        {movable.length > 1 && !filter.trim() && (
          <li>
            <label>
              <input
                type="checkbox"
                checked={selected.length === movable.length}
                onChange={(event) =>
                  setSelected(
                    event.target.checked ? movable.map((item) => item.id) : [],
                  )
                }
              />
              <span className="muted">Select everyone in this batch</span>
            </label>
          </li>
        )}
        {shown.map((student) => (
          <li key={student.id}>
            <label>
              <input
                type="checkbox"
                disabled={student.planned}
                checked={selected.includes(student.id)}
                onChange={(event) =>
                  setSelected(
                    event.target.checked
                      ? [...selected, student.id]
                      : selected.filter((id) => id !== student.id),
                  )
                }
              />
              <span className="batch-person">
                <strong>{student.name}</strong>
                <span className="muted">
                  {[
                    student.registration,
                    student.lab_now && `Lab ${student.lab_now} now`,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
                <span className={student.problem ? "field-error" : "muted"}>
                  {student.problem
                    ? `This student ${student.problem}`
                    : student.planned
                      ? "Already has a later move"
                      : student.status === null
                        ? `Stays ${student.now === "defer" ? "deferred" : "on leave"}`
                        : [
                            student.to,
                            student.status !== "active" &&
                              statusBadge[student.status],
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                </span>
              </span>
              {student.exception && (
                <span className="badge purple">Exception</span>
              )}
            </label>
          </li>
        ))}
      </ul>
    </div>
  );
}

function YearConfirm({
  draft,
  timeZone,
  busy,
  review,
  confirm,
}: {
  draft: YearDraft;
  timeZone: string;
  busy: boolean;
  review: () => void;
  confirm: (reason: string) => Promise<void>;
}) {
  const [reason, setReason] = useState("");
  const { totals } = draft;
  const copied = draft.subjects.filter((item) => item.copy).length;
  const lines: [string, number][] = [
    ["Move up a year", totals.up],
    ["Graduate", totals.graduate],
    ["Repeat the year", totals.repeat],
    ["On leave or deferred next year", totals.away],
    ["Withdrawn", totals.withdraw],
    ["Already away, not moved", draft.away.length],
  ];
  return (
    <form
      className="year-confirm"
      onSubmit={(event) => {
        event.preventDefault();
        void confirm(reason.trim());
      }}
    >
      <dl className="year-totals">
        {lines
          .filter(([, count]) => count > 0)
          .map(([label, count]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{count}</dd>
            </div>
          ))}
      </dl>
      <p>
        <strong>{draft.name}</strong> starts {day(draft.starts, timeZone)} with{" "}
        {draft.batches.length} batches and {copied}{" "}
        {copied === 1 ? "subject" : "subjects"}. Students stay where they are
        until then.
      </p>
      {totals.no_lab > 0 && (
        <p className="muted small">
          {people(totals.no_lab)} will have no lab group in a batch that has
          them. You can choose one later.
        </p>
      )}
      {totals.problems > 0 ? (
        <div className="move-warnings year-problems" role="alert">
          <p>
            {people(totals.problems)} still{" "}
            {totals.problems === 1 ? "needs" : "need"} a decision before you can
            confirm.
          </p>
          <div>
            <button type="button" className="button" onClick={review}>
              Back to review
            </button>
          </div>
        </div>
      ) : (
        <>
          <label className="field">
            Reason
            <input
              required
              maxLength={500}
              value={reason}
              placeholder="For example: results approved by the exam board"
              onChange={(event) => setReason(event.target.value)}
            />
          </label>
          <p className="muted small">
            You can undo this for everyone until 14 days after the new year
            starts.
          </p>
          <div className="dialog-actions">
            <button
              className="button primary"
              disabled={busy || !reason.trim() || !totals.moving}
            >
              {busy
                ? "Starting…"
                : `Confirm ${draft.name} for ${people(totals.moving)}`}
            </button>
          </div>
        </>
      )}
    </form>
  );
}
