"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";
import {
  ArrowRightLeft,
  CalendarPlus,
  ChevronDown,
  ChevronRight,
  Plus,
  Search,
  Settings2,
  Trash2,
  Undo2,
} from "lucide-react";
import { api } from "../lib/api";
import { wholeMoment } from "../lib/documents";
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
  batchRemovalSchema,
  batchRemovedSchema,
  batchSavedSchema,
  labsCheckSchema,
  labsSavedSchema,
  type BatchDirectory,
  type BatchRemoval,
  type LabsCheck,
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
import { visited } from "../lib/visited";
import { reread } from "../lib/reread";
import { Dialog, LoadError, SectionTabs } from "./interaction";

type Outcome = NonNullable<BatchStudent["status"]>;

const statusBadge: Partial<Record<Outcome, string>> = {
  repeat: "Repeating",
  leave: "On leave",
  defer: "Deferred",
  withdraw: "Withdrawn",
  graduate: "Graduated",
};

/** What the Move form can change. Each choice asks only for what it needs. */
type MoveKind = "batch" | "lab" | "year" | "join" | Exclude<Outcome, "active">;

/**
 * What is moved: a student of this year, a place planned for next year, somebody planned to leave before
 * it, or somebody whom next year's plan does not have yet.
 */
type MoveMode = "now" | "plan" | "leaving" | "missing";

/**
 * The changes open to these students, each with the years it can lead to. When a plan for next
 * year is changed, the students and batches are next year's.
 */
function moveChoices(
  students: BatchStudent[],
  batches: BatchDirectory["batches"],
  mode: MoveMode,
) {
  const years = [...new Set(batches.map((item) => item.year))].sort(
    (a, b) => a - b,
  );
  // They study until next year begins. Then they need a new year, or repeat one.
  const joining = mode === "leaving" || mode === "missing";
  const away =
    mode !== "leaving" &&
    students.some(
      (student) =>
        student.status &&
        student.status !== "active" &&
        student.status !== "repeat",
    );
  const places = new Set(students.map((student) => student.batch_id));
  const home =
    places.size === 1 && !away
      ? batches.find((item) => places.has(item.id))
      : undefined;
  const shown = home
    ? [home.year]
    : [...new Set(students.map((student) => student.year))];
  const year = shown.length === 1 ? shown[0] : null;
  const one = students.length === 1;
  const others = years.filter((item) => item !== year);
  const kinds: { value: MoveKind; label: string; years: number[] }[] = [];
  if (away || year === null)
    kinds.push({
      value: "join",
      label: away
        ? "Return to study"
        : students.some((student) => student.year === null)
          ? "Add to a batch"
          : "Change batch",
      years,
    });
  else {
    if (
      !(one && joining) &&
      batches.some((item) => item.year === year && item.id !== home?.id)
    )
      kinds.push({ value: "batch", label: "Change batch", years: [year] });
    if (
      home?.labs.some((lab) =>
        students.some((student) => student.lab_id !== lab.id),
      )
    )
      kinds.push({ value: "lab", label: "Change lab group", years: [year] });
    if (one && others.length)
      kinds.push({ value: "year", label: "Change year", years: others });
    // Someone planned into Year 3 is in Year 2 now, so that is the latest year to repeat.
    const repeats = years.filter((item) =>
      mode === "plan" ? item < year : item <= year,
    );
    if (one && repeats.length && students[0].status !== "repeat")
      kinds.push({ value: "repeat", label: "Repeat a year", years: repeats });
  }
  // Somebody whose batch was last year's can only leave, or join a batch of this year.
  const here = batches.some((item) => item.id === students[0].batch_id);
  if (one && students[0].batch_id)
    kinds.push(
      ...exits
        .filter(
          (item) =>
            item.value !== students[0].status &&
            (here || item.value === "withdraw" || item.value === "graduate"),
        )
        .map((item) => ({ ...item, years: [] })),
    );
  return { kinds, home, year };
}

const PLANNED: Partial<Record<Outcome, string>> = {
  graduate: "graduation",
  withdraw: "withdrawal",
  leave: "leave",
  defer: "deferral",
};
/** What is planned for a student: another place, or what happens instead of one. */
const plannedText = (planned: { label: string; status: Outcome }) =>
  PLANNED[planned.status] ?? planned.label;

const exits: { value: Exclude<Outcome, "active" | "repeat">; label: string }[] =
  [
    { value: "leave", label: "Put on leave" },
    { value: "defer", label: "Defer" },
    { value: "withdraw", label: "Record as withdrawn" },
    { value: "graduate", label: "Record as graduated" },
  ];

const outcomes: { value: Outcome; label: string }[] = [
  { value: "active", label: "Move to a batch or lab group" },
  { value: "repeat", label: "Repeat a year" },
  { value: "leave", label: "Put on leave" },
  { value: "defer", label: "Defer" },
  { value: "withdraw", label: "Record as withdrawn" },
  { value: "graduate", label: "Record as graduated" },
];

function sized(students: number, capacity: number | null) {
  return capacity ? `${students} of ${capacity} students` : people(students);
}

function people(count: number) {
  return `${count} ${count === 1 ? "student" : "students"}`;
}

