import {
  useEffect,
  useId,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
  type ReactNode,
} from "react";
import { ArrowLeft, Check } from "lucide-react";
import { z } from "zod";
import { api, dateLabel, type Field, type PortalForm } from "../lib/api";
import { portalPaths } from "../lib/content-navigation";
import { dateLabel as dayLabel } from "../lib/documents";
import { returnToPortalList } from "../lib/portal-location";
import { moment, plural } from "../lib/reports";
import { draftOf, keepDraft, useConnection } from "../lib/saved";
import { reread } from "../lib/reread";
import { Due } from "./announcements";
import { isClosed, openForm } from "./form-list";
import { answered, FormFields, unreadable } from "./forms";
import { PostArt, postTile } from "./post-art";

const sentSchema = z.object({ receipt: z.string(), updated_at: z.string() });

/** One answer in words, for reading what was sent. */
function inWords(field: Field, value: unknown): ReactNode {
  if (!answered(value)) return <span className="muted">No answer</span>;
  if (field.type === "checkbox") return "Confirmed";
  if (field.type === "date")
    return dayLabel(String(value), {
      day: "numeric",
      month: "short",
      year: "numeric",
    });
  if (field.type === "upload")
    return (
      <a href={`/api/files/${String(value)}`} target="_blank" rel="noreferrer">
        Open your file
      </a>
    );
  return Array.isArray(value) ? value.join(", ") : String(value);
}

/**
 * One form. Like a post, a wide screen has the state, the button and the details beside the
 * questions, and a phone starts with a coloured band and keeps the button at the bottom.
 */
