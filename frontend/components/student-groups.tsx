"use client";

import { groupedOptions, Picker, type PickerNode } from "./picker";
import { useEffect, useId, useMemo, useState, type FormEvent } from "react";
import { Plus, Trash2 } from "lucide-react";
import { z } from "zod";
import { api, dateLabel } from "../lib/api";
import { errorMessage, type AcademicData } from "../lib/academic";
import { Dialog, FileField } from "./interaction";
import { moment } from "../lib/reports";
import { reread } from "../lib/reread";

const personSchema = z.object({
  id: z.number(),
  name: z.string(),
  registration: z.string(),
  cohort: z.number(),
  year: z.number().nullable(),
  period: z.number().nullable(),
  batch: z.string().nullable(),
  lab: z.string().nullable(),
  minor_id: z.number().nullable(),
  minor_group_id: z.number().nullable(),
  minor: z.string().nullable(),
  minor_group: z.string().nullable(),
  /** A minor that starts later. */
  minor_planned: z.object({ name: z.string(), starts: z.string() }).nullable(),
  minor_group_pending: z.boolean(),
});
const groupsSchema = z.object({
  can_setup: z.boolean(),
  can_move: z.boolean(),
  cohorts: z.array(
    z.object({ id: z.number(), name: z.string(), admission_year: z.number() }),
  ),
  batches: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      year: z.number(),
      period: z.number(),
      capacity: z.number().nullable(),
      labs: z.array(z.string()),
    }),
  ),
  minors: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      groups: z.array(z.object({ id: z.number(), name: z.string() })),
    }),
  ),
  students: z.array(personSchema),
});
const previewSchema = z.object({
  id: z.string().nullable(),
  /** The day that staff chose, or null when placements start with the confirmation. */
  at: z.string().nullable(),
  errors: z.array(
    z.object({ line: z.number().nullable(), message: z.string() }),
  ),
  batches: z.array(
    z.object({
      key: z.string(),
      name: z.string(),
      id: z.number().nullable(),
      capacity: z.number().nullable(),
      previous_capacity: z.number().nullable(),
      count: z.number().optional(),
      labs: z.array(
        z.object({
          key: z.string(),
          name: z.string(),
          count: z.number().optional(),
        }),
      ),
    }),
  ),
  rows: z.array(
    z.object({
      name: z.string(),
      file_name: z.string().nullable(),
      registration: z.string(),
      batch: z.string().optional(),
      lab: z.string().nullable().optional(),
      before_batch: z.string().nullable(),
      before_lab: z.string().nullable(),
      minor_name: z.string().nullable(),
      minor_group_name: z.string().nullable(),
    }),
  ),
});
const appliedSchema = z.object({ count: z.number() });
const strategies = z.enum(["file", "balanced"]);
type Person = z.infer<typeof personSchema>;
type Directory = z.infer<typeof groupsSchema>;
type BatchDraft = {
  key: number;
  name: string;
  labs: string;
  capacity: string;
  /** An existing batch, whose size is taken away when the field is emptied. */
  reused: boolean;
};

function useStudentGroups() {
  const [directory, setDirectory] = useState<Directory | null>(null);
  const [error, setError] = useState("");
  async function refresh() {
    setDirectory(await api("student-groups", groupsSchema));
    setError("");
  }
  useEffect(() => {
    refresh().catch((failure) => setError(errorMessage(failure)));
  }, []);
  return { directory, error, refresh };
}