export function BatchesPage({
  data,
  canMove,
  changed,
}: {
  data: AcademicData;
  /** Staff who only set up batches see no student lists or moves. */
  canMove: boolean;
  changed: () => Promise<void>;
}) {
  const [view, setView] = usePortalTab(
    "batches",
    ["students", "moves", "year"] as const,
    "students",
  );
  if (view === "year" && canMove)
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
        {
          id: "students" as const,
          label: canMove ? "Students" : "Batches",
        },
        ...(canMove ? [{ id: "moves" as const, label: "Recent moves" }] : []),
      ]}
      selected={canMove && view === "moves" ? "moves" : "students"}
      onSelect={(next) => setView(next, ["batch"])}
    >
      {!canMove || view !== "moves" ? (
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
  const [directory, setDirectory] = useState<BatchDirectory | null>(() =>
    visited("roster/batches", batchDirectorySchema),
  );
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

  const readDirectory = useCallback(async () => {
    setDirectory(await api("roster/batches", batchDirectorySchema));
    setError("");
  }, []);
  const failed = useCallback(
    (failure: unknown) => setError(errorMessage(failure)),
    [],
  );
  const loadDirectory = useCallback(
    () => readDirectory().catch(failed),
    [readDirectory, failed],
  );
  useEffect(() => {
    void loadDirectory();
  }, [loadDirectory]);

  const [undoing, setUndoing] = useState<RecentMove | null>(null);
  const upcoming = directory?.upcoming?.batches.length
    ? directory.upcoming
    : null;
  // Next year's batches show the students planned into them; moving one there changes the plan.
  const next =
    !!upcoming &&
    // Between two years there is only the next one to show.
    (!directory?.period ||
      !!chosen?.startsWith("next-") ||
      upcoming.batches.some((item) => String(item.id) === chosen));
  const batches = (next ? upcoming?.batches : directory?.batches) ?? [];
  const [managing, setManaging] = useState(false);
  const [adding, setAdding] = useState(false);
  // "year-3" opens a study year that has no batches yet, and "next-3" the same in next year.
  const emptyYear = Number(chosen?.match(/^(?:year|next)-(\d)$/)?.[1] ?? 0);
  const yearKey = (year: number) => `${next ? "next" : "year"}-${year}`;
  const batch = emptyYear
    ? undefined
    : (batches.find((item) => String(item.id) === chosen) ??
      batches.find((item) => item.students > 0) ??
      batches[0]);
  // Next year's lists beside its batches.
  const apart =
    next && (chosen === "next-leaving" || chosen === "next-missing")
      ? (chosen.slice(5) as "leaving" | "missing")
      : null;
  const unplaced =
    !!apart || (!next && chosen === "none" && !!directory?.unplaced);
  const term = query.trim();
  const source = term
    ? `q=${encodeURIComponent(term)}`
    : unplaced
      ? apart
        ? `next=${apart}`
        : "unplaced=1"
      : batch
        ? `batch=${batch.id}`
        : "";
  const canMove = !!directory?.can_move;

  // The list on the page, and the last request for it: a slower, older answer is dropped.
  const wanted = useRef({ source: "", request: 0 });
  const readStudents = useCallback(async (from: string) => {
    if (from !== wanted.current.source) return;
    const request = ++wanted.current.request;
    if (!from) {
      setList(null);
      return;
    }
    try {
      const found = await api(`roster/students?${from}`, batchStudentsSchema);
      if (request === wanted.current.request) setList({ key: from, ...found });
    } catch (failure) {
      if (request === wanted.current.request) throw failure;
    }
  }, []);
  const loadStudents = useCallback(
    (from: string) => readStudents(from).catch(failed),
    [readStudents, failed],
  );
  useEffect(() => {
    wanted.current.source = canMove ? source : "";
    wanted.current.request += 1;
    const timer = setTimeout(
      () => void loadStudents(canMove ? source : ""),
      term ? 250 : 0,
    );
    return () => clearTimeout(timer);
  }, [source, term, canMove, loadStudents]);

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
    canMove && change?.state === "confirmed" ? (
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
        setSelected([]);
        updatePortalParams({ batch: null }, true);
        setMessage(text);
        await reread(readDirectory, () => readStudents(source), changed);
      }}
    />
  );
  const yearButton = canMove && change?.state !== "confirmed" && (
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

  const years = directory.can_edit
    ? directory.years
    : [...new Set(batches.map((item) => item.year))];
  const shownYear = emptyYear || batch?.year;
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
              : canMove
                ? "Choose a batch, tick students, then move them."
                : "Choose a batch to manage it."}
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
      {!next && canMove && (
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
              const first = batches.find((item) => item.year === year);
              const current = !unplaced && shownYear === year;
              return (
                <button
                  key={year}
                  type="button"
                  className="button"
                  aria-pressed={current}
                  onClick={() => open(first ? String(first.id) : yearKey(year))}
                >
                  Year {year}
                </button>
              );
            })}
            {!next && canMove && directory.unplaced > 0 && (
              <button
                type="button"
                className="button"
                aria-pressed={unplaced}
                onClick={() => open("none")}
              >
                No batch this year ({directory.unplaced})
              </button>
            )}
            {next &&
              canMove &&
              (["missing", "leaving"] as const).map(
                (group) =>
                  (upcoming![group] > 0 || apart === group) && (
                    <button
                      key={group}
                      type="button"
                      className="button"
                      aria-pressed={apart === group}
                      onClick={() => open(`next-${group}`)}
                    >
                      {group === "missing"
                        ? "Not in the plan"
                        : "Leaving before it"}{" "}
                      ({upcoming![group]})
                    </button>
                  ),
              )}
          </div>
          {!unplaced && (
            <div className="batch-cards" role="group" aria-label="Batch">
              {batches
                .filter((item) => item.year === shownYear)
                .map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className="batch-card"
                    aria-pressed={item.id === batch?.id}
                    onClick={() => open(String(item.id))}
                  >
                    <strong>Batch {item.name}</strong>
                    <span
                      className={
                        item.capacity && item.students > item.capacity
                          ? "over-size"
                          : undefined
                      }
                    >
                      {sized(item.students, item.capacity)}
                      {item.away > 0 && ` · ${item.away} away`}
                    </span>
                    {item.labs.length > 0 && (
                      <span>
                        {item.labs
                          .map((lab) => `${lab.name}\u00a0${lab.students}`)
                          .join(" · ")}
                      </span>
                    )}
                  </button>
                ))}
              {directory.can_edit && shownYear && (
                <button
                  type="button"
                  className="batch-card add-batch"
                  onClick={() => setAdding(true)}
                >
                  <Plus size={18} aria-hidden="true" /> Add a batch
                </button>
              )}
            </div>
          )}
          {directory.can_edit && batch && !unplaced && (
            <div>
              <button
                type="button"
                className="button"
                onClick={() => setManaging(true)}
              >
                <Settings2 size={16} aria-hidden="true" /> Manage Batch{" "}
                {batch.name}
              </button>
            </div>
          )}
        </>
      )}
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      {canMove && (batch || unplaced || term) && (
        <>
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
              {term
                ? "No students match your search."
                : "No students here yet."}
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
                                (item) =>
                                  !students.some((s) => s.id === item.id),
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
                const badge = !student.active
                  ? "Deactivated"
                  : apart === "leaving"
                    ? student.status === "graduate"
                      ? "Will graduate"
                      : "Will withdraw"
                    : student.status && statusBadge[student.status];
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
                            Planned: {plannedText(student.planned)} from{" "}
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
          {students && list!.total > students.length && (
            <p className="muted small">
              Showing {students.length} of {list!.total}.{" "}
              {term
                ? "Type more to narrow it."
                : "Move these to see the others, or search for a student."}
            </p>
          )}
        </>
      )}
      {adding && shownYear && (
        <AddBatchDialog
          period={(next ? upcoming : directory.period)!}
          year={shownYear}
          onClose={() => setAdding(false)}
          added={async (id, name) => {
            setAdding(false);
            await reread(readDirectory, changed);
            open(String(id));
            setMessage(`Batch ${name} added.`);
          }}
        />
      )}
      {managing && batch && (
        <ManageBatchDialog
          key={batch.id}
          batch={batch}
          canMove={canMove}
          next={next}
          onClose={(saved) => {
            setManaging(false);
            if (saved) void reread(readDirectory, changed);
          }}
          saved={async (text, removed) => {
            setManaging(false);
            setSelected([]);
            await reread(
              readDirectory,
              () => (removed || !canMove ? null : readStudents(source)),
              changed,
            );
            if (removed) open(yearKey(batch.year));
            setMessage(text);
          }}
        />
      )}
      {moving && (
        <MoveDialog
          students={selected}
          batches={batches}
          mode={next ? (apart ?? "plan") : "now"}
          next={next ? upcoming : null}
          timeZone={timeZone}
          onClose={() => setMoving(false)}
          moved={async (text) => {
            setMoving(false);
            setSelected([]);
            setMessage(text);
            await reread(readDirectory, () => readStudents(source), changed);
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
  mode,
  next,
  timeZone,
  onClose,
  moved,
}: {
  students: BatchStudent[];
  batches: BatchDirectory["batches"];
  mode: MoveMode;
  /** The next year, when this is about its plan. */
  next: BatchDirectory["upcoming"];
  timeZone: string;
  onClose: () => void;
  moved: (message: string) => Promise<void>;
}) {
  const heading = useId();
  // Whom the plan does not have yet, it gets from its first day. The others have a plan to change.
  const planned = !!next && mode !== "missing";
  const { kinds, home, year: ownYear } = moveChoices(students, batches, mode);
  const [kind, setKind] = useState<MoveKind>(kinds[0]?.value ?? "join");
  const [yearChoice, setYearChoice] = useState(0);
  const [batchChoice, setBatchChoice] = useState(0);
  const [labId, setLabId] = useState(0);
  const [starts, setStarts] = useState(
    mode === "missing" && next ? `${next.starts}T00:00` : "",
  );
  const [reason, setReason] = useState("");
  const [tries, setTries] = useState(0);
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

  // Another batch or lab group in the same year does not end a repeated year: Django keeps it.
  const status: Outcome =
    kind === "batch" || kind === "lab" || kind === "year" || kind === "join"
      ? "active"
      : kind;
  const offered = kinds.find((item) => item.value === kind)?.years ?? [];
  const studying = offered.length > 0;
  // The year is known when only one fits, or when it is the one they are in.
  const year =
    yearChoice ||
    (offered.length === 1
      ? offered[0]
      : kind === "repeat"
        ? Math.max(...offered)
        : ownYear && offered.includes(ownYear)
          ? ownYear
          : 0);
  const destinations = batches.filter(
    (item) => item.year === year && !(kind === "batch" && item.id === home?.id),
  );
  const batch = !studying
    ? undefined
    : kind === "lab"
      ? home
      : (destinations.find((item) => item.id === batchChoice) ??
        (kind === "repeat"
          ? destinations.find((item) => item.id === home?.id)
          : undefined) ??
        (destinations.length === 1 ? destinations[0] : undefined));
  const labNames = new Set(students.map((student) => student.lab));
  const sameLab = labNames.size === 1 ? students[0].lab : null;
  // Everyone keeps a lab group of the same name; without one, staff must choose.
  const keepsLab =
    kind !== "lab" &&
    !!batch &&
    students.every((student) =>
      batch.labs.some(
        (lab) => lab.name.toLowerCase() === student.lab?.toLowerCase(),
      ),
    );
  const labs = (batch?.labs ?? []).filter(
    (lab) =>
      !(keepsLab || kind === "lab") ||
      lab.name.toLowerCase() !== sameLab?.toLowerCase(),
  );
  const needsLab =
    kind === "lab" ||
    (!keepsLab &&
      labs.length > 0 &&
      students.some((s) => s.year === null || s.year === batch?.year));
  // An empty field means now, so a year that is only half typed must not be taken for one.
  const from = wholeMoment(starts);
  const undated = !!starts && !from;
  const choice = {
    students: students.map((student) => student.id),
    status,
    batch: batch?.id ?? null,
    lab: labId || null,
    starts: from,
    planned,
  };
  const ready = !undated && (!studying || (!!batch && (!needsLab || !!labId)));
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
  }, [key, ready, tries]);

  const result = ready && check?.key === key ? check.result : null;
  const text = undated
    ? "Choose a year from 2000 to 2099."
    : ready && problem?.key === key
      ? problem.text
      : "";
  const serious = !!result?.needs_confirmation;
  const who =
    students.length === 1 ? students[0].name : people(students.length);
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
        warnings: confirming ? result.changes[0].warnings : null,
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
      // Somebody may have changed the student meanwhile, so the next try needs a new check.
      setCheck(undefined);
      setTries((count) => count + 1);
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
            : next
              ? planned
                ? `Change the ${next.name} plan for ${who}`
                : `Add ${who} to the ${next.name} plan`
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
                value={kind}
                onChange={(event) => {
                  const next = kinds.find(
                    (item) => item.value === event.target.value,
                  );
                  if (!next) return;
                  setKind(next.value);
                  setYearChoice(0);
                  setBatchChoice(0);
                  setLabId(0);
                }}
              >
                {kinds.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            {students.length > 1 && (
              <p className="muted small">
                To change a year or put someone on leave, choose one student.
              </p>
            )}
            {(offered.length > 1 || kind === "year" || kind === "repeat") && (
              <label className="field">
                {kind === "repeat"
                  ? "Year to repeat"
                  : kind === "year"
                    ? "New year"
                    : "Year"}
                <select
                  value={year}
                  onChange={(event) => {
                    setYearChoice(Number(event.target.value));
                    setBatchChoice(0);
                    setLabId(0);
                  }}
                >
                  {!year && <option value={0}>Choose a year</option>}
                  {offered.map((item) => (
                    <option key={item} value={item}>
                      Year {item}
                      {item === ownYear && !planned ? ", now" : ""}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {studying && kind !== "lab" && !!year && (
              <label className="field">
                {kind === "repeat" ? "Batch" : "New batch"}
                <select
                  value={batch?.id ?? 0}
                  onChange={(event) => {
                    setBatchChoice(Number(event.target.value));
                    setLabId(0);
                  }}
                >
                  {!batch && <option value={0}>Choose a batch</option>}
                  {destinations.map((item) => (
                    <option key={item.id} value={item.id}>
                      Batch {item.name}
                      {item.id === home?.id && !planned ? ", now" : ""} (
                      {sized(item.students, item.capacity)})
                    </option>
                  ))}
                </select>
              </label>
            )}
            {!!batch?.labs.length && (
              <label className="field">
                {kind === "lab"
                  ? `New lab group in Batch ${batch.name}`
                  : "Lab group"}
                <select
                  value={labId}
                  onChange={(event) => setLabId(Number(event.target.value))}
                >
                  <option value={0}>
                    {needsLab
                      ? "Choose a lab group"
                      : keepsLab
                        ? sameLab
                          ? `Keep ${sameLab}`
                          : "Everyone keeps their lab group"
                        : "Same lab name, if there is one"}
                  </option>
                  {labs.map((lab) => (
                    <option key={lab.id} value={lab.id}>
                      {lab.name} ({people(lab.students)})
                    </option>
                  ))}
                </select>
              </label>
            )}
            {!next && (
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
                {students.length === 1 &&
                  result.changes[0].warnings.map((warning) => (
                    <p key={warning}>{warning}</p>
                  ))}
                {result.notes.map((note) => (
                  <p key={note} className="over-size">
                    {note} You can still move them.
                  </p>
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
            {text}{" "}
            {ready && !result && (
              <button
                type="button"
                className="text-button"
                onClick={() => {
                  setProblem(undefined);
                  setTries((count) => count + 1);
                }}
              >
                Check again
              </button>
            )}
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
                    : next
                      ? "Add to the plan"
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
          Still planned after this: {plannedText(change.planned)} from{" "}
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
  const read = useCallback(async () => {
    setMoves(await api("roster/moves", recentMovesSchema));
    setError("");
  }, []);
  const load = useCallback(
    () => read().catch((failure) => setError(errorMessage(failure))),
    [read],
  );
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
                  className="button"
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
            await reread(read, changed);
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
              ? "Everyone goes back to their earlier study year and batch from now, and you can start the new year again. The history keeps both moves."
              : "Students go back to their earlier batch and lab from now, or to the same batch of this year if theirs is over. The history keeps both moves."}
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

// Managing a batch ---------------------------------------------------------------------------------

function AddBatchDialog({
  period,
  year,
  onClose,
  added,
}: {
  period: { id: number; name: string };
  year: number;
  onClose: () => void;
  added: (id: number, name: string) => Promise<void>;
}) {
  const heading = useId();
  const [name, setName] = useState("");
  const [size, setSize] = useState("");
  const [labs, setLabs] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog heading={heading} onDismiss={busy ? undefined : onClose}>
      <form
        className="move-form"
        onSubmit={async (event) => {
          event.preventDefault();
          setBusy(true);
          setError("");
          try {
            const { id } = await api("roster/batch/add", batchSavedSchema, {
              period: period.id,
              year,
              name: name.trim(),
              capacity: Number(size) || null,
              labs: labs
                .split(",")
                .map((lab) => lab.trim())
                .filter(Boolean),
            });
            await added(id, name.trim());
          } catch (failure) {
            setError(errorMessage(failure));
            setBusy(false);
          }
        }}
      >
        <h2 id={heading}>
          Add a batch to Year {year}, {period.name}
        </h2>
        <label className="field">
          Name
          <input
            required
            data-initial-focus
            maxLength={40}
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="For example: D"
          />
        </label>
        <SizeField value={size} onChange={setSize} />
        <label className="field">
          Lab groups, separated by commas (optional)
          <input
            value={labs}
            onChange={(event) => setLabs(event.target.value)}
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
          <button className="button primary" disabled={busy || !name.trim()}>
            {busy ? "Adding…" : "Add batch"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function SizeField({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="field">
      Size (optional)
      <input
        type="number"
        min={1}
        max={2000}
        value={value}
        placeholder="No limit"
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}

type Split = "everyone" | "unassigned" | "none";
type LabRow = {
  key: string;
  id: number | null;
  name: string;
  students: number;
};

function ManageBatchDialog({
  batch,
  canMove,
  next,
  onClose,
  saved,
}: {
  batch: BatchDirectory["batches"][number];
  /** A batch of next year: its plan changes in place, so there is no move to undo. */
  next: boolean;
  /** Giving students a lab group is a move. */
  canMove: boolean;
  /** Says whether the name or size was saved before the rest failed. */
  onClose: (saved: boolean) => void;
  saved: (message: string, removed?: boolean) => Promise<void>;
}) {
  const heading = useId();
  const [name, setName] = useState(batch.name);
  const [size, setSize] = useState(
    batch.capacity ? String(batch.capacity) : "",
  );
  const [labs, setLabs] = useState<LabRow[]>(
    batch.labs.map((lab) => ({ ...lab, key: String(lab.id) })),
  );
  /** Where the students of each removed lab go: a lab row's key, or "" for no lab. */
  const [removed, setRemoved] = useState<{ lab: LabRow; to: string }[]>([]);
  const [split, setSplit] = useState<Split>("none");
  const [check, setCheck] = useState<{ key: string; result: LabsCheck }>();
  const [problem, setProblem] = useState("");
  const [error, setError] = useState("");
  // Counts refused saves: the lab groups are then checked again.
  const [refused, setRefused] = useState(0);
  const [detailsSaved, setDetailsSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState(false);
  const close = () => onClose(detailsSaved);

  const complete = labs.every((lab) => lab.name.trim());
  const added = labs.some((lab) => !lab.id);
  const labsChanged =
    added ||
    removed.length > 0 ||
    split !== "none" ||
    labs.some(
      (lab) =>
        batch.labs.find((old) => old.id === lab.id)?.name !== lab.name.trim(),
    );
  const request = JSON.stringify({
    batch: batch.id,
    labs: labs.map(({ id, name: title }) => ({ id, name: title.trim() })),
    removed: removed.map(({ lab, to }) => ({
      id: lab.id,
      to: labs.find((item) => item.key === to)?.name.trim() ?? null,
    })),
    split: labs.length ? split : "none",
  });
  useEffect(() => {
    if (!labsChanged || !complete) return;
    let current = true;
    const timer = setTimeout(() => {
      api("roster/batch/labs-check", labsCheckSchema, JSON.parse(request))
        .then((result) => {
          if (!current) return;
          setCheck({ key: request, result });
          setProblem("");
        })
        .catch((failure) => current && setProblem(errorMessage(failure)));
    }, 250);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [request, labsChanged, complete, refused]);
  const result = labsChanged && check?.key === request ? check.result : null;
  // Until the first answer, those who study in the lab now; the answer also counts everyone else.
  const leaving = (lab: LabRow) =>
    check?.result.leaving.find((item) => item.id === lab.id)?.students ??
    lab.students;
  const notAllowed = !canMove && !!result?.moving;

  if (removing)
    return (
      <RemoveBatchDialog
        batch={batch}
        back={() => setRemoving(false)}
        onClose={close}
        done={(text) => saved(text, true)}
      />
    );

  async function save() {
    setBusy(true);
    setError("");
    try {
      const details =
        name.trim() !== batch.name ||
        Number(size || 0) !== (batch.capacity ?? 0);
      if (details) {
        await api("roster/batch/update", batchSavedSchema, {
          batch: batch.id,
          name: name.trim(),
          capacity: Number(size) || null,
        });
        setDetailsSaved(true);
      }
      let moved = 0;
      if (labsChanged && result)
        ({ moved } = await api("roster/batch/labs", labsSavedSchema, {
          ...JSON.parse(request),
          reviewed: result.reviewed,
        }));
      await saved(
        `Batch ${name.trim()} saved.${moved ? ` ${people(moved)} changed lab.${removed.length || next ? "" : " You can undo that in Recent moves."}` : ""}`,
      );
    } catch (failure) {
      setCheck(undefined);
      setRefused((count) => count + 1);
      setError(errorMessage(failure));
      setBusy(false);
    }
  }

  return (
    <Dialog heading={heading} onDismiss={busy ? undefined : close}>
      <form
        className="move-form"
        onSubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        <h2 id={heading}>
          Year {batch.year} · Batch {batch.name}
        </h2>
        <div className="two-fields">
          <label className="field">
            Name
            <input
              required
              data-initial-focus
              maxLength={40}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </label>
          <SizeField value={size} onChange={setSize} />
        </div>
        <fieldset className="lab-fields">
          <legend>Lab groups</legend>
          {labs.map((lab) => (
            <div className="lab-row" key={lab.key}>
              <input
                required
                maxLength={40}
                aria-label={lab.id ? `Name of lab ${lab.name}` : "New lab name"}
                value={lab.name}
                onChange={(event) =>
                  setLabs(
                    labs.map((item) =>
                      item.key === lab.key
                        ? { ...item, name: event.target.value }
                        : item,
                    ),
                  )
                }
              />
              <span className="muted small">
                {lab.id ? people(lab.students) : "New"}
              </span>
              <button
                type="button"
                className="button"
                aria-label={`Remove lab ${lab.name || "without a name"}`}
                onClick={() => {
                  setLabs(labs.filter((item) => item.key !== lab.key));
                  setRemoved([
                    ...removed.map((item) =>
                      item.to === lab.key ? { ...item, to: "" } : item,
                    ),
                    ...(lab.id ? [{ lab, to: "" }] : []),
                  ]);
                }}
              >
                <Trash2 size={14} aria-hidden="true" />
              </button>
            </div>
          ))}
          <div>
            <button
              type="button"
              className="text-button"
              onClick={() => {
                setLabs([
                  ...labs,
                  {
                    key: crypto.randomUUID(),
                    id: null,
                    name: "",
                    students: 0,
                  },
                ]);
                if (canMove && !added && batch.students > 0)
                  setSplit(batch.labs.length ? "unassigned" : "everyone");
              }}
            >
              <Plus size={14} aria-hidden="true" /> Add a lab group
            </button>
          </div>
          {removed
            .filter(({ lab }) => leaving(lab) > 0)
            .map(({ lab, to }) => (
              <label className="field" key={lab.key}>
                {people(leaving(lab))} from {lab.name}{" "}
                {leaving(lab) === 1 ? "goes" : "go"} to
                <select
                  value={to}
                  onChange={(event) =>
                    setRemoved(
                      removed.map((item) =>
                        item.lab.key === lab.key
                          ? { ...item, to: event.target.value }
                          : item,
                      ),
                    )
                  }
                >
                  <option value="">No lab</option>
                  {labs
                    .filter((item) => item.name.trim())
                    .map((item) => (
                      <option key={item.key} value={item.key}>
                        {item.name}
                      </option>
                    ))}
                </select>
              </label>
            ))}
          {canMove && labs.length > 0 && batch.students > 0 && (
            <div
              role="radiogroup"
              aria-label="Lab for each student"
              className="split-choices"
            >
              {(
                [
                  ["everyone", "Split everyone by roll number"],
                  ["unassigned", "Split only students without a lab"],
                  [
                    "none",
                    added
                      ? "I’ll choose by hand"
                      : "Keep everyone’s lab as it is",
                  ],
                ] satisfies [Split, string][]
              ).map(([value, label]) => (
                <label className="choice" key={value}>
                  <input
                    type="radio"
                    name="split"
                    checked={split === value}
                    onChange={() => setSplit(value)}
                  />
                  {label}
                </label>
              ))}
            </div>
          )}
        </fieldset>
        {result && (batch.students > 0 || result.moving > 0) && (
          <div className="move-changes" aria-live="polite">
            {result.labs.map((lab) => (
              <p key={lab.name}>
                <strong>{lab.name}</strong> {people(lab.students)}
                {lab.first && (
                  <span className="muted small">
                    {" "}
                    · {split === "unassigned" ? `${lab.added} new: ` : ""}
                    {lab.first === lab.last
                      ? lab.first
                      : `${lab.first} to ${lab.last}`}
                  </span>
                )}
              </p>
            ))}
            {result.without > 0 && (
              <p>{people(result.without)} without a lab</p>
            )}
            <p className="muted small">
              {result.moving
                ? `${people(result.moving)} will change lab.`
                : "Nobody changes lab."}
              {result.subjects.length > 0 &&
                ` ${result.subjects.join(", ")} was taught to a lab you are removing. Check who should take it.`}
            </p>
          </div>
        )}
        {result && result.classes.length > 0 && (
          <div className="lost-classes" aria-live="polite">
            <p>
              <strong>This batch will lose these classes.</strong> Only the lab
              you are removing has them. After you save, change the timetable
              and choose who has them.
            </p>
            <ul className="move-warnings">
              {result.classes.map((text) => (
                <li key={text}>{text}</li>
              ))}
            </ul>
          </div>
        )}
        {notAllowed && (
          <p className="field-error" role="alert">
            This gives students another lab group. Somebody whose role includes
            Manage roster has to do it.
          </p>
        )}
        {[...new Set([error, labsChanged ? problem : ""])]
          .filter(Boolean)
          .map((text) => (
            <p className="field-error" role="alert" key={text}>
              {text}
            </p>
          ))}
        <div className="dialog-actions manage-actions">
          <button
            type="button"
            className="text-button danger-text"
            disabled={busy}
            onClick={() => setRemoving(true)}
          >
            Remove batch…
          </button>
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={close}
          >
            Cancel
          </button>
          <button
            className="button primary"
            disabled={
              busy ||
              notAllowed ||
              !name.trim() ||
              !complete ||
              (labsChanged && !result)
            }
          >
            {busy ? "Saving…" : "Save"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function RemoveBatchDialog({
  batch,
  back,
  onClose,
  done,
}: {
  batch: BatchDirectory["batches"][number];
  back: () => void;
  onClose: () => void;
  done: (message: string) => Promise<void>;
}) {
  const heading = useId();
  const [affected, setAffected] = useState<BatchRemoval | null>(null);
  const [reason, setReason] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const goBack = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    // Pressing Enter twice must not remove the batch.
    if (confirming) goBack.current?.focus();
  }, [confirming]);
  useEffect(() => {
    let current = true;
    api("roster/batch/removal", batchRemovalSchema, { batch: batch.id })
      .then((result) => current && setAffected(result))
      .catch((failure) => current && setError(errorMessage(failure)));
    return () => {
      current = false;
    };
  }, [batch.id]);
  const label = `Year ${batch.year} · Batch ${batch.name}`;
  const blocked = !!affected?.students;
  const effects = affected
    ? [
        affected.posts > 0 &&
          `${affected.posts} ${affected.posts === 1 ? "post, form, poll or meeting was" : "posts, forms, polls or meetings were"} sent to it. They stay.`,
        affected.subjects.length > 0 &&
          `Taught here: ${affected.subjects.join(", ")}. Check who should take ${affected.subjects.length === 1 ? "it" : "them"} now.`,
        affected.roles > 0 &&
          `${affected.roles} staff ${affected.roles === 1 ? "role covers" : "roles cover"} only this batch.`,
      ].filter((text) => typeof text === "string")
    : [];
  return (
    <Dialog heading={heading} onDismiss={busy ? undefined : onClose}>
      <form
        className="move-form"
        onSubmit={async (event) => {
          event.preventDefault();
          if (!confirming) {
            setConfirming(true);
            return;
          }
          setBusy(true);
          setError("");
          try {
            const { deleted } = await api(
              "roster/batch/remove",
              batchRemovedSchema,
              { batch: batch.id, reason: reason.trim() },
            );
            await done(
              deleted
                ? `${label} was deleted.`
                : `${label} was removed. Its history is kept.`,
            );
          } catch (failure) {
            setError(errorMessage(failure));
            setConfirming(false);
            setBusy(false);
          }
        }}
      >
        <h2 id={heading}>
          {confirming ? `Remove ${label} for good?` : `Remove ${label}`}
        </h2>
        {!affected && !error && <p role="status">Checking…</p>}
        {blocked ? (
          <>
            <p>
              {people(affected.students)}{" "}
              {affected.students === 1 ? "is" : "are"} still in this batch or
              planned into it. Move them to another batch first, or record that
              they left, then remove it.
            </p>
            {affected.overlooked.length > 0 && (
              <>
                <p>The number on the batch does not count these:</p>
                <ul className="move-warnings">
                  {affected.overlooked.map((item) => (
                    <li key={item.registration}>
                      {item.name} ({item.registration}):{" "}
                      {[
                        !item.active && "deactivated",
                        item.starts &&
                          "has a move planned into it, which you can undo in Recent moves",
                      ]
                        .filter(Boolean)
                        .join(", ")}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </>
        ) : (
          affected && (
            <>
              <p>
                It disappears from every list. Anything that happened in it
                stays in the history. This can&rsquo;t be undone.
              </p>
              {effects.length > 0 && (
                <ul className="move-warnings">
                  {effects.map((text) => (
                    <li key={text}>{text}</li>
                  ))}
                </ul>
              )}
              {confirming ? (
                <p>
                  <strong>Reason:</strong> {reason.trim()}
                </p>
              ) : (
                <label className="field">
                  Reason
                  <input
                    required
                    maxLength={500}
                    value={reason}
                    onChange={(event) => setReason(event.target.value)}
                  />
                </label>
              )}
            </>
          )
        )}
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <button
            ref={goBack}
            type="button"
            className="button"
            disabled={busy}
            onClick={() => (confirming ? setConfirming(false) : back())}
          >
            Go back
          </button>
          {blocked ? (
            <button type="button" className="button primary" onClick={onClose}>
              See its students
            </button>
          ) : (
            <button
              className="button primary"
              disabled={busy || !affected || !reason.trim()}
            >
              {busy ? "Removing…" : confirming ? "Yes, remove it" : "Continue"}
            </button>
          )}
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
              await reread(changed);
              close();
            } catch (failure) {
              const text = errorMessage(failure);
              // Only the answer may have been lost. Then the new year is confirmed.
              const now = await api(
                "roster/batches",
                batchDirectorySchema,
              ).catch(() => null);
              if (now?.year_change?.state === "confirmed") {
                await reread(changed);
                close();
                return;
              }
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

type BatchDraft = {
  key: string;
  year: number;
  name: string;
  labs: string;
  size: string;
};

/** Next year's batches that would hold more students than their size. */
function OverSize({ draft }: { draft: YearDraft }) {
  const over = draft.batches.filter(
    (item) => item.capacity && item.students > item.capacity,
  );
  if (!over.length) return null;
  return (
    <p className="over-size">
      Over their size:{" "}
      {over
        .map(
          (item) =>
            `Year ${item.year} · Batch ${item.name} (${item.students} of ${item.capacity})`,
        )
        .join(", ")}
      . You can still continue.
    </p>
  );
}

/** What next year already has. The year change adds to it and takes nothing away. */
function AlreadyThere({ draft }: { draft: YearDraft }) {
  const subjects = draft.subjects.filter((item) => item.ready);
  return (
    <>
      {draft.kept.length > 0 && (
        <p className="muted small">
          <strong>{draft.name} already has these, and they stay:</strong>{" "}
          {draft.kept.join(", ")}. If you don&rsquo;t need them, remove them on
          the Batches page.
        </p>
      )}
      {subjects.length > 0 && (
        <p className="muted small">
          <strong>
            Subjects {draft.name} already has, and which stay as they are:
          </strong>{" "}
          {subjects.map((item) => item.label).join(", ")}.
        </p>
      )}
    </>
  );
}

function WhoConfirms({ draft }: { draft: YearDraft }) {
  if (draft.can_confirm) return null;
  return (
    <p className="notice">
      You can prepare the new year. Somebody whose role also includes Manage
      academic setup has to confirm it.
    </p>
  );
}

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
    draft.batches.map((item) => ({
      ...item,
      labs: item.labs.join(", "),
      size: item.capacity ? String(item.capacity) : "",
    })),
  );
  const [subjects, setSubjects] = useState(
    draft.subjects.filter((item) => item.copy).map((item) => item.id),
  );
  const [discarding, setDiscarding] = useState(false);
  const edit = (key: string, values: Partial<BatchDraft>) =>
    setBatches((items) =>
      items.map((item) => (item.key === key ? { ...item, ...values } : item)),
    );
  const problems = draft.subjects.filter((item) => item.problem && !item.ready);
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
          batches: batches.map(({ key, year, name: title, labs, size }) => ({
            key,
            year,
            name: title.trim(),
            capacity: Number(size) || null,
            labs: labs
              .split(",")
              .map((lab) => lab.trim())
              .filter(Boolean),
          })),
          skipped: draft.subjects
            .filter(
              (item) =>
                !item.problem && !item.ready && !subjects.includes(item.id),
            )
            .map((item) => item.id),
          reviewed: draft.reviewed.setup,
        });
      }}
    >
      <WhoConfirms draft={draft} />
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
                      Size
                      <input
                        type="number"
                        min={1}
                        max={2000}
                        placeholder="Any"
                        value={item.size}
                        onChange={(event) =>
                          edit(item.key, { size: event.target.value })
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
                      size: "",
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
            .filter((item) => !item.problem && !item.ready)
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
        <AlreadyThere draft={draft} />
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
      <OverSize draft={draft} />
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
      <WhoConfirms draft={draft} />
      <AlreadyThere draft={draft} />
      <OverSize draft={draft} />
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
              disabled={
                busy || !draft.can_confirm || !reason.trim() || !totals.moving
              }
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
