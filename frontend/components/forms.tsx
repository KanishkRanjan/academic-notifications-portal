"use client";
import {
  useId,
  useState,
  type ComponentProps,
  type CSSProperties,
} from "react";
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
  AlignLeft,
  CalendarDays,
  CircleDot,
  FileUp,
  Hash,
  SquareCheck,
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
  type PostIconName,
  type Session,
  api,
} from "../lib/api";
import { dateTimeInput, typedMoment } from "../lib/documents";

import { AudiencePicker } from "./audience-picker";
import { useUnsaved } from "../lib/unsaved";
import { PageHeading, RestoredNote } from "./interaction";
import { ResponseUpload } from "./uploads";
import { IconField, suggestIcon } from "./post-icon";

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
const fieldIcons = {
  text: Type,
  textarea: AlignLeft,
  number: Hash,
  date: CalendarDays,
  select: ChevronDown,
  radio: CircleDot,
  multi: ListChecks,
  checkbox: SquareCheck,
  upload: FileUp,
} satisfies Record<Field["type"], typeof Type>;
/** The most choices of a dropdown that are shown as buttons instead. */
const FEW = 6;
const chosenOf = (value: unknown) => z.array(z.string()).catch([]).parse(value);
/** A whole number of columns that fits these words, so that the choices have the same width. */
const columns = (options: string[]) =>
  options.some((option) => option.length > 20)
    ? 1
    : options.length % 3 === 1 || options.length === 2
      ? 2
      : 3;

/** Whether a question has an answer, the way Django sees it. */
export const answered = (value: unknown) =>
  !(
    value === undefined ||
    value === null ||
    (typeof value === "string" && !value.trim()) ||
    value === false ||
    (Array.isArray(value) && !value.length)
  );

/**
 * One line that is typed. What stands in it stays as it was typed: a number that is written back
 * while somebody types turns "9.0" into "9", and 9.05 into 95.
 */
function TypedAnswer({
  value,
  onChange,
  ...input
}: Omit<ComponentProps<"input">, "value" | "onChange"> & {
  value: unknown;
  onChange: (value: string | number) => void;
}) {
  // The text and the answer it stands for. Another answer from outside takes its place.
  const [typed, setTyped] = useState({ text: String(value ?? ""), value });
  return (
    <input
      {...input}
      value={typed.value === value ? typed.text : String(value ?? "")}
      onChange={(e) => {
        const text = e.target.value;
        const next = input.type === "number" && text ? Number(text) : text;
        setTyped({ text, value: next });
        onChange(next);
      }}
    />
  );
}

/** The questions whose number or date the browser cannot read. It gives those as empty. */
export const unreadable = (fields: Field[]) =>
  fields
    .filter(
      ({ id }) =>
        document.getElementById(`question-${id}`)?.querySelector("input")
          ?.validity.badInput,
    )
    .map(({ id }) => id);