function StudentPicker({
  students,
  selected,
  onChange,
}: {
  students: Person[];
  selected: number[];
  onChange: (ids: number[]) => void;
}) {
  const [search, setSearch] = useState("");
  const matches = useMemo(() => {
    const term = search.trim().toLowerCase();
    return students.filter((person) =>
      [person.name, person.registration, person.batch, person.minor].some(
        (value) => value?.toLowerCase().includes(term),
      ),
    );
  }, [search, students]);
  const selectedSet = new Set(selected);
  return (
    <fieldset className="group-student-picker">
      <legend>Select existing students</legend>
      {!students.length ? (
        <p className="student-picker-empty">
          No existing students match these filters.
        </p>
      ) : (
        <>
          <label className="field student-picker-search">
            Find students
            <input
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Name, roll number, batch or minor"
            />
          </label>
          <div className="student-picker-toolbar">
            <span className="muted small" aria-live="polite">
              {selected.length} selected
            </span>
            <div className="student-picker-actions">
              {!!matches.length && (
                <button
                  type="button"
                  className="button"
                  disabled={matches.every((person) =>
                    selectedSet.has(person.id),
                  )}
                  onClick={() =>
                    onChange([
                      ...new Set([
                        ...selected,
                        ...matches.map((person) => person.id),
                      ]),
                    ])
                  }
                >
                  Select matches
                </button>
              )}
              {!!selected.length && (
                <button
                  type="button"
                  className="button"
                  onClick={() => onChange([])}
                >
                  Clear selection
                </button>
              )}
            </div>
          </div>
          {matches.length ? (
            <div className="student-picker-results">
              {matches.slice(0, 50).map((person) => (
                <label key={person.id} className="choice">
                  <input
                    type="checkbox"
                    checked={selectedSet.has(person.id)}
                    onChange={(event) =>
                      onChange(
                        event.target.checked
                          ? [...selected, person.id]
                          : selected.filter((id) => id !== person.id),
                      )
                    }
                  />
                  <span>
                    <strong>{person.name}</strong>
                    <span className="student-picker-detail">
                      {[
                        person.registration,
                        person.batch ?? "No batch",
                        person.lab,
                        person.minor,
                        person.minor_group,
                        person.minor_group_pending
                          ? "Minor group pending"
                          : null,
                        person.minor_planned &&
                          `${person.minor_planned.name} from ${dateLabel(person.minor_planned.starts)}`,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                  </span>
                </label>
              ))}
            </div>
          ) : (
            <p className="student-picker-empty">
              No students match your search.
            </p>
          )}
          {matches.length > 50 && (
            <p className="muted small">
              Showing 50 of {matches.length} matches. Search to narrow the list.
            </p>
          )}
        </>
      )}
    </fieldset>
  );
}

function excelContent(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("Could not read the Excel file."));
    reader.onload = () => {
      if (typeof reader.result !== "string") {
        reject(new Error("Could not read the Excel file."));
        return;
      }
      resolve(reader.result.slice(reader.result.indexOf(",") + 1));
    };
    reader.readAsDataURL(file);
  });
}

