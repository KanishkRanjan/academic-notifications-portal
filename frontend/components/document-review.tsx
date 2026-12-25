"use client";
import { useEffect, useState, type ReactNode } from "react";
import type { z } from "zod";
import { api, okSchema } from "../lib/api";
import type { Issue, Source } from "../lib/documents";
import { Dialog } from "./interaction";
import { PdfPreview } from "./pdf-preview";

const LEVEL_LABEL = { blocking: "Fix", warning: "Check", note: "Note" };

export function message(err: unknown) {
  return err instanceof Error ? err.message : "Something went wrong.";
}

/** One seating plan or timetable, kept current while its files are scanned and after every change. */
export function useDocument<T extends { status: string }>(
  id: string,
  schema: z.ZodType<T>,
) {
  const [doc, setDoc] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [busy, setBusy] = useState(false);
  async function load() {
    setError("");
    try {
      setDoc(await api(`documents/${id}`, schema));
    } catch (err) {
      setError(message(err));
    }
  }
  useEffect(() => {
    void load();
  }, [id]);
  useEffect(() => {
    if (doc?.status !== "scanning") return;
    const timer = setTimeout(() => void load(), 3000);
    return () => clearTimeout(timer);
  }, [doc]);

  /** `quietly` leaves the buttons as they are, for what saves itself while somebody goes on. */
  async function run(action: string, body: unknown, quietly = false) {
    if (!quietly) setBusy(true);
    setActionError("");
    try {
      const next = await api(`documents/${id}/${action}`, schema, body);
      setDoc(next);
      return next;
    } catch (err) {
      setActionError(message(err));
      throw err;
    } finally {
      if (!quietly) setBusy(false);
    }
  }
  return { doc, error, load, actionError, busy, run };
}

export type Asking = {
  heading: string;
  body: string;
  required: boolean;
  confirm?: string;
  label?: string;
  run: (reason: string) => Promise<unknown>;
};

/** The question asked before an issue counts as settled. */
export function settling(
  issue: Issue,
  run: (action: string, body: unknown) => Promise<unknown>,
): Asking {
  return {
    heading:
      issue.level === "blocking" ? "Accept this problem" : "Is this fine?",
    body: issue.message,
    required: issue.level === "blocking",
    run: (reason) => run("resolve", { issue: issue.id, reason }),
  };
}

export function ScanState({
  doc,
  reload,
}: {
  doc: {
    status: string;
    error: string;
    files: { id: string; filename: string; scan: string; can_retry: boolean }[];
  };
  reload: () => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const stuck = doc.files.filter(({ scan }) => scan === "error");
  const again = stuck.filter(({ can_retry }) => can_retry);
  if (doc.status === "scanning" && stuck.length > 0)
    return (
      <div className="notice" role="alert">
        <p>
          The virus scan of{" "}
          {stuck.map(({ filename }) => filename).join(" and ")} did not work, so
          the file cannot be read yet.
          {!again.length &&
            " Whoever uploaded it can try again. You can also discard it and upload it once more."}
        </p>
        {problem && <p>{problem}</p>}
        {again.length > 0 && (
          <button
            type="button"
            className="button scan-again"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              setProblem("");
              try {
                for (const { id } of again)
                  await api(`files/${id}/retry`, okSchema, {});
                await reload();
              } catch (err) {
                setProblem(message(err));
              } finally {
                setBusy(false);
              }
            }}
          >
            Scan again
          </button>
        )}
      </div>
    );
  if (doc.status === "scanning")
    return (
      <p className="notice" role="status">
        The files are being checked for malware. Reading starts as soon as they
        are clean.
      </p>
    );
  if (doc.status === "failed")
    return (
      <p className="error" role="alert">
        {doc.error || "The document could not be read."}
      </p>
    );
  if (doc.status === "discarded")
    return (
      <p className="notice" role="status">
        This draft was discarded. Nothing from it was published.
      </p>
    );
  return null;
}