export function FormFields({
  fields,
  values,
  onChange,
  versionId,
  disabled = false,
  onUploadBusy,
  missing = [],
  unclear = [],
}: {
  fields: Field[];
  values: Record<string, unknown>;
  onChange: (key: string, value: unknown) => void;
  versionId?: number;
  disabled?: boolean;
  onUploadBusy?: (key: string, busy: boolean) => void;
  /** Required questions that were still empty when the form was sent. */
  missing?: string[];
  /** Questions whose answer could not be read when the form was sent. */
  unclear?: string[];
}) {
  const instance = useId();
  return (
    <div className="questions">
      {fields.map((field) => {
        const label = `${instance}-${field.id}`;
        const problem = unclear.includes(field.id)
          ? field.type === "date"
            ? "Enter the whole date."
            : "Enter one number, such as 12 or 7.5."
          : missing.includes(field.id)
            ? "Answer this question to send the form."
            : "";
        const about = {
          "aria-labelledby": label,
          "aria-required": field.required || undefined,
          "aria-invalid": !!problem || undefined,
          "aria-describedby": problem ? `${label}-missing` : undefined,
        };
        const options = field.options ?? [];
        const one =
          field.type === "radio" ||
          (field.type === "select" && options.length <= FEW);
        return (
          <div className="question" key={field.id} id={`question-${field.id}`}>
            <p id={label} className="question-label">
              {field.label}
              {!field.required && <span> Optional</span>}
            </p>
            {one || field.type === "multi" ? (
              <div
                className="question-choices"
                role={one ? "radiogroup" : "group"}
                style={{ "--columns": columns(options) } as CSSProperties}
                {...about}
              >
                {options.map((option) => (
                  <label key={option}>
                    <input
                      disabled={disabled}
                      type={one ? "radio" : "checkbox"}
                      name={label}
                      checked={
                        one
                          ? values[field.id] === option
                          : chosenOf(values[field.id]).includes(option)
                      }
                      onChange={(e) => {
                        const before = chosenOf(values[field.id]);
                        onChange(
                          field.id,
                          one
                            ? option
                            : e.target.checked
                              ? [...before, option]
                              : before.filter((x) => x !== option),
                        );
                      }}
                    />
                    <span>{option}</span>
                  </label>
                ))}
              </div>
            ) : field.type === "select" ? (
              <select
                {...about}
                disabled={disabled}
                value={String(values[field.id] ?? "")}
                onChange={(e) => onChange(field.id, e.target.value)}
              >
                <option value="">Choose an option</option>
                {options.map((option) => (
                  <option key={option} value={option}>
                    {option}
                  </option>
                ))}
              </select>
            ) : field.type === "textarea" ? (
              <textarea
                {...about}
                disabled={disabled}
                value={String(values[field.id] ?? "")}
                onChange={(e) => onChange(field.id, e.target.value)}
              />
            ) : field.type === "checkbox" ? (
              <div className="question-choices">
                <label>
                  <input
                    {...about}
                    disabled={disabled}
                    type="checkbox"
                    checked={values[field.id] === true}
                    onChange={(e) => onChange(field.id, e.target.checked)}
                  />
                  <span>I confirm</span>
                </label>
              </div>
            ) : field.type === "upload" ? (
              <ResponseUpload
                labelId={label}
                versionId={versionId}
                value={values[field.id]}
                disabled={disabled}
                optional={!field.required}
                onChange={(value) => onChange(field.id, value)}
                onBusyChange={(busy) => onUploadBusy?.(field.id, busy)}
              />
            ) : (
              <TypedAnswer
                {...about}
                disabled={disabled}
                type={field.type}
                step={field.type === "number" ? "any" : undefined}
                value={values[field.id]}
                onChange={(value) => onChange(field.id, value)}
              />
            )}
            {one && !field.required && !disabled && !!values[field.id] && (
              <button
                type="button"
                className="text-button question-clear"
                aria-label={`Clear answer to ${field.label}`}
                onClick={(e) => {
                  // The button goes away, so the keyboard stays with the question.
                  e.currentTarget.parentElement
                    ?.querySelector("input")
                    ?.focus();
                  onChange(field.id, "");
                }}
              >
                Clear answer
              </button>
            )}
            {problem && (
              <p id={`${label}-missing`} className="question-missing">
                {problem}
              </p>
            )}
          </div>
        );
      })}
    </div>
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
  const [title, setTitle] = useState(initial?.title ?? "Untitled form");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [icon, setIcon] = useState<PostIconName | "">(initial?.icon ?? "");
  const [audience, setAudience] = useState<string[]>([]);
  const [deadline, setDeadline] = useState(dateTimeInput(initial?.deadline));
  const [editable, setEditable] = useState(initial?.editable ?? false);
  const [fields, setFields] = useState<Field[]>(initial?.schema.fields ?? []);
  const [selected, setSelected] = useState("");
  const [preview, setPreview] = useState(false);
  const [values, setValues] = useState<Record<string, unknown>>({});
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const work = useUnsaved(
    `form:${initial?.version_id ?? "new"}`,
    { title, description, icon, audience, deadline, editable, fields },
    (kept) => {
      setTitle(kept.title);
      setDescription(kept.description);
      setIcon(kept.icon);
      setAudience(kept.audience);
      setDeadline(kept.deadline);
      setEditable(kept.editable);
      setFields(kept.fields);
    },
  );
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
      <PageHeading
        title={initial ? "New version" : "New form"}
        help="Add fields, adjust the details, then publish to your audience."
        actions={
          <button className="button" onClick={() => setPreview((v) => !v)}>
            <Eye size={16} />
            {preview ? "Edit fields" : "Live preview"}
          </button>
        }
      />
      {work.restored && <RestoredNote startAgain={work.startAgain} />}
      <div className="form-meta">
        <label className="field">
          Form title
          <input
            value={title}
            maxLength={200}
            onChange={(e) => setTitle(e.target.value)}
          />
        </label>
        <AudiencePicker
          kind="form"
          value={audience}
          onChange={setAudience}
          fixed={initial?.audience}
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
      <div className="form-meta form-about">
        <label className="field">
          What this form is for (optional)
          <textarea
            value={description}
            maxLength={500}
            placeholder="One or two sentences. Students read them in the list and above the questions."
            onChange={(e) => setDescription(e.target.value)}
          />
        </label>
        <IconField
          title={title}
          value={icon}
          fallback="form"
          onChange={setIcon}
        />
      </div>
      {preview ? (
        <div className="form-preview">
          <h2>{title}</h2>
          {description && <p>{description}</p>}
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
            <h2>Add a field</h2>
            <p className="muted small">Choose a field to add to your form.</p>
            {Object.entries(fieldLabels).map(([key, label]) => {
              const Icon = fieldIcons[fieldType(key)];
              return (
                <button
                  className="tool"
                  key={key}
                  onClick={() => {
                    const type = fieldType(key);
                    add(type);
                  }}
                >
                  <Icon size={16} aria-hidden="true" />
                  {label}
                  <Plus size={14} />
                </button>
              );
            })}
          </aside>
          <div className="builder-canvas">
            {fields.length === 0 ? (
              <div className="empty">
                <ListChecks size={34} />
                <h2>Your form starts here</h2>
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
                    <span className="muted">{fieldLabels[f.type]}</span>
                    <strong>
                      {f.label}
                      {f.required ? " *" : ""}
                    </strong>
                    <div className="preview-line" />
                  </button>
                  <div className="field-actions">
                    <button
                      className="icon-button"
                      aria-label={`Move ${f.label} up`}
                      disabled={index === 0}
                      onClick={() => move(f.id, index - 1)}
                    >
                      <ChevronUp size={16} />
                    </button>
                    <button
                      className="icon-button"
                      aria-label={`Move ${f.label} down`}
                      disabled={index === fields.length - 1}
                      onClick={() => move(f.id, index + 1)}
                    >
                      <ChevronDown size={16} />
                    </button>
                    <button
                      className="icon-button"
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
            <h2>Field properties</h2>
            {field ? (
              <>
                <label className="field">
                  Label
                  <input
                    value={field.label}
                    maxLength={200}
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
          Every version is kept. Publishing fixes who receives the form.
        </p>
        <button
          disabled={busy}
          className="button primary"
          onClick={async () => {
            setBusy(true);
            try {
              if (!deadline) throw new Error("Choose a deadline.");
              if (!initial && !audience.length)
                throw new Error("Choose who receives this form.");
              const result = await api(
                "forms",
                z.object({ id: z.number(), version_id: z.number() }),
                {
                  title,
                  description,
                  icon: icon || suggestIcon(title, "form"),
                  schema: { fields },
                  deadline: typedMoment(deadline, initial?.deadline),
                  editable,
                  ...(initial ? { form_id: initial.id } : { audience }),
                },
              );
              work.saved();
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
