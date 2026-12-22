"use client";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Check, Circle } from "lucide-react";
import {
  api,
  okSchema,
  requestChoicesSchema,
  type Detail,
  type Post,
  type PostRequest,
  type RequestFields,
} from "../lib/api";
import { dueLabel, moment, plural } from "../lib/reports";
import { Picker } from "./picker";

// --- for staff ----------------------------------------------------------------------------------

/** What the editor holds while staff decide. `fields` turns it into what Django stores. */
export type Asking = {
  open: "" | "link" | "file";
  confirm: boolean;
  reply: boolean;
  question: string;
  choose: boolean;
  options: string;
  answer: boolean;
  target: string;
};

export function asking(saved?: RequestFields): Asking {
  return {
    open: saved?.open_link ? "link" : saved?.open_file ? "file" : "",
    confirm: saved?.acknowledgement ?? false,
    reply: !!saved?.question,
    question: saved?.question ?? "",
    choose: saved?.question ? saved.options.length > 0 : true,
    options: saved?.options.join("\n") ?? "",
    answer: !!(saved?.form_id || saved?.poll_id),
    target: saved?.form_id
      ? `form:${saved.form_id}`
      : saved?.poll_id
        ? `poll:${saved.poll_id}`
        : "",
  };
}

export function asksAnything(a: Asking) {
  return !!a.open || a.confirm || a.reply || a.answer;
}

export function fields(a: Asking): RequestFields {
  const [type, id] = a.answer ? a.target.split(":") : [];
  return {
    acknowledgement: a.confirm,
    question: a.reply ? a.question.trim() : "",
    options:
      a.reply && a.choose
        ? a.options
            .split("\n")
            .map((o) => o.trim())
            .filter(Boolean)
        : [],
    form_id: type === "form" ? Number(id) : null,
    poll_id: type === "poll" ? Number(id) : null,
    open_link: a.open === "link",
    open_file: a.open === "file",
  };
}

/** Why the draft cannot be saved yet. Django checks everything again. */
export function askingProblem(a: Asking) {
  if (a.answer && !a.target) return "Choose the form or poll students fill in.";
  if (a.reply && a.choose && fields(a).options.length < 2)
    return "Write at least two options, one per line.";
  return "";
}

/** The editor's “What should students do?” section. */
export function RequestEditor({
  value,
  onChange,
  audience,
}: {
  value: Asking;
  onChange: (next: Asking) => void;
  /** The post's audience keys. A form or poll must have been published for exactly these. */
  audience: string[];
}) {
  const name = useId();
  const set = (change: Partial<Asking>) => onChange({ ...value, ...change });
  return (
    <fieldset className="request-editor">
      <legend>What should students do? (optional)</legend>
      <p className="muted small">
        The report shows who has done each one. Students who have not are
        reminded.
      </p>
      <label className="choice">
        <input
          type="checkbox"
          checked={!!value.open}
          onChange={(e) => set({ open: e.target.checked ? "link" : "" })}
        />
        Open the link or file
      </label>
      {value.open && (
        <div className="request-options">
          {(
            [
              ["link", "The post’s link: its action link, or the first listed"],
              ["file", "The attached file"],
            ] as const
          ).map(([id, label]) => (
            <label className="choice" key={id}>
              <input
                type="radio"
                name={`${name}-open`}
                checked={value.open === id}
                onChange={() => set({ open: id })}
              />
              {label}
            </label>
          ))}
        </div>
      )}
      <label className="choice">
        <input
          type="checkbox"
          checked={value.confirm}
          onChange={(e) => set({ confirm: e.target.checked })}
        />
        Confirm they read it
      </label>
      <label className="choice">
        <input
          type="checkbox"
          checked={value.reply}
          onChange={(e) => set({ reply: e.target.checked })}
        />
        Reply to a question
      </label>
      {value.reply && (
        <div className="request-options">
          <label className="field">
            Question
            <input
              required
              maxLength={300}
              value={value.question}
              onChange={(e) => set({ question: e.target.value })}
            />
          </label>
          <label className="choice">
            <input
              type="radio"
              name={`${name}-reply`}
              checked={value.choose}
              onChange={() => set({ choose: true })}
            />
            Students choose an option
          </label>
          <label className="choice">
            <input
              type="radio"
              name={`${name}-reply`}
              checked={!value.choose}
              onChange={() => set({ choose: false })}
            />
            Students write up to 500 characters
          </label>
          {value.choose && (
            <label className="field">
              Options, one per line (2 to 10)
              <textarea
                required
                value={value.options}
                onChange={(e) => set({ options: e.target.value })}
              />
            </label>
          )}
        </div>
      )}
      <label className="choice">
        <input
          type="checkbox"
          checked={value.answer}
          onChange={(e) => set({ answer: e.target.checked })}
        />
        Fill in a form or poll
      </label>
      {value.answer && (
        <div className="request-options">
          <TargetPicker
            audience={audience}
            value={value.target}
            onChange={(target) => set({ target })}
          />
        </div>
      )}
    </fieldset>
  );
}

