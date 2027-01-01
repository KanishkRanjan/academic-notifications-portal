"use client";
import { useState } from "react";
import { api } from "../../lib/api";
import { errorMessage } from "../../lib/academic";
import { plural, remindSchema, type RecipientRow } from "../../lib/reports";
import { Dialog } from "../interaction";

/** Ask before reminding: how many students it reaches, who is left out and why, and a note. */
export function RemindDialog({
  revision,
  rows,
  close,
  sent,
}: {
  revision: number;
  rows: RecipientRow[];
  close: () => void;
  sent: (message: string) => void;
}) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const chosen = rows.filter((r) => r.can_remind);
  const left = new Map<string, number>();
  for (const r of rows)
    if (!r.can_remind && r.blocked)
      left.set(r.blocked, (left.get(r.blocked) ?? 0) + 1);
  return (
    <Dialog heading="remind-heading" onDismiss={busy ? undefined : close}>
      <h2 id="remind-heading">Remind {plural(chosen.length, "student")}?</h2>
      <p className="muted">
        They get an email and a device notification, unless they turned those
        off, and see this post first in their inbox marked Reminder. Each
        student can be reminded about a post once a day.
      </p>
      {left.size > 0 && (
        <ul className="fine-print">
          {[...left].map(([reason, count]) => (
            <li key={reason}>
              {plural(count, "student")} left out: {reason.toLowerCase()}
            </li>
          ))}
        </ul>
      )}
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError("");
          try {
            const result = await api("reports/remind", remindSchema, {
              revision_id: revision,
              recipient_ids: chosen.map((r) => r.id),
              note,
            });
            sent(
              `Reminded ${plural(result.reminded, "student")}.` +
                (result.left_out
                  ? ` ${plural(result.left_out, "student")} no longer needed it or could not be reached.`
                  : ""),
            );
          } catch (err) {
            setError(errorMessage(err));
            setBusy(false);
          }
        }}
      >
        <label className="field">
          Note to these students (optional)
          <textarea
            data-initial-focus
            maxLength={300}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={close}
          >
            Cancel
          </button>
          <button className="button primary" disabled={busy}>
            {busy ? "Sending…" : `Remind ${plural(chosen.length, "student")}`}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
