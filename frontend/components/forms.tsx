"use client";
import { useId, useState } from "react";
import { z } from "zod";
import {
  Plus,
  Trash2,
  ChevronUp,
  ChevronDown,
  Eye,
  Save,
  Type,
  ListChecks,
  Check,
} from "lucide-react";
import {
  insertNode,
  moveNode,
  removeNode,
  type TreeState,
  type Node,
} from "@buildnbuzz/form-builder-core";
import {
  type Field,
  type PortalForm,
  type Session,
  api,
  dateLabel,
} from "../lib/api";

import { areaOptions, Picker, singleValue } from "./picker";
import { ResponseUpload } from "./uploads";

const fieldLabels: Record<Field["type"], string> = {
  text: "Short answer",
  textarea: "Long answer",
  number: "Number",
  date: "Date",
  select: "Dropdown",
  radio: "Single choice",
  multi: "Multiple choice",
  checkbox: "Confirmation",
  upload: "File upload",
};
export function FormFields({
  fields,
  values,
  onChange,
  versionId,
  disabled = false,
  onUploadBusy,
}: {
  fields: Field[];
  values: Record<string, unknown>;
  onChange: (key: string, value: unknown) => void;
  versionId?: number;
  disabled?: boolean;
  onUploadBusy?: (key: string, busy: boolean) => void;
}) {
  const instance = useId();
  return (
    <div className="fields">
      {fields.map((field) => (
        <div className="field" key={field.id}>
          <span id={`${instance}-${field.id}-label`}>
            {field.label} {field.required && <b className="required">*</b>}
          </span>
          {field.type === "textarea" ? (
            <textarea
              aria-labelledby={`${instance}-${field.id}-label`}
              disabled={disabled}
              value={String(values[field.id] ?? "")}
              onChange={(e) => onChange(field.id, e.target.value)}
            />
          ) : field.type === "select" ? (
            <select
              aria-labelledby={`${instance}-${field.id}-label`}
              disabled={disabled}
              value={String(values[field.id] ?? "")}
              onChange={(e) => onChange(field.id, e.target.value)}
            >
              <option value="">Choose an option</option>
              {field.options?.map((o) => (
                <option key={o}>{o}</option>
              ))}
            </select>
          ) : field.type === "radio" || field.type === "multi" ? (
            <div className="choices">
              {field.options?.map((o) => (
                <label className="choice" key={o}>
                  <input
                    disabled={disabled}
                    type={field.type === "radio" ? "radio" : "checkbox"}
                    name={field.id}
                    checked={
                      field.type === "radio"
                        ? values[field.id] === o
                        : z
                            .array(z.string())
                            .catch([])
                            .parse(values[field.id])
                            .includes(o)
                    }
                    onChange={(e) => {
                      const previous = z
                        .array(z.string())
                        .catch([])
                        .parse(values[field.id]);
                      onChange(
                        field.id,
                        field.type === "radio"
                          ? o
                          : e.target.checked
                            ? [...previous, o]
                            : previous.filter((x) => x !== o),
                      );
                    }}
                  />
                  {o}
                </label>
              ))}
            </div>
          ) : field.type === "checkbox" ? (
            <label className="choice">
              <input
                aria-labelledby={`${instance}-${field.id}-label`}
                disabled={disabled}
                type="checkbox"
                checked={values[field.id] === true}
                onChange={(e) => onChange(field.id, e.target.checked)}
              />
              I confirm
            </label>
          ) : field.type === "upload" ? (
            <ResponseUpload
              labelId={`${instance}-${field.id}-label`}
              versionId={versionId}
              value={values[field.id]}
              disabled={disabled}
              onChange={(value) => onChange(field.id, value)}
              onBusyChange={(busy) => onUploadBusy?.(field.id, busy)}
            />
          ) : (
            <input
              aria-labelledby={`${instance}-${field.id}-label`}
              disabled={disabled}
              type={
                field.type === "number"
                  ? "number"
                  : field.type === "date"
                    ? "date"
                    : "text"
              }
              value={String(values[field.id] ?? "")}
              onChange={(e) =>
                onChange(
                  field.id,
                  field.type === "number" && e.target.value !== ""
                    ? Number(e.target.value)
                    : e.target.value,
                )
              }
            />
          )}
        </div>
      ))}
    </div>
  );
}
function momentLabel(value: string) {
  return new Date(value).toLocaleString("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
  });
}
export function ResponseForm({
  form,
  done,
}: {
  form: PortalForm;
  done: () => void;
}) {
  const [values, setValues] = useState<Record<string, unknown>>(
    form.answers ?? {},
  );
  const [receipt, setReceipt] = useState(form.receipt);
  const [updated, setUpdated] = useState(form.updated_at);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState<Record<string, boolean>>({});
  const uploadingAny = Object.values(uploading).some(Boolean);
  const closed = new Date(form.deadline) < new Date();
  return (
    <section className="form-response">
      <div className="eyebrow">FORM · VERSION {form.number}</div>
      <h2>{form.title}</h2>
      <p className="muted">
        {form.audience} · Closes {dateLabel(form.deadline)}
      </p>
      {receipt ? (
        <div className="success">
          <Check size={22} />
          <div>
            <strong>
              {saved ? "Your changes are saved." : "Your response is recorded."}
            </strong>
            <p>Receipt: {receipt}</p>
            {updated && (
              <p>
                {form.submitted_at && form.submitted_at !== updated
                  ? "Last changed"
                  : "Recorded"}{" "}
                {momentLabel(updated)}
              </p>
            )}
          </div>
        </div>
      ) : null}
      {receipt && form.editable && !closed && (
        <p className="muted">
          You can change your answers until {momentLabel(form.deadline)}. Staff
          see only your latest answers.
        </p>
      )}
      {!receipt || form.editable ? (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setError("");
            setSaved(false);
            try {
              const result = await api(
                `forms/${form.version_id}/submit`,
                z.object({ receipt: z.string(), updated_at: z.string() }),
                { answers: values },
              );
              setSaved(Boolean(receipt));
              setReceipt(result.receipt);
              setUpdated(result.updated_at);
              done();
            } catch (err) {
              setError(
                err instanceof Error ? err.message : "Submission failed.",
              );
            } finally {
              setBusy(false);
            }
          }}
        >
          <FormFields
            fields={form.schema.fields}
            values={values}
            versionId={form.version_id}
            disabled={closed || busy}
            onUploadBusy={(key, pending) =>
              setUploading((current) => ({ ...current, [key]: pending }))
            }
            onChange={(key, value) =>
              setValues((v) => ({ ...v, [key]: value }))
            }
          />
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <button
            disabled={busy || closed || uploadingAny}
            className="button primary"
          >
            {closed
              ? "Form closed"
              : busy
                ? "Submitting…"
                : receipt
                  ? "Update response"
                  : "Submit response"}
          </button>
          <p className="fine-print">
            Your response is linked to your college account and visible to
            authorized staff.
          </p>
        </form>
      ) : null}
    </section>
  );
}
export function FormBuilder({
  session,
  initial,
  saved,
}: {
  session: Session;
  initial?: PortalForm;
  saved: (version: number) => void;
}) {
  const areas = session.areas.filter((a) =>
    a.permissions.includes("form.manage"),
  );
  const [title, setTitle] = useState(initial?.title ?? "Untitled form");
  const [areaId, setAreaId] = useState(initial?.area_id ?? areas[0]?.id ?? 0);
  const [deadline, setDeadline] = useState(
    initial ? initial.deadline.slice(0, 16) : "",
  );
  const [editable, setEditable] = useState(initial?.editable ?? false);
  const [fields, setFields] = useState<Field[]>(initial?.schema.fields ?? []);
  const [selected, setSelected] = useState("");
  const [preview, setPreview] = useState(false);
  const [values, setValues] = useState<Record<string, unknown>>({});
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const field = fields.find((f) => f.id === selected);
  function orderedTree(): TreeState {
    const nodes: Record<string, Node> = {};
    for (const f of fields)
      nodes[f.id] = {
        id: f.id,
        field: { type: "text", name: f.id, label: f.label },
        parentId: null,
        parentSlot: null,
        children: {},
      };
    return { nodes, rootIds: fields.map((f) => f.id) };
  }
  function add(type: Field["type"]) {
    const id = "f_" + crypto.randomUUID().replaceAll("-", "");
    const f: Field = {
      id,
      type,
      label: fieldLabels[type],
      required: false,
      ...(["select", "radio", "multi"].includes(type)
        ? { options: ["Option 1", "Option 2"] }
        : {}),
    };
    const node: Node = {
      id,
      field: { type: "text", name: id, label: f.label },
      parentId: null,
      parentSlot: null,
      children: {},
    };
    const tree = insertNode(orderedTree(), node, fields.length);
    const all = [...fields, f];
    setFields(tree.rootIds.flatMap((key) => all.filter((x) => x.id === key)));
    setSelected(id);
  }
  function patch(update: Partial<Field>) {
    setFields((current) =>
      current.map((f) => (f.id === selected ? { ...f, ...update } : f)),
    );
  }
  function move(id: string, index: number) {
    const tree = moveNode(orderedTree(), id, null, index);
    setFields(
      tree.rootIds.flatMap((key) => fields.filter((f) => f.id === key)),
    );
  }
  return (
    <section>
      <div className="section-heading">
        <div>
          <div className="eyebrow">FORM STUDIO</div>
          <h2>
            {initial ? "Create the next version" : "Build a better way to ask."}
          </h2>
          <p className="muted">
            Add fields, adjust the details, then publish to your audience.
          </p>
        </div>
        <button className="button" onClick={() => setPreview((v) => !v)}>
          <Eye size={16} />
          {preview ? "Edit fields" : "Live preview"}
        </button>
      </div>
      <div className="form-meta">
        <label className="field">
          Form title
          <input value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <Picker
          label="Audience"
          nodes={areaOptions(areas)}
          selected={singleValue(areaId)}
          onChange={([id]) => setAreaId(Number(id))}
        />
        <label className="field">
          Deadline
          <input
            type="datetime-local"
            value={deadline}
            onChange={(e) => setDeadline(e.target.value)}
            onInput={(e) => setDeadline(e.currentTarget.value)}
          />
        </label>
        <label className="choice">
          <input
            type="checkbox"
            checked={editable}
            onChange={(e) => setEditable(e.target.checked)}
          />
          Allow edits until the deadline
        </label>
      </div>
      {preview ? (
        <div className="form-response">
          <h2>{title}</h2>
          <FormFields
            fields={fields}
            values={values}
            onChange={(key, value) =>
              setValues((v) => ({ ...v, [key]: value }))
            }
          />
        </div>
      ) : (
        <div className="builder-grid">
          <aside className="panel toolbox">
            <h3>Add a field</h3>
            <p className="muted small">Choose a field to add to your form.</p>
            {Object.entries(fieldLabels).map(([key, label]) => (
              <button
                className="tool"
                key={key}
                onClick={() => {
                  const type = fieldType(key);
                  add(type);
                }}
              >
                <Type size={16} />
                {label}
                <Plus size={14} />
              </button>
            ))}
          </aside>
          <div className="builder-canvas">
            {fields.length === 0 ? (
              <div className="empty">
                <ListChecks size={34} />
                <h3>Your form starts here</h3>
                <p>Add a field from the panel to get started.</p>
              </div>
            ) : (
              fields.map((f, index) => (
                <div
                  className={`builder-field ${selected === f.id ? "selected" : ""}`}
                  key={f.id}
                >
                  <button
                    className="field-select"
                    onClick={() => setSelected(f.id)}
                  >
                    <span className="eyebrow">{fieldLabels[f.type]}</span>
                    <strong>
                      {f.label}
                      {f.required ? " *" : ""}
                    </strong>
                    <div className="preview-line" />
                  </button>
                  <div className="field-actions">
                    <button
                      aria-label={`Move ${f.label} up`}
                      disabled={index === 0}
                      onClick={() => move(f.id, index - 1)}
                    >
                      <ChevronUp size={16} />
                    </button>
                    <button
                      aria-label={`Move ${f.label} down`}
                      disabled={index === fields.length - 1}
                      onClick={() => move(f.id, index + 1)}
                    >
                      <ChevronDown size={16} />
                    </button>
                    <button
                      aria-label={`Delete ${f.label}`}
                      onClick={() => {
                        const tree = removeNode(orderedTree(), f.id);
                        setFields((current) =>
                          current.filter((x) => tree.rootIds.includes(x.id)),
                        );
                      }}
                    >
                      <Trash2 size={16} />
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
          <aside className="panel properties">
            <h3>Field properties</h3>
            {field ? (
              <>
                <label className="field">
                  Label
                  <input
                    value={field.label}
                    onChange={(e) => patch({ label: e.target.value })}
                  />
                </label>
                <label className="choice">
                  <input
                    type="checkbox"
                    checked={field.required ?? false}
                    onChange={(e) => patch({ required: e.target.checked })}
                  />
                  Required
                </label>
                {field.options && (
                  <label className="field">
                    Options, one per line
                    <textarea
                      value={field.options.join("\n")}
                      onChange={(e) =>
                        patch({ options: e.target.value.split("\n") })
                      }
                    />
                  </label>
                )}
                <p className="muted small">Field ID: {field.id}</p>
              </>
            ) : (
              <p className="muted">Select a field to edit it.</p>
            )}
          </aside>
        </div>
      )}
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      <div className="builder-footer">
        <p className="muted">
          Versions are preserved. Publishing snapshots the audience.
        </p>
        <button
          disabled={busy}
          className="button primary"
          onClick={async () => {
            setBusy(true);
            try {
              if (!deadline) throw new Error("Choose a deadline.");
              const result = await api(
                "forms",
                z.object({ id: z.number(), version_id: z.number() }),
                {
                  title,
                  area_id: areaId,
                  schema: { fields },
                  deadline: new Date(deadline).toISOString(),
                  editable,
                  ...(initial ? { form_id: initial.id } : {}),
                },
              );
              saved(result.version_id);
            } catch (e) {
              setMessage(e instanceof Error ? e.message : "Save failed.");
            } finally {
              setBusy(false);
            }
          }}
        >
          <Save size={16} />
          {busy ? "Saving…" : "Save draft"}
        </button>
      </div>
    </section>
  );
}
function fieldType(value: string): Field["type"] {
  return z
    .enum([
      "text",
      "textarea",
      "number",
      "date",
      "select",
      "radio",
      "checkbox",
      "multi",
      "upload",
    ])
    .parse(value);
}