/** What a draft will ask of students, for whoever reviews it. */
export function RequestSummary({
  asks,
  deadline,
}: {
  asks: RequestFields & { target_title: string };
  deadline: string | null;
}) {
  const own = [
    asks.open_link && "Open the link",
    asks.open_file && "Open the attached file",
    asks.acknowledgement && "Confirm that they read it",
    asks.question &&
      `Reply to “${asks.question}” ${asks.options.length ? `by choosing: ${asks.options.join("; ")}` : "in up to 500 characters"}`,
  ].filter((line): line is string => !!line);
  if (!own.length && !asks.target_title) return null;
  return (
    <div className="request-summary">
      <strong>Students will be asked to</strong>
      <ul>
        {own.map((line) => (
          <li key={line}>{line}</li>
        ))}
        {asks.target_title && (
          <li>
            {asks.form_id ? "Fill in the form" : "Answer the poll"} “
            {asks.target_title}”, by its own deadline
          </li>
        )}
      </ul>
      {own.length > 0 && (
        <p className="muted small">
          {deadline ? `Deadline: ${moment(deadline)}` : "No deadline"}
        </p>
      )}
    </div>
  );
}

function TargetPicker({
  audience,
  value,
  onChange,
}: {
  audience: string[];
  value: string;
  onChange: (value: string) => void;
}) {
  const query = audience.map((k) => `key=${encodeURIComponent(k)}`).join("&");
  const [state, setState] = useState<{
    query: string;
    nodes: { label: string; children: { value: string; label: string }[] }[];
    error: string;
  } | null>(null);
  useEffect(() => {
    if (!query) return;
    let active = true;
    api(`post-requests/choices?${query}`, requestChoicesSchema).then(
      ({ forms, polls }) => {
        const nodes = [
          { label: "Forms", type: "form", rows: forms },
          { label: "Polls", type: "poll", rows: polls },
        ]
          .filter((group) => group.rows.length)
          .map(({ label, type, rows }) => ({
            label,
            children: rows.map((row) => ({
              value: `${type}:${row.id}`,
              label: row.title,
              summary: row.title,
              hint: `closes ${moment(row.deadline)}`,
            })),
          }));
        if (active) setState({ query, nodes, error: "" });
      },
      (e) => {
        if (active)
          setState({
            query,
            nodes: [],
            error: e instanceof Error ? e.message : "Could not load the list.",
          });
      },
    );
    return () => {
      active = false;
    };
  }, [query]);
  if (!query) return <p className="muted small">Choose the audience first.</p>;
  if (state?.query !== query)
    return (
      <p className="muted small" role="status">
        Loading forms and polls…
      </p>
    );
  if (state.error)
    return (
      <p className="error" role="alert">
        {state.error}
      </p>
    );
  if (!state.nodes.length)
    return (
      <p className="muted small">
        No open form or poll was published for exactly this audience. Publish
        one first, then choose it here.
      </p>
    );
  const known = state.nodes.some((n) =>
    n.children.some((c) => c.value === value),
  );
  return (
    <>
      <Picker
        label="Form or poll"
        nodes={state.nodes}
        selected={known ? [value] : []}
        onChange={([next]) => onChange(next ?? "")}
      />
      {value && !known && (
        <p className="error" role="alert">
          The form or poll chosen before is closed or was published for another
          audience. Choose another one.
        </p>
      )}
      <p className="muted small">It keeps its own deadline.</p>
    </>
  );
}

// --- for students -------------------------------------------------------------------------------

const left = (post: Post) =>
  post.requests.filter((r) => !r.done && !r.closed).length;

