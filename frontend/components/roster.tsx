"use client";
import { useEffect, useState } from "react";
import { z } from "zod";
import { api } from "../lib/api";
import {
  type AcademicData,
  errorMessage,
  outcomeSchema,
  scheduledSchema,
} from "../lib/academic";

export function BatchSelect({
  data,
  value,
  onChange,
  periodId,
  yearNumber,
}: {
  data: AcademicData;
  value: number;
  onChange: (id: number) => void;
  periodId?: number;
  yearNumber?: number;
}) {
  const selected = data.batches.find((b) => b.id === value);
  const [period, setPeriod] = useState(periodId ?? selected?.period ?? 0);
  const [year, setYear] = useState(
    yearNumber ?? data.years.find((y) => y.id === selected?.year)?.number ?? 0,
  );
  const effectivePeriod = periodId ?? period;
  const batches = data.batches.filter(
    (b) =>
      b.period === effectivePeriod &&
      data.years.find((y) => y.id === b.year)?.number === year,
  );
  return (
    <div className="batch-cascade">
      {periodId === undefined && (
        <label className="field">
          Academic year
          <select
            value={period}
            onChange={(e) => {
              setPeriod(Number(e.target.value));
              setYear(0);
              onChange(0);
            }}
          >
            <option value={0}>Choose academic year</option>
            {data.periods.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
      )}
      <label className="field">
        Study year
        <select
          disabled={!effectivePeriod}
          value={year}
          onChange={(e) => {
            setYear(Number(e.target.value));
            onChange(0);
          }}
        >
          <option value={0}>Choose study year</option>
          {data.years.map((y) => (
            <option key={y.id} value={y.number}>
              Year {y.number}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        Batch
        <select
          disabled={!effectivePeriod || !year}
          value={batches.some((b) => b.id === value) ? value : 0}
          onChange={(e) => onChange(Number(e.target.value))}
        >
          <option value={0}>Choose batch</option>
          {batches.map((b) => (
            <option key={b.id} value={b.id}>
              {b.name}
            </option>
          ))}
        </select>
        {!!year && !!effectivePeriod && !batches.length && (
          <small>Create batches for this study year first.</small>
        )}
      </label>
    </div>
  );
}
type Outcome = z.infer<typeof outcomeSchema>;
const labels: Record<Outcome, string> = {
  active: "Promote / active",
  repeat: "Repeat study year",
  defer: "Defer",
  leave: "On leave",
  withdraw: "Withdraw",
  graduate: "Graduate",
};
const rowSchema = z.object({
  student_id: z.number(),
  name: z.string(),
  registration: z.string(),
  source_batch_id: z.number(),
  source_batch: z.string(),
  source_year: z.number(),
  batch_id: z.number(),
  status: outcomeSchema,
  scheduled: z.boolean(),
});
const planSchema = z.object({
  at: z.string(),
  rows: z.array(rowSchema),
  skipped: z.number(),
});
const previewSchema = z.object({
  id: z.string(),
  payload: z.object({
    at: z.string(),
    moves: z.array(
      z.object({
        student_id: z.number(),
        batch_id: z.number(),
        batch_name: z.string(),
        status: outcomeSchema,
      }),
    ),
  }),
  confirmed: z.boolean(),
});
type Row = z.infer<typeof rowSchema>;
function OutcomeSelect({
  value,
  onChange,
}: {
  value: Outcome;
  onChange: (value: Outcome) => void;
}) {
  return (
    <label className="field">
      Outcome
      <select
        value={value}
        onChange={(e) => onChange(outcomeSchema.parse(e.target.value))}
      >
        {outcomeSchema.options.map((s) => (
          <option key={s} value={s}>
            {labels[s]}
          </option>
        ))}
      </select>
    </label>
  );
}
export function RosterManager({
  data,
  changed,
}: {
  data: AcademicData;
  changed: () => Promise<void>;
}) {
  const [mode, setMode] = useState<"individual" | "annual" | "scheduled">(
    "individual",
  );
  const [studentId, setStudentId] = useState(0);
  const [batch, setBatch] = useState(0);
  const [status, setStatus] = useState<Outcome>("active");
  const [effective, setEffective] = useState("");
  const [source, setSource] = useState(0);
  const [target, setTarget] = useState(0);
  const [plan, setPlan] = useState<z.infer<typeof planSchema> | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [excluded, setExcluded] = useState<number[]>([]);
  const [preview, setPreview] = useState<z.infer<typeof previewSchema> | null>(
    null,
  );
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const student = data.students.find((s) => s.id === studentId);
  const terminal = status === "graduate" || status === "withdraw";
  function invalidate() {
    setPreview(null);
    setMessage("");
  }
  function edit(id: number, values: Partial<Pick<Row, "batch_id" | "status">>) {
    setRows((v) =>
      v.map((r) => (r.student_id === id ? { ...r, ...values } : r)),
    );
    invalidate();
  }
  async function run(action: () => Promise<void>) {
    setBusy(true);
    setMessage("");
    try {
      await action();
    } catch (e) {
      setMessage(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  const selected = rows.filter((r) => !excluded.includes(r.student_id));
  return (
    <section>
      <div className="page-heading">
        <div>
          <div className="eyebrow">STUDENT PROGRESSION</div>
          <h2>Move students with a clear plan.</h2>
          <p>
            Choose one student for a batch change, or schedule the next academic
            year for a whole cohort.
          </p>
        </div>
      </div>
      <div className="admin-tabs" aria-label="Progression mode">
        {(
          ["individual", "annual", "scheduled"] satisfies (
            "individual" | "annual" | "scheduled"
          )[]
        ).map((m) => (
          <button
            key={m}
            className={mode === m ? "selected" : ""}
            onClick={() => {
              setMode(m);
              invalidate();
            }}
          >
            {m === "individual"
              ? "Individual change"
              : m === "annual"
                ? "Annual rollover"
                : "Scheduled changes"}
          </button>
        ))}
      </div>
      {mode === "scheduled" ? (
        <ScheduledChanges data={data} changed={changed} />
      ) : (
        <fieldset disabled={busy} className="progression-fields">
          {mode === "individual" ? (
            <div className="panel editor">
              <label className="field">
                Student
                <select
                  value={studentId}
                  onChange={(e) => {
                    setStudentId(Number(e.target.value));
                    setBatch(0);
                    setStatus("active");
                    invalidate();
                  }}
                >
                  <option value={0}>Choose a student</option>
                  {data.students
                    .filter((s) => s.active)
                    .map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name || s.username} · {s.registration}
                      </option>
                    ))}
                </select>
              </label>
              {student && (
                <>
                  <p className="notice">
                    Current placement:{" "}
                    {student.batch ?? "No current membership"}
                  </p>
                  <OutcomeSelect
                    value={status}
                    onChange={(v) => {
                      setStatus(v);
                      setBatch(0);
                      invalidate();
                    }}
                  />
                  {terminal ? (
                    <p>
                      Retains the previous batch in history and ends active
                      subject enrolments.
                    </p>
                  ) : (
                    <BatchSelect
                      key={`${studentId}-${status}`}
                      data={data}
                      value={batch}
                      onChange={(id) => {
                        setBatch(id);
                        invalidate();
                      }}
                    />
                  )}
                  <label className="field">
                    Effective date and time, leave blank for now
                    <input
                      type="datetime-local"
                      value={effective}
                      onChange={(e) => {
                        setEffective(e.target.value);
                        invalidate();
                      }}
                      onInput={(e) => {
                        setEffective(e.currentTarget.value);
                        invalidate();
                      }}
                    />
                  </label>
                  <p className="fine-print">
                    This input uses your device timezone. Academic year
                    boundaries use {data.time_zone}.
                  </p>
                </>
              )}
            </div>
          ) : (
            <>
              <div className="panel editor">
                <h3>Prepare the next academic year</h3>
                <p>
                  Students advance one study year. A matching batch name is
                  suggested when it exists. Final-year students graduate. Review
                  repeats and batch changes before scheduling.
                </p>
                <label className="field">
                  Current academic year
                  <select
                    value={source}
                    onChange={(e) => {
                      setSource(Number(e.target.value));
                      setPlan(null);
                      invalidate();
                    }}
                  >
                    <option value={0}>Choose current academic year</option>
                    {data.periods.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  Next academic year
                  <select
                    value={target}
                    onChange={(e) => {
                      setTarget(Number(e.target.value));
                      setPlan(null);
                      invalidate();
                    }}
                  >
                    <option value={0}>Choose next academic year</option>
                    {data.periods
                      .filter((p) => p.id !== source)
                      .map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} · starts {p.starts}
                        </option>
                      ))}
                  </select>
                </label>
                <button
                  className="button"
                  disabled={!source || !target}
                  onClick={() =>
                    void run(async () => {
                      const result = await api(
                        "roster/rollover-plan",
                        planSchema,
                        { source, target },
                      );
                      setPlan(result);
                      setRows(result.rows);
                      setExcluded(
                        result.rows
                          .filter((r) => r.scheduled)
                          .map((r) => r.student_id),
                      );
                      invalidate();
                    })
                  }
                >
                  Prepare rollover
                </button>
              </div>
              {plan && (
                <div className="section-spaced">
                  <div className="notice">
                    <h3>{rows.length} students to review</h3>
                    <p>
                      Changes take effect automatically on{" "}
                      {new Date(plan.at).toLocaleString("en-GB", {
                        timeZone: data.time_zone,
                      })}{" "}
                      ({data.time_zone}) once scheduled. Until then their
                      current placement stays active.
                    </p>
                    <p>
                      {plan.skipped} students on leave, deferred, withdrawn or
                      graduated were omitted. Existing scheduled changes are
                      excluded. Uncheck any other student to leave their record
                      unchanged.
                    </p>
                  </div>
                  <div className="rollover-list">
                    {rows.map((r) => (
                      <article
                        className="panel rollover-row"
                        key={r.student_id}
                      >
                        <label className="check">
                          <input
                            type="checkbox"
                            checked={!excluded.includes(r.student_id)}
                            disabled={r.scheduled}
                            onChange={(e) => {
                              setExcluded((v) =>
                                e.target.checked
                                  ? v.filter((id) => id !== r.student_id)
                                  : [...v, r.student_id],
                              );
                              invalidate();
                            }}
                          />
                          <strong>
                            {r.name} · {r.registration}
                          </strong>
                        </label>
                        <p className="fine-print">
                          {r.source_batch}
                          {r.scheduled
                            ? " · Already has a scheduled change"
                            : ""}
                        </p>
                        {!excluded.includes(r.student_id) && (
                          <>
                            <OutcomeSelect
                              value={r.status}
                              onChange={(value) => {
                                const year =
                                  value === "repeat"
                                    ? r.source_year
                                    : r.source_year + 1;
                                const original = data.batches.find(
                                  (b) => b.id === r.source_batch_id,
                                );
                                const match = data.batches.find(
                                  (b) =>
                                    b.period === target &&
                                    data.years.find((y) => y.id === b.year)
                                      ?.number === year &&
                                    b.name === original?.name,
                                );
                                edit(r.student_id, {
                                  status: value,
                                  batch_id:
                                    value === "graduate" || value === "withdraw"
                                      ? r.source_batch_id
                                      : (match?.id ?? 0),
                                });
                              }}
                            />
                            {r.status !== "graduate" &&
                              r.status !== "withdraw" && (
                                <BatchSelect
                                  key={`${r.student_id}-${r.status}-${target}`}
                                  data={data}
                                  periodId={target}
                                  yearNumber={
                                    r.status === "repeat"
                                      ? r.source_year
                                      : r.source_year + 1
                                  }
                                  value={r.batch_id}
                                  onChange={(id) =>
                                    edit(r.student_id, { batch_id: id })
                                  }
                                />
                              )}
                          </>
                        )}
                      </article>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
          <button
            className="button primary section-spaced"
            disabled={
              mode === "individual"
                ? !student || !(terminal ? student.batch_id : batch)
                : !plan || !selected.length || selected.some((r) => !r.batch_id)
            }
            onClick={() =>
              void run(async () => {
                const moves =
                  mode === "annual"
                    ? selected.map((r) => ({
                        student_id: r.student_id,
                        batch_id: r.batch_id,
                        status: r.status,
                      }))
                    : [
                        {
                          student_id: studentId,
                          batch_id: terminal ? student?.batch_id : batch,
                          status,
                        },
                      ];
                const result = await api("roster/preview", previewSchema, {
                  operation_id: crypto.randomUUID(),
                  at:
                    mode === "annual"
                      ? plan?.at
                      : effective
                        ? new Date(effective).toISOString()
                        : new Date().toISOString(),
                  moves,
                });
                setPreview(result);
              })
            }
          >
            Review {mode === "annual" ? "rollover" : "change"}
          </button>
          {mode === "annual" && plan && selected.some((r) => !r.batch_id) && (
            <p role="status">
              Choose a destination batch for every included student before
              reviewing.
            </p>
          )}
          {preview && (
            <div className="notice section-spaced">
              <h3>
                {preview.payload.moves.length} changes ready to{" "}
                {mode === "annual" ? "schedule" : "confirm"}
              </h3>
              <p>
                Effective{" "}
                {new Date(preview.payload.at).toLocaleString("en-GB", {
                  timeZone: data.time_zone,
                })}{" "}
                ({data.time_zone}). Earlier memberships and notification history
                are retained.
              </p>
              {preview.payload.moves.map((m) => (
                <p key={m.student_id}>
                  {data.students.find((s) => s.id === m.student_id)?.name} →{" "}
                  {m.batch_name} · {labels[m.status]}
                </p>
              ))}
              <button
                className="button primary"
                disabled={preview.confirmed}
                onClick={() =>
                  void run(async () => {
                    await api(
                      "roster/confirm",
                      z.object({ confirmed: z.boolean() }),
                      { operation_id: preview.id },
                    );
                    setPreview({ ...preview, confirmed: true });
                    await changed();
                    setPlan(null);
                    setMessage(
                      "Changes saved. Scheduled placements activate automatically at their effective time.",
                    );
                  })
                }
              >
                {preview.confirmed
                  ? "Saved"
                  : mode === "annual"
                    ? "Schedule annual rollover"
                    : "Confirm change"}
              </button>
            </div>
          )}
        </fieldset>
      )}
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
    </section>
  );
}

type Scheduled = z.infer<typeof scheduledSchema>[number];
function ScheduledChanges({
  data,
  changed,
}: {
  data: AcademicData;
  changed: () => Promise<void>;
}) {
  const [schedules, setSchedules] = useState<Scheduled[] | null>(null);
  const [selected, setSelected] = useState<Scheduled | null>(null);
  const [action, setAction] = useState<"replace" | "cancel">("replace");
  const [batch, setBatch] = useState(0);
  const [outcome, setOutcome] = useState<Outcome>("active");
  const [reason, setReason] = useState("");
  const [review, setReview] = useState<{ id: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  async function load() {
    setSchedules(await api("roster/scheduled", scheduledSchema));
  }
  useEffect(() => {
    void load().catch((e) => setMessage(errorMessage(e)));
  }, []);
  const terminal = outcome === "graduate" || outcome === "withdraw";
  const destination = terminal ? selected?.previous_batch_id : batch;
  const batchLabel = data.batches.find((b) => b.id === destination)?.label;
  function choose(s: Scheduled) {
    setSelected(s);
    setBatch(s.batch_id);
    setOutcome(s.status);
    setAction("replace");
    setReason("");
    setReview(null);
    setMessage("");
  }
  return (
    <section className="section-spaced">
      <h3>Correct a pending placement</h3>
      <p>
        Change a batch or repeat-year decision before it takes effect, or cancel
        it to restore the prior placement. The original schedule and reason
        remain in history. To change the date, cancel this schedule and create a
        new one.
      </p>
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      {schedules === null ? (
        <p>Loading scheduled changes…</p>
      ) : !schedules.length ? (
        <div className="panel empty">No pending roster changes.</div>
      ) : (
        <label className="field">
          Scheduled student
          <select
            aria-label="Scheduled student"
            disabled={busy}
            value={selected?.id ?? 0}
            onChange={(e) => {
              const s = schedules.find((s) => s.id === Number(e.target.value));
              if (s) choose(s);
              else setSelected(null);
            }}
          >
            <option value={0}>Choose a scheduled student</option>
            {schedules.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} · {s.registration} ·{" "}
                {new Date(s.starts).toLocaleString()} · {s.batch}
              </option>
            ))}
          </select>
        </label>
      )}
      {selected && (
        <fieldset className="panel editor scheduled-editor" disabled={busy}>
          <div className="notice">
            <strong>{selected.name}</strong>
            <p>
              {selected.previous_batch ?? "No prior placement"} →{" "}
              {selected.batch} · {labels[selected.status]}
            </p>
            <p>
              Scheduled for{" "}
              {new Date(selected.starts).toLocaleString("en-GB", {
                timeZone: data.time_zone,
              })}{" "}
              ({data.time_zone}).
            </p>
          </div>
          {selected.has_later_change ? (
            <p role="alert">
              This student has a later scheduled change. Correct that later
              change first.
            </p>
          ) : (
            <>
              <label className="field">
                Correction
                <select
                  aria-label="Correction"
                  value={action}
                  onChange={(e) => {
                    setAction(
                      z.enum(["replace", "cancel"]).parse(e.target.value),
                    );
                    setReview(null);
                  }}
                >
                  <option value="replace">Replace planned placement</option>
                  <option value="cancel">Cancel planned change</option>
                </select>
              </label>
              {action === "replace" && (
                <>
                  <OutcomeSelect
                    value={outcome}
                    onChange={(v) => {
                      setOutcome(v);
                      setBatch(0);
                      setReview(null);
                    }}
                  />
                  {terminal ? (
                    <p>
                      The prior batch remains in history; active subject
                      enrolments end at the scheduled time.
                    </p>
                  ) : (
                    <BatchSelect
                      key={selected.id + "-" + outcome}
                      data={data}
                      value={batch}
                      onChange={(id) => {
                        setBatch(id);
                        setReview(null);
                      }}
                    />
                  )}
                </>
              )}
              {action === "cancel" && (
                <p>
                  The prior placement will continue until its original end date,
                  if any. Any existing notifications, acknowledgements and
                  responses stay unchanged.
                </p>
              )}
              <label className="field">
                Reason for correction
                <textarea
                  aria-label="Reason for correction"
                  value={reason}
                  maxLength={500}
                  onChange={(e) => {
                    setReason(e.target.value);
                    setReview(null);
                  }}
                  required
                  rows={3}
                />
              </label>
              <button
                className="button"
                disabled={
                  !reason.trim() || (action === "replace" && !destination)
                }
                onClick={() => setReview({ id: crypto.randomUUID() })}
              >
                Review correction
              </button>
              {review && (
                <div className="notice">
                  <h4>
                    {action === "cancel"
                      ? "Cancel this scheduled change?"
                      : "Replace this scheduled placement?"}
                  </h4>
                  <p>
                    {selected.name}:{" "}
                    {action === "cancel"
                      ? `restore ${selected.previous_batch ?? "no placement"}`
                      : `${batchLabel ?? "Previous batch"} · ${labels[outcome]}`}
                  </p>
                  <p>Reason: {reason.trim()}</p>
                  <button
                    className="button primary"
                    onClick={async () => {
                      setBusy(true);
                      setMessage("");
                      try {
                        await api(
                          "roster/correct",
                          z.object({ ok: z.boolean(), id: z.string() }),
                          {
                            operation_id: review.id,
                            membership_id: selected.id,
                            action,
                            reason: reason.trim(),
                            ...(action === "replace"
                              ? { batch_id: destination, status: outcome }
                              : {}),
                          },
                        );
                        setSelected(null);
                        setReview(null);
                        await load();
                        await changed();
                        setMessage(
                          action === "cancel"
                            ? "Scheduled change cancelled. The prior placement is restored."
                            : "Replacement scheduled. The original change remains in history.",
                        );
                      } catch (e) {
                        setMessage(errorMessage(e));
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    Confirm{" "}
                    {action === "cancel" ? "cancellation" : "replacement"}
                  </button>
                </div>
              )}
            </>
          )}
        </fieldset>
      )}
    </section>
  );
}
