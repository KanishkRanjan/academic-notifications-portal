"use client";
import { useEffect, useState } from "react";
import { z } from "zod";
import {
  AlignLeft,
  ArrowLeft,
  CalendarDays,
  ChevronDown,
  ChevronUp,
  CircleDot,
  Eye,
  FileUp,
  Hash,
  ListChecks,
  Plus,
  Save,
  SquareCheck,
  Trash2,
  Type,
} from "lucide-react";
import {
  insertNode,
  moveNode,
  removeNode,
  type TreeState,
  type Node,
} from "@buildnbuzz/form-builder-core";
import {
  api,
  workspaceSchema,
  type Field,
  type PortalForm,
  type PostIconName,
  type Session,
} from "../lib/api";
import { dateTimeInput, typedMoment } from "../lib/documents";
import { useUnsaved } from "../lib/unsaved";
import { AudiencePicker } from "./audience-picker";
import { FormFields } from "./forms";
import { PageHeading, RestoredNote } from "./interaction";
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

/** The form studio, with the version in the address. */
export function FormStudio({
  session,
  version,
  back,
  saved,
}: {
  session: Session;
  version: number | null;
  back: () => void;
  saved: (version: number) => void;
}) {
  const [form, setForm] = useState<PortalForm>();
  const [message, setMessage] = useState("");
  const canManage = session.areas.some((area) =>
    area.permissions.includes("form.manage"),
  );

  useEffect(() => {
    if (!version || !canManage) return;
    let active = true;
    void api("workspace", workspaceSchema).then(
      ({ forms }) => {
        if (!active) return;
        const selected = forms.find((item) => item.version_id === version);
        if (selected) setForm(selected);
        else setMessage("This form version is unavailable.");
      },
      () => {
        if (active) setMessage("Could not load this form version.");
      },
    );
    return () => {
      active = false;
    };
  }, [version, canManage]);

  return (
    <>
      <button className="text-button back" onClick={back}>
        <ArrowLeft size={16} aria-hidden="true" /> Back to workspace
      </button>
      {!canManage || message ? (
        <p className="notice" role="status">
          {message || "You need permission to manage forms."}
        </p>
      ) : version && !form ? (
        <p role="status">Loading form version…</p>
      ) : (
        <FormBuilder initial={form} session={session} saved={saved} />
      )}
    </>
  );
}

function FormBuilder({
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
