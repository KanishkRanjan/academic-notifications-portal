"use client";
import { useEffect, useState } from "react";
import { z } from "zod";
import { usePortalTab } from "../lib/portal-location";
import { api } from "../lib/api";
import {
  academicOptions,
  batchIds,
  groupedOptions,
  Picker,
  singleValue,
} from "./picker";
import {
  type AcademicData,
  errorMessage,
  outcomeSchema,
  periodAt,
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
  periodId: number | null;
  yearNumber?: number;
}) {
  return (
    <Picker
      label="Destination batch"
      nodes={academicOptions(data, periodId, { yearNumber })}
      selected={singleValue(value)}
      onChange={([id]) => onChange(Number(id))}
      disabled={!periodId}
    />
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
  const [mode, setMode] = usePortalTab(
    "progression",
    ["individual", "annual", "scheduled"] as const,
    "individual",
  );

  const [studentId, setStudentId] = useState(0);
  const [batch, setBatch] = useState(0);
  const [status, setStatus] = useState<Outcome>("active");
  const [effective, setEffective] = useState("");
  const [source, setSource] = useState(data.current_period_id ?? 0);
  const transferPeriod = periodAt(data, effective);
  const [target, setTarget] = useState(0);
  const [rolloverCohort, setRolloverCohort] = useState(0);
  const [overrideStart, setOverrideStart] = useState("");
  const [sourceBatches, setSourceBatches] = useState<string[]>([]);
  const sourcePeriod = data.periods.find((period) => period.id === source);
  const targetPeriod = data.periods.find((period) => period.id === target);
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
              <Picker
                label="Student"
                nodes={groupedOptions(
                  data.students
                    .filter((student) => student.active)
                    .map((student) => ({
                      id: student.id,
                      label: `${student.name || student.username} · ${student.registration}`,
                    })),
                )}
                selected={singleValue(studentId)}
                onChange={([id]) => {
                  setStudentId(Number(id));
                  setBatch(0);
                  setStatus("active");
                  invalidate();
                }}
              />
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
                  <label className="field">
                    Effective date and time, leave blank for now
                    <input
                      type="datetime-local"
                      value={effective}
                      onChange={(e) => {
                        if (periodAt(data, e.target.value) !== transferPeriod)
                          setBatch(0);
                        setEffective(e.target.value);
                        invalidate();
                      }}
                      onInput={(e) => {
                        if (
                          periodAt(data, e.currentTarget.value) !==
                          transferPeriod
                        )
                          setBatch(0);
                        setEffective(e.currentTarget.value);
                        invalidate();
                      }}
                    />
                  </label>
                  {terminal ? (
                    <p>
                      Retains the previous batch in history and ends active
                      subject enrolments.
                    </p>
                  ) : (
                    <BatchSelect
                      key={`${studentId}-${status}-${transferPeriod}`}
                      periodId={transferPeriod}
                      data={data}
                      value={batch}
                      onChange={(id) => {
                        setBatch(id);
                        invalidate();
                      }}
                    />
                  )}
                  {!terminal && !transferPeriod && (
                    <p className="notice">
                      No academic period covers the effective date.
                    </p>
                  )}
                  <p className="fine-print">
                    This input uses your device timezone. Academic period
                    boundaries use {data.time_zone}.
                  </p>
                </>
              )}
            </div>
          ) : (
            <>
              <div className="panel editor">
                <h3>Prepare the next academic period</h3>
                <p>
                  Students advance one study year. A matching batch name is
                  suggested when it exists. Final-year students graduate. Review
                  repeats and batch changes before scheduling.
                </p>
                <label className="field">
                  Current academic period
                  <select
                    value={source}
                    onChange={(e) => {
                      setSource(Number(e.target.value));
                      setTarget(0);
                      setOverrideStart("");
                      setSourceBatches([]);
                      setPlan(null);
                      invalidate();
                    }}
                  >
                    <option value={0}>Choose a current academic period</option>
                    {data.periods.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  Next academic period
                  <select
                    value={target}
                    disabled={!sourcePeriod}
                    onChange={(e) => {
                      setTarget(Number(e.target.value));
                      setOverrideStart("");
                      setPlan(null);
                      invalidate();
                    }}
                  >
                    <option value={0}>Choose the next academic period</option>
                    {data.periods
                      .filter(
                        (p) => sourcePeriod && p.starts > sourcePeriod.ends,
                      )
                      .map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} · starts {p.starts}
                        </option>
                      ))}
                  </select>
                </label>
                <label className="field">
                  Admission year
                  <select
                    value={rolloverCohort}
                    onChange={(event) => {
                      setRolloverCohort(Number(event.target.value));
                      setPlan(null);
                      invalidate();
                    }}
                  >
                    <option value={0}>All admission years</option>
                    {data.cohorts.map((cohort) => (
                      <option key={cohort.id} value={cohort.id}>
                        {cohort.name}
                      </option>
                    ))}
                  </select>
                </label>
                {source !== 0 && (
                  <Picker
                    label="Current batches (optional)"
                    placeholder="All batches"
                    nodes={academicOptions(data, source, {
                      selectableYears: true,
                    })}
                    selected={sourceBatches}
                    onChange={(ids) => {
                      setSourceBatches(ids);
                      setPlan(null);
                      invalidate();
                    }}
                    multiple
                  />
                )}
                {targetPeriod && (
                  <label className="field">
                    Promotion date override (optional)
                    <input
                      type="date"
                      value={overrideStart}
                      min={targetPeriod.starts}
                      max={targetPeriod.ends}
                      onChange={(event) => {
                        setOverrideStart(event.target.value);
                        setPlan(null);
                        invalidate();
                      }}
                    />
                    <span className="muted small">
                      The common start date is {targetPeriod.starts}.
                    </span>
                  </label>
                )}
                <button
                  className="button"
                  disabled={!source || !target}
                  onClick={() =>
                    void run(async () => {
                      const result = await api(
                        "roster/rollover-plan",
                        planSchema,
                        {
                          source,
                          target,
                          ...(rolloverCohort ? { cohort: rolloverCohort } : {}),
                          ...(overrideStart ? { starts: overrideStart } : {}),
                          source_batches: batchIds(data, source, sourceBatches),
                        },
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
                    <h3>
                      {rows.length} {rows.length === 1 ? "student" : "students"}{" "}
                      to review
                    </h3>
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
        <div className="empty">No pending roster changes.</div>
      ) : (
        <Picker
          label="Scheduled student"
          nodes={groupedOptions(
            schedules.map((placement) => ({
              id: placement.id,
              label: `${placement.name} · ${placement.registration} · ${new Date(placement.starts).toLocaleString()} · ${placement.batch}`,
            })),
          )}
          selected={singleValue(selected?.id ?? 0)}
          disabled={busy}
          onChange={([id]) => {
            const placement = schedules.find((item) => item.id === Number(id));
            if (placement) choose(placement);
          }}
        />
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
                      periodId={periodAt(data, selected.starts)}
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