export function FormPage({
  form: given,
  person,
  next,
  changed,
}: {
  form: PortalForm;
  /** Whose answers are kept on this device until they are sent. */
  person: number;
  /** The other forms that wait for this person, soonest first. */
  next: PortalForm[];
  changed: () => Promise<void>;
}) {
  // What was sent from this page counts at once, also when the portal cannot be read again after it.
  const [mine, setMine] = useState<Partial<PortalForm>>({});
  const form =
    (mine.updated_at ?? "") > (given.updated_at ?? "")
      ? { ...given, ...mine }
      : given;
  const id = useId();
  const heading = useId();
  const { offline } = useConnection();
  const fields = form.schema.fields;
  const sent = form.updated_at ?? "";
  // When the answers that the draft started from were sent. Django compares it before it saves.
  const [seen, setSeen] = useState(sent);
  const [draft, setDraft] = useState(() =>
    form.eligible && !isClosed(form) && (!form.submitted || form.editable)
      ? draftOf(form.version_id, person, sent)
      : null,
  );
  const [changing, setChanging] = useState(form.submitted && !!draft);
  const [kept, setKept] = useState(true);
  const [missing, setMissing] = useState<string[]>([]);
  const [unclear, setUnclear] = useState<string[]>([]);
  const [uploading, setUploading] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  // The button that was pressed is gone after sending, so focus moves to the result.
  useEffect(() => {
    if (saved) title.current?.focus();
  }, [saved]);

  const closed = isClosed(form);
  // A copy on this device says that the form was sent, never what was answered.
  const unread = form.submitted && !form.answers;
  const open =
    form.eligible && !closed && (!form.submitted || (changing && !unread));
  const values = draft ?? form.answers ?? {};
  const count = fields.filter((field) => answered(values[field.id])).length;
  const left = missing.filter((key) => !answered(values[key]));
  const waitsForFile = Object.values(uploading).some(Boolean);

  function answer(key: string, value: unknown) {
    setSaved(false);
    if (!draft) setSeen(sent);
    setDraft((current) => ({
      ...(current ?? form.answers ?? {}),
      [key]: value,
    }));
  }
  useEffect(() => {
    if (open && draft) setKept(keepDraft(form.version_id, person, draft, seen));
  }, [open, draft, seen, form.version_id, person]);
  function stop() {
    keepDraft(form.version_id, person, null);
    setDraft(null);
    setChanging(false);
    setMissing([]);
    setUnclear([]);
    setError("");
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    if (busy || offline || waitsForFile) return;
    const bad = unreadable(fields);
    const empty = fields.filter(
      ({ id, required }) =>
        required && !answered(values[id]) && !bad.includes(id),
    );
    setUnclear(bad);
    setMissing(empty.map((field) => field.id));
    setError("");
    const first = fields.find(
      (field) => empty.includes(field) || bad.includes(field.id),
    );
    if (first) {
      const question = document.getElementById(`question-${first.id}`);
      question?.scrollIntoView({ block: "center" });
      question
        ?.querySelector<HTMLElement>("input, select, textarea")
        ?.focus({ preventScroll: true });
      return;
    }
    setBusy(true);
    try {
      const { receipt, updated_at } = await api(
        `forms/${form.version_id}/submit`,
        sentSchema,
        { answers: values, seen: draft ? seen : sent },
      );
      keepDraft(form.version_id, person, null);
      setMine({
        submitted: true,
        answers: values,
        receipt,
        submitted_at: form.submitted_at ?? updated_at,
        updated_at,
      });
      setDraft(null);
      setChanging(false);
      setSaved(true);
      window.scrollTo(0, 0);
      void reread(changed);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The form was not sent.");
    } finally {
      setBusy(false);
    }
  }

  const privacy = "Staff can see your name and your answers.";
  const facts: [string, ReactNode][] = [
    ["From", form.author],
    ...(form.published_at
      ? [["Posted", dateLabel(form.published_at)] as [string, ReactNode]]
      : []),
    ["For", form.audience],
    ...(closed
      ? [["Closed", dateLabel(form.deadline)] as [string, ReactNode]]
      : []),
    ...(form.receipt
      ? [
          ["Receipt", form.receipt.slice(0, 8).toUpperCase()] as [
            string,
            ReactNode,
          ],
        ]
      : []),
  ];
  return (
    <div className="post-frame">
      <div className="post-page form-page">
        <header
          className="post-top"
          style={{ "--band": postTile(form.icon) } as CSSProperties}
        >
          <button
            type="button"
            className="text-button"
            onClick={() => returnToPortalList(portalPaths.forms)}
          >
            <ArrowLeft size={17} aria-hidden="true" />
            Forms
          </button>
          <div className="post-heading">
            <div>
              <h1>{form.title}</h1>
              <p className="post-byline">
                {form.author}, for{" "}
                {form.audience === "All students"
                  ? "all students"
                  : form.audience}
                {form.published_at && (
                  <>
                    <br />
                    Posted {dateLabel(form.published_at)}
                  </>
                )}
              </p>
              {!closed && !form.submitted && <Due at={form.deadline} />}
            </div>
            <span className="post-art">
              <PostArt name={form.icon} />
            </span>
          </div>
        </header>
        <div className="post-text">
          {form.description && (
            <p className="form-description">{form.description}</p>
          )}
          {open ? (
            <form
              id={id}
              noValidate
              onSubmit={(event) => void send(event)}
              onInput={({ target }) => {
                const question =
                  target instanceof Element && target.closest(".question")?.id;
                setUnclear((keys) =>
                  keys.filter((key) => `question-${key}` !== question),
                );
              }}
            >
              <FormFields
                fields={fields}
                values={values}
                versionId={form.version_id}
                disabled={busy}
                missing={left}
                unclear={unclear}
                onUploadBusy={(key, pending) =>
                  setUploading((current) => ({ ...current, [key]: pending }))
                }
                onChange={answer}
              />
            </form>
          ) : (
            <dl className="form-answers">
              {fields.map((field) => (
                <div key={field.id}>
                  <dt>{field.label}</dt>
                  {form.answers && (
                    <dd>{inWords(field, form.answers[field.id])}</dd>
                  )}
                </div>
              ))}
            </dl>
          )}
        </div>
        <aside aria-label="Your answers and details">
          <section
            className={`answer${open ? "" : " is-quiet"}${open || (form.submitted && next.length) ? " answer-bar" : ""}`}
            aria-labelledby={heading}
          >
            <div className="answer-heading">
              <h2 id={heading} ref={title} tabIndex={-1}>
                {!open && form.submitted && (
                  <Check size={20} aria-hidden="true" />
                )}
                {open
                  ? `${count} of ${fields.length} answered`
                  : form.submitted
                    ? "Sent"
                    : form.eligible
                      ? "You did not send this form"
                      : "Not sent to you"}
              </h2>
              {open && !form.submitted && <Due at={form.deadline} />}
              {open && (
                <p className="answer-narrow small">
                  {form.submitted ? "Changes not sent yet" : "Not sent yet"}
                </p>
              )}
              {!open && form.submitted && next.length > 0 && (
                <p className="muted small">
                  {plural(next.length, "more form")} to fill in
                </p>
              )}
            </div>
            {open ? (
              <>
                <span className="form-progress" aria-hidden="true">
                  <span
                    style={{ width: `${(count / fields.length) * 100}%` }}
                  />
                </span>
                <button
                  form={id}
                  className="button primary"
                  disabled={busy || waitsForFile || offline}
                >
                  {offline
                    ? "Reconnect to send"
                    : waitsForFile
                      ? "Adding your file…"
                      : busy
                        ? "Sending…"
                        : form.submitted
                          ? "Send changes"
                          : "Send form"}
                </button>
              </>
            ) : (
              form.submitted &&
              next.length > 0 && (
                <button
                  type="button"
                  className="button primary"
                  onClick={() => openForm(next[0], true)}
                >
                  Next form
                </button>
              )
            )}
            {left.length > 0 && (
              <p className="error" role="alert">
                {left.length === 1
                  ? "1 question still needs an answer."
                  : `${left.length} questions still need an answer.`}
              </p>
            )}
            {unclear.length > 0 && (
              <p className="error" role="alert">
                {unclear.length === 1
                  ? "1 answer cannot be read."
                  : `${unclear.length} answers cannot be read.`}
              </p>
            )}
            {error && (
              <p className="error" role="alert">
                {error}
              </p>
            )}
            {open && (
              <p className="answer-note answer-wide">
                {kept &&
                  `${form.submitted ? "Changes" : "Answers"} you have not sent stay on this device. `}
                {privacy}
              </p>
            )}
            {!form.eligible && (
              <p className="answer-note">
                Only the people it was sent to can fill it in.
              </p>
            )}
          </section>
          {open && (
            <p className="answer-note answer-narrow">
              {kept &&
                `${form.submitted ? "Changes" : "Answers"} you have not sent stay on this device. `}
              {privacy}
            </p>
          )}
          {form.submitted && (
            <div className="form-change">
              {!changing && form.updated_at && (
                <p>
                  {form.submitted_at === form.updated_at
                    ? "Sent"
                    : "Last changed"}{" "}
                  {moment(form.updated_at)}.{" "}
                  {unread
                    ? "Your answers show when you’re back online."
                    : form.editable && !closed
                      ? `You can change your answers until ${moment(form.deadline)}.`
                      : "Your answers cannot be changed."}
                </p>
              )}
              {form.editable && !closed && !unread && (
                <button
                  type="button"
                  className="text-button"
                  onClick={() => (changing ? stop() : setChanging(true))}
                >
                  {changing ? "Keep what I sent" : "Change my answers"}
                </button>
              )}
            </div>
          )}
          <dl className="post-facts">
            {facts.map(([name, value]) => (
              <div key={name}>
                <dt>{name}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </aside>
      </div>
    </div>
  );
}