/** What a post asks, in a few words, for lists. */
export function RequestBadge({ post }: { post: Post }) {
  if (!post.requests.length) return null;
  if (!post.eligible)
    return <span className="ack-pending">Asks for a response</span>;
  if (post.excused) return <span className="ack-done">Excused</span>;
  if (post.requests.every((r) => r.done))
    return (
      <span className="ack-done">
        <Check size={13} aria-hidden="true" /> Done
      </span>
    );
  if (!left(post)) return <span className="ack-done">Closed</span>;
  return (
    <span className="ack-pending">
      {plural(left(post), "thing")} to do
      {post.due && ` · ${dueLabel(post.due)}`}
    </span>
  );
}

const TITLES: Record<PostRequest["kind"], (r: PostRequest) => string> = {
  link: () => "Open the link",
  file: () => "Open the attached file",
  confirm: () => "Confirm that you read this",
  reply: (r) => r.question,
  form: (r) => (r.title ? `Fill in the form “${r.title}”` : "Fill in a form"),
  poll: (r) => (r.title ? `Answer the poll “${r.title}”` : "Answer a poll"),
};

/** When it was done, or by when it is due. */
function status(r: PostRequest) {
  if (r.done) {
    const word =
      r.kind === "link" || r.kind === "file"
        ? "Opened"
        : r.kind === "reply"
          ? "Replied"
          : "Done";
    return `${word}${r.at ? ` ${moment(r.at)}` : ""}${r.late ? ", late" : ""}`;
  }
  if (r.closed) return "Closed. It can no longer be answered.";
  return r.due ? dueLabel(r.due) : "";
}

/** What staff can see, in full, before a student does anything. */
function visibility(post: Detail) {
  const kinds = new Set(post.requests.map((r) => r.kind));
  const lines = [
    "Staff who can open this post’s report see your name and when you did each of these while signed in.",
  ];
  if (kinds.has("reply")) lines.push("They also see your reply.");
  if (kinds.has("link") || kinds.has("file"))
    lines.push("Opening a link or file shows only that you opened it.");
  if (kinds.has("form"))
    lines.push("Your form answers are seen by staff who manage that form.");
  if (kinds.has("poll"))
    lines.push(
      "For the poll they may see whether you took part, never when. The poll says whether answers are anonymous.",
    );
  return lines.join(" ");
}