export function StudentGroupSetup({
  data,
  changed,
}: {
  data: AcademicData;
  changed: () => Promise<void>;
}) {
  const { directory, error, refresh } = useStudentGroups();
  const currentPeriod = data.periods.find(
    (item) => item.id === data.current_period_id,
  );
  const period = currentPeriod?.id;
  const [admissionChoice, setAdmissionChoice] = useState("");
  const [customAdmissionYear, setCustomAdmissionYear] = useState("");
  const [differentYear, setDifferentYear] = useState(false);
  const [overrideYear, setOverrideYear] = useState(0);
  const [starts, setStarts] = useState("");
  const [drafts, setDrafts] = useState<BatchDraft[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [strategyChoice, setStrategy] =
    useState<z.infer<typeof strategies>>("file");
  // Students ticked from the list without a file have no assignments to read.
  const noFile = !file && selected.length > 0;
  const strategy = noFile ? "balanced" : strategyChoice;
  const [moveExisting, setMoveExisting] = useState(false);
  const [sendWelcome, setSendWelcome] = useState(false);
  const [preview, setPreview] = useState<z.infer<typeof previewSchema> | null>(
    null,
  );
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [failure, setFailure] = useState("");
  const update = () => {
    setPreview(null);
    setMessage("");
    setFailure("");
  };
  const periodStartYear = Number(currentPeriod?.starts.slice(0, 4));
  const admissionYear = Number(
    admissionChoice === "other" ? customAdmissionYear : admissionChoice,
  );
  const validAdmission =
    Number.isInteger(admissionYear) &&
    admissionYear >= 2000 &&
    admissionYear <= 2199;
  const cohort = directory?.cohorts.find(
    (item) => item.admission_year === admissionYear,
  )?.id;
  const admissionOptions = [
    ...new Set([
      ...(directory?.cohorts.map((item) => item.admission_year) ?? []),
      ...data.years.map((item) => periodStartYear - item.number + 1),
    ]),
  ]
    .filter(Number.isFinite)
    .sort((a, b) => b - a);
  const expectedYear = validAdmission
    ? data.years.find(
        (item) => item.number === periodStartYear - admissionYear + 1,
      )?.number
    : undefined;
  const year = differentYear ? overrideYear : (expectedYear ?? 0);

  function resetGroups() {
    setDrafts([]);
    setSelected([]);
    update();
  }

  function chooseRoster(next: File) {
    update();
    if (!/\.(csv|xlsx)$/i.test(next.name) || next.size > 1_000_000) {
      setFailure("Choose a CSV or Excel (.xlsx) roster smaller than 1 MB.");
      return;
    }
    setFile(next);
  }

  const draftNames = new Set(
    drafts.map((draft) => draft.name.trim().toLowerCase()),
  );
  const available =
    directory?.batches.filter(
      (batch) =>
        batch.period === period &&
        batch.year === year &&
        !draftNames.has(batch.name.toLowerCase()),
    ) ?? [];
  const students =
    directory?.students.filter(
      (student) =>
        student.cohort === cohort &&
        (student.year === null ||
          (student.year === year && student.period === period)),
    ) ?? [];

  function appendBatch(batch?: Directory["batches"][number]) {
    update();
    setDrafts((items) => [
      ...items,
      {
        key: Math.max(0, ...items.map((item) => item.key)) + 1,
        name: batch?.name ?? "",
        labs: batch?.labs.join(", ") ?? "",
        capacity: batch?.capacity?.toString() ?? "",
        reused: !!batch,
      },
    ]);
  }

  async function prepare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!validAdmission || !year) return;
    update();
    setBusy(true);
    try {
      const excel = !!file?.name.toLowerCase().endsWith(".xlsx");
      setPreview(
        await api("student-groups/preview", previewSchema, {
          ...(cohort ? { cohort } : { admission_year: admissionYear }),
          period,
          year,
          ...(starts ? { starts } : {}),
          strategy,
          change_placements: moveExisting,
          send_welcome: sendWelcome,
          students: selected,
          batches: drafts.map((draft) => ({
            name: draft.name,
            labs: draft.labs
              .split(",")
              .map((lab) => lab.trim())
              .filter(Boolean),
            ...(draft.capacity
              ? { capacity: Number(draft.capacity) }
              : draft.reused
                ? { capacity: null }
                : {}),
          })),
          file_type: excel ? "xlsx" : "csv",
          file: file
            ? excel
              ? await excelContent(file)
              : await file.text()
            : "",
        }),
      );
    } catch (err) {
      setFailure(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!preview?.id) return;
    setBusy(true);
    setFailure("");
    try {
      const result = await api("student-groups/confirm", appliedSchema, {
        operation_id: preview.id,
        reason,
      });
      setPreview(null);
      setSelected([]);
      setReason("");
      setMessage(
        result.count
          ? `Group setup applied for ${result.count} ${result.count === 1 ? "student" : "students"}.`
          : "Group setup saved.",
      );
      await reread(refresh, changed);
    } catch (err) {
      setFailure(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (!directory)
    return error ? (
      <p role="alert">{error}</p>
    ) : (
      <p role="status">Loading student groups…</p>
    );

  if (!currentPeriod)
    return (
      <p className="notice">
        Set up the current academic period in College calendar before placing
        students.
      </p>
    );

  return (
    <section>
      <h2>Set up student groups</h2>
      <p className="muted small">
        Academic period {currentPeriod.name}. Set up batches and their lab
        groups. Preview placements before applying them.
      </p>
      <form onSubmit={(event) => void prepare(event)} className="editor">
        <fieldset className="group-setup-fields" disabled={busy}>
          <div className="two-columns group-setup-context">
            <div className="group-admission">
              <Picker
                label="Admission year"
                placeholder="Choose when students joined"
                nodes={[
                  ...admissionOptions.map((entry) => {
                    const studyYear = periodStartYear - entry + 1;
                    return {
                      value: String(entry),
                      label: `${entry}–${entry + 4}${studyYear >= 1 && studyYear <= 4 ? ` · Year ${studyYear}` : ""}`,
                    };
                  }),
                  { value: "other", label: "Enter another admission year" },
                ]}
                selected={admissionChoice ? [admissionChoice] : []}
                onChange={([value]) => {
                  setAdmissionChoice(value);
                  setCustomAdmissionYear("");
                  setDifferentYear(false);
                  setOverrideYear(0);
                  resetGroups();
                }}
              />
              {admissionChoice === "other" && (
                <label className="field">
                  Year students joined
                  <input
                    type="number"
                    min={2000}
                    max={2199}
                    placeholder="e.g. 2024"
                    required
                    value={customAdmissionYear}
                    onChange={(event) => {
                      setCustomAdmissionYear(event.target.value);
                      setDifferentYear(false);
                      setOverrideYear(0);
                      resetGroups();
                    }}
                  />
                </label>
              )}
              {validAdmission && (
                <>
                  {!expectedYear && (
                    <p className="muted small">
                      Choose a study year for this admission group.
                    </p>
                  )}
                  {expectedYear && (
                    <label className="choice study-year-option">
                      <input
                        type="checkbox"
                        checked={differentYear}
                        onChange={(event) => {
                          setDifferentYear(event.target.checked);
                          setOverrideYear(0);
                          resetGroups();
                        }}
                      />
                      Use a different study year
                    </label>
                  )}
                  {(!expectedYear || differentYear) && (
                    <label className="field">
                      Study year
                      <select
                        required
                        value={overrideYear || ""}
                        onChange={(event) => {
                          setDifferentYear(true);
                          setOverrideYear(Number(event.target.value));
                          resetGroups();
                        }}
                      >
                        <option value="">Choose a study year</option>
                        {data.years.map((item) => (
                          <option key={item.id} value={item.number}>
                            Year {item.number}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                </>
              )}
            </div>
            <label className="field">
              Batch membership begins (optional)
              <input
                type="date"
                max={currentPeriod.ends}
                value={starts}
                onChange={(event) => {
                  setStarts(event.target.value);
                  update();
                }}
              />
              <span className="muted small">
                Leave blank to start today. For an existing batch, enter the
                date students actually joined it.
              </span>
            </label>
          </div>
          <section
            className="group-batches"
            aria-labelledby="group-batches-heading"
          >
            <div className="group-batches-heading">
              <h3 id="group-batches-heading">Batches and lab groups</h3>
              {directory.can_setup && (
                <button
                  type="button"
                  className="button"
                  disabled={!year || drafts.length >= 4}
                  onClick={() => appendBatch()}
                >
                  <Plus size={16} aria-hidden="true" />
                  Add batch
                </button>
              )}
            </div>
            {available.length > 0 && (
              <div className="group-batch-reuse">
                <p className="muted small">
                  Reuse an existing batch with its size and lab groups. You can
                  add lab groups, but keep the ones it has.
                </p>
                <Picker
                  label="Reuse a batch"
                  nodes={groupedOptions(
                    available.map((batch) => ({
                      id: batch.id,
                      label: batch.name,
                    })),
                  )}
                  selected={[]}
                  disabled={drafts.length >= 4}
                  onChange={([id]) => {
                    const batch = available.find(
                      (item) => item.id === Number(id),
                    );
                    if (batch) appendBatch(batch);
                  }}
                />
              </div>
            )}
            <div className="group-batch-list">
              {drafts.map((draft, index) => (
                <fieldset className="group-batch-card" key={draft.key}>
                  <legend>Batch {index + 1}</legend>
                  <div className="group-batch-header">
                    <strong aria-hidden="true">Batch {index + 1}</strong>
                    <button
                      type="button"
                      className="button group-batch-remove"
                      aria-label={`Remove batch ${index + 1}`}
                      onClick={() => {
                        setDrafts((items) =>
                          items.filter((item) => item.key !== draft.key),
                        );
                        update();
                      }}
                    >
                      <Trash2 size={16} aria-hidden="true" />
                      Remove
                    </button>
                  </div>
                  <div className="group-batch-fields">
                    {(
                      [
                        ["name", "Batch name", "text"],
                        ["capacity", "Classroom capacity (optional)", "number"],
                        [
                          "labs",
                          "Lab groups, separated by commas (optional)",
                          "text",
                        ],
                      ] as const
                    ).map(([field, label, type]) => (
                      <label className="field" key={field}>
                        {label}
                        <input
                          disabled={!directory.can_setup}
                          {...(type === "number"
                            ? { type, min: 1, max: 2000 }
                            : field === "name"
                              ? { type, required: true, maxLength: 40 }
                              : { type })}
                          value={draft[field]}
                          onChange={(event) => {
                            const value = event.target.value;
                            setDrafts((items) =>
                              items.map((item) =>
                                item.key === draft.key
                                  ? { ...item, [field]: value }
                                  : item,
                              ),
                            );
                            update();
                          }}
                        />
                      </label>
                    ))}
                  </div>
                </fieldset>
              ))}
            </div>
            {!directory.can_setup && drafts.length > 0 && (
              <p className="muted small">
                You need Manage academic setup to change a batch.
              </p>
            )}
          </section>
          {!!cohort && directory.can_move && (
            <StudentPicker
              students={students}
              selected={selected}
              onChange={(ids) => {
                setSelected(ids);
                update();
              }}
            />
          )}
          <div
            className={`roster-upload${dragging ? " dragging" : ""}`}
            onDragOver={(event) => {
              if (busy || !event.dataTransfer.types.includes("Files")) return;
              event.preventDefault();
              event.dataTransfer.dropEffect = "copy";
              setDragging(true);
            }}
            onDragLeave={(event) => {
              if (
                !(event.relatedTarget instanceof Node) ||
                !event.currentTarget.contains(event.relatedTarget)
              ) {
                setDragging(false);
              }
            }}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              if (busy) return;
              if (event.dataTransfer.files.length !== 1) {
                update();
                setFailure("Drop one roster file at a time.");
                return;
              }
              chooseRoster(event.dataTransfer.files[0]);
            }}
          >
            <label className="field">
              Roster file (optional)
              <span className="muted small">
                Drop a CSV or Excel (.xlsx) file here, or choose a file.
              </span>
              <FileField
                accept=".csv,.xlsx"
                chosen={file?.name ?? ""}
                disabled={busy}
                onChange={(event) => {
                  const selectedFile = event.currentTarget.files?.[0];
                  if (selectedFile) chooseRoster(selectedFile);
                  event.currentTarget.value = "";
                }}
              />
            </label>
            <span role="status" className="visually-hidden">
              {file && `${file.name} chosen`}
            </span>
            {file && (
              <div className="roster-upload-file">
                <button
                  type="button"
                  className="text-button"
                  onClick={() => {
                    setFile(null);
                    update();
                  }}
                >
                  Remove file
                </button>
              </div>
            )}
          </div>
          <a className="text-button" href="/student-groups-roster.csv" download>
            Download roster template
          </a>
          <label className="choice">
            <input
              type="checkbox"
              checked={sendWelcome}
              onChange={(event) => {
                setSendWelcome(event.target.checked);
                update();
              }}
            />
            Email Google sign-in instructions to new students
          </label>
          <label className="field">
            Batch and lab assignment
            <select
              value={strategy}
              onChange={(event) => {
                setStrategy(strategies.parse(event.target.value));
                update();
              }}
            >
              <option value="file" disabled={noFile}>
                Use batch and lab assignments from the file
              </option>
              <option value="balanced">
                Balance across configured batches and labs
              </option>
            </select>
          </label>
          {directory.can_move && (
            <label className="choice">
              <input
                type="checkbox"
                checked={moveExisting}
                onChange={(event) => {
                  setMoveExisting(event.target.checked);
                  update();
                }}
              />
              Allow changes to existing batch and lab assignments
            </label>
          )}
          <button
            className="button primary"
            disabled={!period || !year || !drafts.length || !validAdmission}
          >
            {busy ? "Preparing…" : "Preview group setup"}
          </button>
        </fieldset>
      </form>
      {(failure || error) && (
        <p role="alert" className="error">
          {failure || error}
        </p>
      )}
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      {preview && (
        <section className="panel section-spaced">
          <h3>Group setup preview</h3>
          {preview.errors.length > 0 ? (
            <div role="alert" className="error">
              <p>
                Fix {preview.errors.length} roster{" "}
                {preview.errors.length === 1 ? "error" : "errors"} before
                confirming.
              </p>
              <ul>
                {preview.errors.map((item, index) => (
                  <li key={index}>
                    {item.line ? `Row ${item.line}. ` : ""}
                    {item.message}
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <>
              <p>
                {preview.at
                  ? `Placements take effect ${moment(preview.at, data.time_zone)}.`
                  : "Placements take effect when you confirm."}
              </p>
              <ul>
                {preview.batches.map((batch) => (
                  <li key={batch.key}>
                    {[
                      batch.name,
                      `${batch.count} ${batch.count === 1 ? "student" : "students"}`,
                      ...batch.labs.map((lab) => `${lab.name}: ${lab.count}`),
                      ...(batch.id && batch.capacity !== batch.previous_capacity
                        ? [
                            `${batch.capacity ? `New capacity ${batch.capacity}` : "No capacity"}${batch.previous_capacity ? `, was ${batch.previous_capacity}` : ""}`,
                          ]
                        : []),
                    ].join(" · ")}
                  </li>
                ))}
              </ul>
              {preview.rows.length > 0 && (
                <div
                  className="table-wrap"
                  role="region"
                  aria-label="Proposed placements"
                  tabIndex={0}
                >
                  <table className="stacked-table">
                    <thead>
                      <tr>
                        <th>Student</th>
                        <th>Previous placement</th>
                        <th>Proposed placement</th>
                        <th>Minor from file</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.rows.map((row) => (
                        <tr key={row.registration}>
                          <td>
                            {row.name} · {row.registration}
                            {row.file_name && (
                              <small>
                                The file says {row.file_name}. The name stays as
                                it is.
                              </small>
                            )}
                          </td>
                          <td data-label="Previous placement">
                            {[row.before_batch, row.before_lab]
                              .filter(Boolean)
                              .join(" · ") || "Unassigned"}
                          </td>
                          <td data-label="Proposed placement">
                            {[row.batch, row.lab].filter(Boolean).join(" · ")}
                          </td>
                          <td data-label="Minor from file">
                            {[row.minor_name, row.minor_group_name]
                              .filter(Boolean)
                              .join(" · ") || "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <form onSubmit={(event) => void apply(event)}>
                <label className="field">
                  Reason for setup
                  <input
                    required
                    maxLength={500}
                    value={reason}
                    onChange={(event) => setReason(event.target.value)}
                  />
                </label>
                <button disabled={busy} className="button primary">
                  Confirm group setup
                </button>
              </form>
            </>
          )}
        </section>
      )}
    </section>
  );
}

function MinorGroupFields({
  legend = "Groups (optional)",
  groups,
  setGroups,
}: {
  legend?: string;
  groups: string[];
  setGroups: (groups: string[]) => void;
}) {
  return (
    <fieldset className="minor-group-fields">
      <legend>{legend}</legend>
      {groups.map((group, index) => (
        <div className="minor-group-row" key={index}>
          <label className="field">
            Group {index + 1} name
            <input
              value={group}
              required
              maxLength={40}
              onChange={(event) =>
                setGroups(
                  groups.map((name, position) =>
                    position === index ? event.target.value : name,
                  ),
                )
              }
            />
          </label>
          <button
            type="button"
            className="button"
            aria-label={`Remove group ${index + 1}`}
            onClick={() =>
              setGroups(groups.filter((_, position) => position !== index))
            }
          >
            Remove
          </button>
        </div>
      ))}
      <button
        type="button"
        className="button"
        disabled={groups.length >= 20}
        onClick={() => setGroups([...groups, ""])}
      >
        <Plus size={16} /> Add group
      </button>
    </fieldset>
  );
}

/** Create a minor, or add groups to one that exists. */
function MinorDialog({
  minor,
  onClose,
  saved,
}: {
  minor?: Directory["minors"][number];
  onClose: () => void;
  saved: (id: number, message: string) => Promise<void>;
}) {
  const heading = useId();
  const [name, setName] = useState("");
  const [groups, setGroups] = useState<string[]>(minor ? [""] : []);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setProblem("");
    const names = groups.map((item) => item.trim());
    try {
      const { id } = await api(
        minor
          ? "student-groups/add-minor-groups"
          : "student-groups/create-minor",
        z.object({ id: z.number() }),
        minor ? { minor: minor.id, groups: names } : { name, groups: names },
      );
      await saved(
        id,
        minor ? `Groups added to ${minor.name}.` : `${name.trim()} added.`,
      );
    } catch (err) {
      setProblem(errorMessage(err));
      setBusy(false);
    }
  }
  return (
    <Dialog heading={heading} onDismiss={busy ? undefined : onClose}>
      <form className="move-form" onSubmit={(event) => void save(event)}>
        <h2 id={heading}>
          {minor ? `Add groups to ${minor.name}` : "Add a minor"}
        </h2>
        {minor ? (
          <p className="muted small">
            {minor.groups.length
              ? `Groups now: ${minor.groups.map((group) => group.name).join(", ")}`
              : "It has no groups yet."}
          </p>
        ) : (
          <label className="field">
            Minor name
            <input
              required
              maxLength={100}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </label>
        )}
        <MinorGroupFields
          legend={minor ? "New groups" : undefined}
          groups={groups}
          setGroups={setGroups}
        />
        {problem && (
          <p className="field-error" role="alert">
            {problem}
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
          <button
            className="button primary"
            disabled={busy || (!!minor && !groups.length)}
          >
            {busy ? "Saving…" : minor ? "Add groups" : "Add minor"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

const allocationFilters = z.enum(["minor", "group", "all"]);

export function MinorAllocations() {
  const { directory, error, refresh } = useStudentGroups();
  const [cohort, setCohort] = useState(0);
  const [selected, setSelected] = useState<number[]>([]);
  const [destination, setDestination] = useState("");
  // The minor getting new groups, or "new" to add a minor.
  const [editing, setEditing] = useState<number | "new" | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");
  const [message, setMessage] = useState("");
  const [filter, setFilter] =
    useState<z.infer<typeof allocationFilters>>("minor");
  const [minorId, groupId] = destination.split(":").map(Number);
  const pendingOnly = filter === "group";
  const chosenMinor = directory?.minors.find((minor) => minor.id === minorId);
  const chosenGroup = chosenMinor?.groups.find((group) => group.id === groupId);
  const destinationName = chosenMinor
    ? [
        chosenMinor.name,
        chosenGroup?.name ?? (chosenMinor.groups.length ? "Group pending" : ""),
      ]
        .filter(Boolean)
        .join(" · ")
    : "";
  const eligible =
    directory?.students.filter(
      (student) =>
        student.year !== null &&
        student.year >= 2 &&
        (!cohort || student.cohort === cohort) &&
        (filter === "all" ||
          (pendingOnly
            ? student.minor_group_pending && student.minor_id === minorId
            : student.minor_id === null && !student.minor_planned)),
    ) ?? [];
  const chosenStudents = eligible.filter((student) =>
    selected.includes(student.id),
  );
  const changes = chosenStudents.filter(
    (student) =>
      student.minor_id !== null &&
      (student.minor_id !== minorId ||
        (student.minor_group_id !== null &&
          student.minor_group_id !== groupId)),
  );
  const nodes =
    directory?.minors.flatMap((minor): PickerNode[] => {
      const value = String(minor.id);
      if (!minor.groups.length)
        return pendingOnly ? [] : [{ label: minor.name, value }];
      return [
        {
          label: minor.name,
          children: [
            ...(pendingOnly
              ? []
              : [
                  {
                    label: "Assign minor only",
                    value,
                    summary: `${minor.name} · Group pending`,
                  },
                ]),
            ...minor.groups.map((group) => ({
              label: group.name,
              value: `${value}:${group.id}`,
              summary: `${minor.name} · ${group.name}`,
            })),
          ],
        },
      ];
    }) ?? [];

  async function submit(action: () => Promise<void>) {
    setBusy(true);
    setFailure("");
    setMessage("");
    try {
      await action();
      await reread(refresh);
    } catch (err) {
      setFailure(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }
  if (!directory)
    return error ? (
      <p role="alert">{error}</p>
    ) : (
      <p role="status">Loading minor allocations…</p>
    );
  return (
    <section>
      <div className="section-heading">
        <div>
          <h2>Minor allocations</h2>
          <p className="muted small">
            Assign minors to students with an active Year 2 or later placement.
          </p>
        </div>
        {directory.can_setup && (
          <button
            type="button"
            className="button"
            onClick={() => setEditing("new")}
          >
            <Plus size={16} aria-hidden="true" /> Add minor
          </button>
        )}
      </div>
      {directory.minors.length ? (
        <ul className="minor-list">
          {directory.minors.map((minor) => {
            const taking = directory.students.filter(
              (student) => student.minor_id === minor.id,
            );
            const pending = taking.filter(
              (student) => student.minor_group_pending,
            ).length;
            return (
              <li key={minor.id}>
                <div>
                  <strong>{minor.name}</strong>
                  <span>
                    {taking.length}{" "}
                    {taking.length === 1 ? "student" : "students"}
                    {pending > 0 && ` · ${pending} without a group`}
                  </span>
                  <span>
                    {minor.groups.length
                      ? minor.groups
                          .map(
                            (group) =>
                              `${group.name} (${taking.filter((student) => student.minor_group_id === group.id).length})`,
                          )
                          .join(" · ")
                      : "No groups"}
                  </span>
                </div>
                {directory.can_setup && (
                  <button
                    type="button"
                    className="button"
                    aria-label={`Add groups to ${minor.name}`}
                    onClick={() => setEditing(minor.id)}
                  >
                    Add groups
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="empty">No minors yet.</p>
      )}
      {editing !== null && (
        <MinorDialog
          minor={directory.minors.find((minor) => minor.id === editing)}
          onClose={() => setEditing(null)}
          saved={async (id, text) => {
            await reread(refresh);
            if (editing === "new") {
              setFilter("minor");
              setSelected([]);
              setDestination(String(id));
            }
            setEditing(null);
            setFailure("");
            setMessage(text);
          }}
        />
      )}
      <form
        className="editor section-spaced"
        aria-labelledby="assign-minor-heading"
        onSubmit={(event) => {
          event.preventDefault();
          if (!chosenStudents.length || !chosenMinor) return;
          void submit(async () => {
            const result = await api(
              "student-groups/assign-minor",
              appliedSchema,
              {
                students: chosenStudents.map((student) => student.id),
                minor: minorId,
                group: groupId || null,
                complete_groups: pendingOnly,
                reason,
              },
            );
            setSelected([]);
            setReason("");
            setMessage(
              `Allocation saved for ${result.count} ${result.count === 1 ? "student" : "students"}.`,
            );
          });
        }}
      >
        <h3 id="assign-minor-heading">Assign students</h3>
        <div className="two-columns">
          <label className="field">
            Admission year
            <select
              value={cohort}
              onChange={(event) => {
                setCohort(Number(event.target.value));
                setSelected([]);
              }}
            >
              <option value={0}>All admission years</option>
              {directory.cohorts.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Allocation status
            <select
              value={filter}
              onChange={(event) => {
                setFilter(allocationFilters.parse(event.target.value));
                setDestination("");
                setSelected([]);
              }}
            >
              <option value="minor">Awaiting a minor</option>
              <option value="group">Awaiting a minor group</option>
              <option value="all">All eligible students</option>
            </select>
          </label>
        </div>
        <Picker
          label="Minor and group"
          nodes={nodes}
          selected={destination ? [destination] : []}
          onChange={([value]) => {
            if (pendingOnly && Number(value.split(":")[0]) !== minorId)
              setSelected([]);
            setDestination(value);
          }}
        />
        {pendingOnly && !chosenGroup ? (
          <p className="muted small">
            Choose a minor group to find students awaiting a group in that
            minor.
          </p>
        ) : (
          <StudentPicker
            students={eligible}
            selected={selected}
            onChange={setSelected}
          />
        )}
        <label className="field">
          Reason for allocation
          <input
            required
            maxLength={500}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </label>
        {chosenStudents.length > 0 && destinationName && (
          <div className="notice" aria-live="polite">
            <strong>
              {chosenStudents.length}{" "}
              {chosenStudents.length === 1 ? "student" : "students"} →{" "}
              {destinationName}
            </strong>
            {changes.length > 0 && (
              <p>
                {changes.length}{" "}
                {changes.length === 1
                  ? "student has an existing allocation"
                  : "students have existing allocations"}{" "}
                that will change.
              </p>
            )}
          </div>
        )}
        <button
          className="button primary"
          disabled={
            busy ||
            !chosenStudents.length ||
            !chosenMinor ||
            (pendingOnly && !chosenGroup)
          }
        >
          Save allocation
        </button>
      </form>
      {(failure || error) && (
        <p role="alert" className="error">
          {failure || error}
        </p>
      )}
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
    </section>
  );
}