/** The uploaded PDF with the chosen value outlined, or the cell to look at in the sheet. */
export function SourceDocument({
  doc,
  focus,
}: {
  doc: {
    id: string;
    format?: "pdf" | "xlsx" | null;
    files: { id: string; filename: string; scan: string }[];
  };
  focus: Source;
}) {
  const pdf = doc.files.find(
    (f) => f.filename.toLowerCase().endsWith(".pdf") && f.scan === "clean",
  );
  return (
    <aside className="document-source" aria-label="Source document">
      {focus?.ref && (
        <p className="fine-print">
          Source: {doc.format === "xlsx" ? "cell" : "page"}{" "}
          {doc.format === "xlsx" ? focus.ref : focus.page}
        </p>
      )}
      {pdf ? (
        <PdfPreview
          src={`/api/documents/${doc.id}/source/${pdf.id}`}
          filename={pdf.filename}
          highlight={
            doc.format === "pdf" && focus
              ? { page: focus.page, box: focus.box }
              : null
          }
        />
      ) : (
        <p className="fine-print">
          Only the sheet was uploaded. Use the cell references to find each
          value in it.
        </p>
      )}
    </aside>
  );
}

export function Issues({
  issues,
  editable,
  show,
  resolve,
  action,
}: {
  issues: Issue[];
  editable: boolean;
  show: (issue: Issue) => void;
  resolve: (issue: Issue) => void;
  /** A way to put an issue right, beside the usual buttons. */
  action?: (issue: Issue) => ReactNode;
}) {
  const [notes, setNotes] = useState(false);
  const order = { blocking: 0, warning: 1, note: 2 };
  const shown = issues
    .filter((i) => notes || i.level !== "note")
    .sort((a, b) => order[a.level] - order[b.level]);
  const open = issues.filter((i) => i.level !== "note" && !i.resolution).length;
  return (
    <section className="panel" aria-labelledby="document-issues-heading">
      <div className="document-section-head">
        <h3 id="document-issues-heading">
          Checks {open ? `· ${open} to settle` : "· all settled"}
        </h3>
        <label className="document-toggle">
          <input
            type="checkbox"
            checked={notes}
            onChange={(e) => setNotes(e.target.checked)}
          />{" "}
          Show notes
        </label>
      </div>
      {!shown.length ? (
        <p className="empty">Nothing to check.</p>
      ) : (
        <ul className="document-issues">
          {shown.map((issue) => (
            <li
              key={issue.id}
              className={`issue-${issue.level}${issue.resolution ? " resolved" : ""}`}
            >
              <span className={`badge issue-badge-${issue.level}`}>
                {LEVEL_LABEL[issue.level]}
              </span>
              <div>
                <p>{issue.message}</p>
                {issue.resolution && (
                  <p className="fine-print">
                    Settled by {issue.resolution.by}
                    {issue.resolution.reason && `: ${issue.resolution.reason}`}
                  </p>
                )}
              </div>
              <div className="document-issue-actions">
                {issue.source && (
                  <button
                    type="button"
                    className="button"
                    onClick={() => show(issue)}
                  >
                    Show source
                  </button>
                )}
                {action?.(issue)}
                {editable && !issue.must_fix && issue.level !== "note" && (
                  <button
                    type="button"
                    className="button"
                    onClick={() => resolve(issue)}
                  >
                    {issue.resolution
                      ? "Reopen"
                      : issue.level === "blocking"
                        ? "Accept with a reason"
                        : "It’s fine"}
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function ReasonDialog({
  heading,
  body,
  required,
  confirm = "Confirm",
  label = required ? "Reason (kept in the activity log)" : "Note (optional)",
  run,
  close,
}: {
  heading: string;
  body: string;
  required: boolean;
  confirm?: string;
  label?: string;
  run: (reason: string) => Promise<unknown>;
  close: () => void;
}) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Dialog heading="document-reason-heading" onDismiss={close}>
      <h2 id="document-reason-heading">{heading}</h2>
      <p className="muted">{body}</p>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await run(reason);
            close();
          } catch (err) {
            setError(message(err));
            setBusy(false);
          }
        }}
      >
        <label className="field">
          {label}
          <textarea
            data-initial-focus
            required={required}
            minLength={required ? 5 : undefined}
            maxLength={500}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <button type="button" className="button" onClick={close}>
            Cancel
          </button>
          <button className="button primary" disabled={busy}>
            {confirm}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
