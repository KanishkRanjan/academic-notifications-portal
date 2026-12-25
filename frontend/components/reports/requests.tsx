"use client";
import {
  dueLabel,
  moment,
  REQUEST_NAMES,
  type PostReport,
  type RecipientRow,
  type RequestKind,
} from "../../lib/reports";
import { ShareBar, StudentName } from "./shared";
import { usePage } from "../interaction";

/** What the post asks for, how many did each thing, and what they replied. */
export function Requests({ data }: { data: PostReport }) {
  if (!data.requests.length && !data.hidden_requests.length) return null;
  const several = new Set(data.requests.map((r) => r.due)).size > 1;
  return (
    <>
      <h3>What students were asked to do</h3>
      <ul className="request-results">
        {data.requests.map((r) => (
          <li key={r.kind}>
            <ShareBar
              label={r.title || r.question || REQUEST_NAMES[r.kind].column}
              part={r.done}
              whole={r.asked}
            />
            <small>
              {(r.title || r.question) && `${REQUEST_NAMES[r.kind].column}: `}
              {r.done} of {r.asked} done
              {several && r.due && ` · ${dueLabel(r.due)}`}
            </small>
            {r.options.length > 0 && (
              <ul aria-label="Replies by option">
                {r.options.map((o) => (
                  <li key={o.label}>
                    <ShareBar
                      label={`${o.label}: ${o.count}`}
                      part={o.count}
                      whole={r.done}
                    />
                  </li>
                ))}
              </ul>
            )}
            {r.kind === "reply" && !r.options.length && (
              <WrittenReplies rows={data.recipients} />
            )}
          </li>
        ))}
      </ul>
      {data.hidden_requests.length > 0 && (
        <p className="notice">
          This post also asks students to{" "}
          {data.hidden_requests
            .map((kind) =>
              kind === "form" ? "fill in a form" : "answer a poll",
            )
            .join(" and ")}
          . You do not have permission to see who did, so the numbers here leave
          it out.
        </p>
      )}
    </>
  );
}

function WrittenReplies({ rows }: { rows: RecipientRow[] }) {
  const written = rows.filter((r) => r.reply?.text);
  const page = usePage(written, "replies");
  if (!written.length) return null;
  return (
    <details>
      <summary>Read the replies ({written.length})</summary>
      <ul className="student-lines">
        {page.rows.map((r) => (
          <li key={r.id}>
            <div>
              <StudentName person={r} />
            </div>
            <span className="written-reply">
              {r.reply?.text}
              {r.reply?.changed_at && (
                <small>Changed {moment(r.reply.changed_at)}</small>
              )}
            </span>
          </li>
        ))}
      </ul>
      {page.more}
    </details>
  );
}

/** One student's progress on one request, for its column. */
export function StepCell({
  row,
  kind,
  options,
}: {
  row: RecipientRow;
  kind: RequestKind;
  options: { label: string }[];
}) {
  const step = row.steps[kind];
  if (!step) return <>Not asked</>;
  if (!step.done)
    return (
      <>
        {row.groups.includes("excused") ? "Excused" : "Not yet"}
        {step.late && !row.groups.includes("excused") && (
          <small className="is-late">Overdue</small>
        )}
      </>
    );
  const answer =
    kind === "reply" &&
    row.reply &&
    (row.reply.choice === null
      ? row.reply.text
      : options[row.reply.choice]?.label);
  return (
    <>
      {answer ? (
        <span className="written-reply">{answer}</span>
      ) : step.at ? (
        moment(step.at)
      ) : (
        "Done"
      )}
      {answer && step.at && <small>{moment(step.at)}</small>}
      {step.late && <small className="is-late">Late</small>}
    </>
  );
}