/** The things a post asks for, what is left, and how to do each one. */
export function Checklist({
  post,
  signedIn,
  offline,
  login,
  changed,
  track,
}: {
  post: Detail;
  signedIn: boolean;
  offline: boolean;
  login: () => void;
  changed: () => Promise<void>;
  /** Records that the link or file was opened from here. */
  track: (kind: "link" | "file") => void;
}) {
  const heading = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  // The button that was pressed is gone once something is done, so focus moves to the result.
  const result = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (message) result.current?.focus();
  }, [message]);
  const active = signedIn && post.eligible && !post.excused;
  const file = post.attachments.find(
    (a) =>
      a.scan === "clean" || (post.kind === "general" && a.scan === "bypassed"),
  );

  async function act(action: string, body: object, done: string) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api(`revisions/${post.revision_id}/${action}`, okSchema, body);
      await changed();
      setMessage(done);
    } catch (e) {
      setError(e instanceof Error ? e.message : "This was not recorded.");
    } finally {
      setBusy(false);
    }
  }

  function control(r: PostRequest): ReactNode {
    if (!active) return null;
    if (r.kind === "link" && r.url)
      return (
        <a
          className={`button ${r.done ? "" : "primary"}`}
          href={r.url}
          target="_blank"
          rel="noreferrer"
          onClick={() => track("link")}
        >
          {r.done ? "Open again" : post.action_label || "Open the link"}
        </a>
      );
    if (r.kind === "file" && file)
      return (
        <a
          className={`button ${r.done ? "" : "primary"}`}
          href={`/api/files/${file.id}`}
          target="_blank"
          rel="noreferrer"
          onClick={() => track("file")}
        >
          {r.done ? "Open again" : "Open"} {file.filename}
        </a>
      );
    if (r.kind === "confirm" && !r.done)
      return (
        <button
          type="button"
          className="button primary"
          disabled={busy || offline}
          onClick={() => void act("confirm", {}, "Your confirmation is saved.")}
        >
          {offline ? "Reconnect to confirm" : "Confirm"}
        </button>
      );
    if (r.kind === "reply")
      return (
        <ReplyForm
          key={`${r.reply?.choice ?? ""}:${r.reply?.text ?? ""}`}
          request={r}
          busy={busy}
          offline={offline}
          send={(body) => void act("reply", body, "Your reply is saved.")}
        />
      );
    if ((r.kind === "form" || r.kind === "poll") && !r.done && !r.closed)
      return (
        <a
          className="button primary"
          href={
            r.kind === "form"
              ? `/forms?version=${r.target}`
              : `/polls#poll-${r.target}`
          }
        >
          {r.kind === "form" ? "Open the form" : "Open the poll"}
        </a>
      );
    return null;
  }

  const done = post.requests.filter((r) => r.done).length;
  return (
    <section className="request-list" aria-labelledby={heading}>
      <h2 id={heading}>What you need to do</h2>
      <p className="muted small">
        {post.excused
          ? "Staff excused you from this post. You do not need to do anything."
          : active
            ? `${done} of ${post.requests.length} done`
            : signedIn
              ? "This is asked of the students who received this post. It was not sent to you."
              : "This is asked of the students who received this post."}
      </p>
      <ul>
        {post.requests.map((r) => (
          <li key={r.kind} className={r.done ? "is-done" : ""}>
            {r.done ? (
              <Check size={18} aria-hidden="true" />
            ) : (
              <Circle size={18} aria-hidden="true" />
            )}
            <div>
              <strong id={`${heading}-${r.kind}`}>{TITLES[r.kind](r)}</strong>
              <small className={!r.done && r.late ? "is-late" : ""}>
                {!post.excused &&
                  [active && !r.done && !r.closed && "Not done yet", status(r)]
                    .filter(Boolean)
                    .join(" · ")}
              </small>
              {control(r)}
            </div>
          </li>
        ))}
      </ul>
      {!signedIn && (
        <button type="button" className="button primary" onClick={login}>
          Sign in to respond
        </button>
      )}
      {message && (
        <p className="notice" role="status" ref={result} tabIndex={-1}>
          {message}
        </p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {active && <p className="fine-print">{visibility(post)}</p>}
    </section>
  );
}

function ReplyForm({
  request,
  busy,
  offline,
  send,
}: {
  request: PostRequest;
  busy: boolean;
  offline: boolean;
  send: (body: { choice: number } | { text: string }) => void;
}) {
  const name = useId();
  const saved = request.reply;
  const [editing, setEditing] = useState(!saved);
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => {
    if (editing && saved)
      form.current
        ?.querySelector<HTMLElement>("input:checked, textarea")
        ?.focus();
  }, [editing, saved]);
  const [choice, setChoice] = useState(saved?.choice ?? null);
  const [text, setText] = useState(saved?.text ?? "");
  const written = !request.options.length;
  const fixed = !!request.due && new Date(request.due).getTime() <= Date.now();
  if (!editing)
    return (
      <div className="request-reply">
        <p>
          {written
            ? saved?.text
            : saved?.choice != null && request.options[saved.choice]}
        </p>
        {fixed ? (
          <small>
            The deadline has passed, so it can no longer be changed.
          </small>
        ) : (
          <button
            type="button"
            className="button compact"
            onClick={() => setEditing(true)}
          >
            Change your reply
          </button>
        )}
      </div>
    );
  return (
    <form
      ref={form}
      onSubmit={(e) => {
        e.preventDefault();
        if (written) send({ text });
        else if (choice !== null) send({ choice });
      }}
    >
      {written ? (
        <label className="field">
          <span className="visually-hidden">{request.question}</span>
          <textarea
            required
            maxLength={500}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <small className="muted">{500 - text.length} characters left</small>
        </label>
      ) : (
        <fieldset className="choices">
          <legend className="visually-hidden">{request.question}</legend>
          {request.options.map((option, index) => (
            <label className="choice" key={option}>
              <input
                type="radio"
                required
                name={name}
                checked={choice === index}
                onChange={() => setChoice(index)}
              />
              {option}
            </label>
          ))}
        </fieldset>
      )}
      <button className="button primary" disabled={busy || offline}>
        {offline ? "Reconnect to reply" : saved ? "Save reply" : "Send reply"}
      </button>
    </form>
  );
}
