"use client";
import { useState } from "react";
import { api, okSchema } from "../../lib/api";
import {
  routeId,
  updatePortalParams,
  usePortalLocation,
} from "../../lib/portal-location";
import {
  day,
  dueLabel,
  duration,
  groupSchema,
  KIND_NAMES,
  moment,
  plural,
  postReportSchema,
  postsSchema,
  type Group,
  type PostReport,
  type RecipientRow,
} from "../../lib/reports";
import { ReasonDialog } from "../document-review";
import { GuestViewReport } from "./guest-views";
import { OpensChart, reminderLabel } from "./opens-chart";
import { openPost } from "./overview";
import { RemindDialog } from "./remind";
import {
  DetailHeading,
  Filters,
  ListChoice,
  Loading,
  ShareBar,
  Stat,
  StudentName,
  matches,
  useFilters,
  usePage,
  useReport,
} from "./shared";

export function Posts() {
  const { params } = usePortalLocation();
  const post = routeId(params, "notice");
  return post ? <Post key={post} id={post} /> : <PostList />;
}

function PostList() {
  const filters = useFilters();
  const report = useReport("reports/posts" + filters, postsSchema);
  const [term, setTerm] = useState("");
  const all = report.data ?? [];
  const rows = all.filter((p) =>
    `${p.title} ${p.audience}`
      .toLowerCase()
      .includes(term.trim().toLowerCase()),
  );
  const page = usePage(rows, `${filters} ${term}`);
  return (
    <section aria-label="Posts">
      <Filters />
      <Loading report={report}>
        <div className="report-tools">
          <label className="field">
            Find a post
            <input
              value={term}
              onChange={(e) => setTerm(e.target.value)}
              placeholder="Title or audience"
            />
          </label>
        </div>
        {rows.length ? (
          <div
            className="table-wrap"
            role="region"
            aria-label="Posts"
            tabIndex={0}
          >
            <table className="report-table">
              <thead>
                <tr>
                  <th>Post</th>
                  <th>Sent to</th>
                  <th>Opened while signed in</th>
                  <th>Done</th>
                  <th>Missing</th>
                </tr>
              </thead>
              <tbody>
                {page.rows.map((p) => (
                  <tr key={p.revision_id}>
                    <td>
                      <button
                        type="button"
                        className="text-button report-name"
                        onClick={() => openPost(p.id)}
                      >
                        {p.title}
                      </button>
                      <small>
                        {KIND_NAMES[p.kind]} · {p.audience} ·{" "}
                        {day(p.visible_from)}
                      </small>
                    </td>
                    <td data-label="Sent to">
                      {p.sent}
                      {p.own_batches_only && <small>Your students</small>}
                    </td>
                    <td data-label="Opened">
                      <ShareBar
                        label={`${p.opened} of ${p.sent}`}
                        part={p.opened}
                        whole={p.sent}
                      />
                    </td>
                    <td data-label="Done">
                      {p.acknowledgement ? (
                        `${p.done} confirmed`
                      ) : (
                        <small>Nothing asked</small>
                      )}
                    </td>
                    <td data-label="Missing">
                      {p.missing}
                      {p.overdue > 0 && (
                        <small className="is-late">{p.overdue} overdue</small>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {page.more}
          </div>
        ) : (
          <p className="empty">
            {all.length
              ? "No posts match your search."
              : "No posts for these filters."}
          </p>
        )}
      </Loading>
    </section>
  );
}

const STATES: Record<PostReport["state"], string> = {
  current: "Current version",
  replaced: "Replaced by a newer version",
  upcoming: "Not visible yet",
  withdrawn: "Withdrawn",
};

type Choice = Group | "all";
const CONFIRM_LISTS: { id: Choice; label: string }[] = [
  { id: "missing", label: "Missing it" },
  { id: "not_opened", label: "Not opened" },
  { id: "opened_not_done", label: "Opened, not confirmed" },
  { id: "late", label: "Late" },
  { id: "done", label: "Confirmed" },
  { id: "excused", label: "Excused" },
  { id: "all", label: "Everyone" },
];
const OPEN_LISTS: { id: Choice; label: string }[] = [
  { id: "missing", label: "Not opened" },
  { id: "done", label: "Opened" },
  { id: "excused", label: "Excused" },
  { id: "all", label: "Everyone" },
];

function Post({ id }: { id: number }) {
  const { params } = usePortalLocation();
  const version = routeId(params, "edition");
  const report = useReport(
    `reports/posts/${id}${version ? `?version=${version}` : ""}`,
    postReportSchema,
  );
  const data = report.data;
  return (
    <section aria-label="One post">
      <Loading report={report}>
        {data && (
          <>
            <DetailHeading
              title={data.title}
              back="All posts"
              close={() =>
                updatePortalParams({ notice: null, edition: null, show: null })
              }
            >
              <p className="muted">
                {KIND_NAMES[data.kind]} · {data.audience} · {data.author} ·
                posted {moment(data.visible_from)}
              </p>
              {data.deadline && (
                <p className="muted">
                  Deadline {moment(data.deadline)}
                  {data.acknowledgement && ` (${dueLabel(data.deadline)})`}
                </p>
              )}
              {data.versions.length > 1 && (
                <label className="field report-version">
                  Version
                  <select
                    value={data.revision_id}
                    onChange={(e) =>
                      updatePortalParams({
                        edition: e.target.value,
                        show: null,
                      })
                    }
                  >
                    {data.versions.map((v) => (
                      <option key={v.revision_id} value={v.revision_id}>
                        Version {v.number}: {STATES[v.state].toLowerCase()}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {data.state !== "current" && (
                <p className="notice">
                  {STATES[data.state]}. Students cannot be reminded about it.
                </p>
              )}
              {data.own_batches_only && (
                <p className="notice">
                  Showing your students only. This post also went to other
                  batches.
                </p>
              )}
            </DetailHeading>
            <Numbers data={data} />
            {data.totals.sent > 0 && (
              <OpensChart
                timeline={data.timeline}
                reminders={data.reminders}
                sent={data.totals.sent}
              />
            )}
            {data.reminders.length > 0 && (
              <>
                <h3>Reminders</h3>
                <ul className="student-lines">
                  {data.reminders.map((r) => (
                    <li key={r.id}>
                      <div>
                        <strong>{reminderLabel(r)}</strong>
                        <small>
                          {moment(r.at)}
                          {r.note && ` · “${r.note}”`}
                        </small>
                      </div>
                      <span>
                        {plural(r.students, "student")}
                        <small>
                          {r.opened_after} opened it afterwards
                          {data.acknowledgement &&
                            `, ${r.done_after} confirmed`}
                        </small>
                      </span>
                    </li>
                  ))}
                </ul>
              </>
            )}
            <PostStudents
              data={data}
              busy={report.busy}
              reload={report.reload}
            />
            {data.guest_views && (
              <GuestViewReport
                data={data.guest_views}
                revision={data.revision_id}
                canExport={data.can_export}
              />
            )}
          </>
        )}
      </Loading>
    </section>
  );
}

function Numbers({ data }: { data: PostReport }) {
  const { totals } = data;
  return (
    <dl className="report-stats">
      <Stat label="Sent to" value={totals.sent} hint="students" />
      <Stat
        label="Opened while signed in"
        value={totals.opened}
        hint={
          data.typical_seconds === null
            ? "nobody yet"
            : `usually within ${duration(data.typical_seconds)}`
        }
      />
      {data.acknowledgement && (
        <Stat
          label="Confirmed"
          value={totals.done}
          hint={totals.excused ? `${totals.excused} excused` : undefined}
        />
      )}
      <Stat
        label={data.acknowledgement ? "Not confirmed" : "Not opened"}
        value={totals.missing}
        hint={
          data.acknowledgement
            ? `${totals.not_opened} have not opened it`
            : "while signed in"
        }
      />
    </dl>
  );
}

/** What this student has done, and what is left. */
function progress(r: RecipientRow, confirm: boolean) {
  if (r.groups.includes("excused")) return `Excused: ${r.exempt_reason}`;
  if (r.groups.includes("missing"))
    return !confirm
      ? "Not opened while signed in"
      : r.opened_at
        ? "Left: confirm"
        : "Left: open and confirm";
  if (!confirm) return "Opened";
  return `Confirmed${r.acknowledged_at ? ` ${moment(r.acknowledged_at)}` : ""}`;
}

function PostStudents({
  data,
  busy,
  reload,
}: {
  data: PostReport;
  busy: boolean;
  reload: () => Promise<void>;
}) {
  const { params } = usePortalLocation();
  const confirm = data.acknowledgement;
  const lists = confirm ? CONFIRM_LISTS : OPEN_LISTS;
  const wanted = groupSchema.safeParse(params.get("show"));
  const show: Choice =
    params.get("show") === "all"
      ? "all"
      : wanted.success && lists.some((l) => l.id === wanted.data)
        ? wanted.data
        : "missing";
  const chosen = data.batches.find((b) => String(b.id) === params.get("batch"));
  const [term, setTerm] = useState("");
  const [reminding, setReminding] = useState(false);
  const [excusing, setExcusing] = useState<RecipientRow | null>(null);
  const [message, setMessage] = useState("");

  const here = data.recipients.filter(
    (r) => !chosen || r.batch_id === chosen.id,
  );
  const inList = (list: Choice) =>
    list === "all" ? here : here.filter((r) => r.groups.includes(list));
  const rows = inList(show).filter((r) => matches(r, term));
  const page = usePage(rows, `${show} ${chosen?.id} ${term}`);
  const remindable = rows.filter((r) => r.can_remind).length;
  const several = data.batches.length > 1;

  const download = new URLSearchParams({ show });
  if (chosen) download.set("batch", String(chosen.id));
  if (term.trim()) download.set("q", term.trim());

  return (
    <>
      {several && (
        <>
          <h3>By batch</h3>
          <div className="batch-bars" role="group" aria-label="Filter by batch">
            {data.batches.map((b) => {
              const on = b === chosen;
              return (
                <button
                  type="button"
                  key={b.id ?? "none"}
                  aria-pressed={on}
                  disabled={b.id === null}
                  onClick={() =>
                    updatePortalParams({ batch: on ? null : String(b.id) })
                  }
                >
                  <ShareBar
                    label={b.label || "No batch"}
                    part={b.done}
                    whole={b.sent}
                  />
                  <small>
                    {b.done} of {b.sent} {confirm ? "confirmed" : "opened"}
                    {b.missing > 0 && `, ${b.missing} missing`}
                  </small>
                </button>
              );
            })}
          </div>
        </>
      )}
      <h3>Students{chosen && ` in ${chosen.label}`}</h3>
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      <div className="report-tools">
        <ListChoice
          label="Students to show"
          selected={show}
          onSelect={(next) =>
            updatePortalParams({ show: next === "missing" ? null : next })
          }
          options={lists.map((l) => ({ ...l, count: inList(l.id).length }))}
        />
        <label className="field">
          Find a student
          <input
            value={term}
            onChange={(e) => setTerm(e.target.value)}
            placeholder="Name or roll number"
          />
        </label>
        <div className="report-actions">
          {data.can_remind && remindable > 0 && (
            <button
              type="button"
              className="button primary"
              disabled={busy}
              onClick={() => {
                setMessage("");
                setReminding(true);
              }}
            >
              Remind {plural(remindable, "student")}
            </button>
          )}
          {data.can_export && rows.length > 0 && (
            <a
              className="button"
              href={`/api/export/content/${data.revision_id}?${download}`}
            >
              Download this list
            </a>
          )}
        </div>
      </div>
      {rows.length ? (
        <div
          className="table-wrap"
          role="region"
          aria-label="Students"
          tabIndex={0}
        >
          <table className="report-table">
            <thead>
              <tr>
                <th>Student</th>
                <th>Opened while signed in</th>
                <th>{confirm ? "Confirmation" : "Status"}</th>
                <th>Possible reason</th>
                <th>
                  <span className="visually-hidden">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {page.rows.map((r) => (
                <tr key={r.id}>
                  <td>
                    <StudentName person={r} hideBatch={!several} />
                  </td>
                  <td data-label="Opened">
                    {r.opened_at ? moment(r.opened_at) : "Not yet"}
                  </td>
                  <td data-label={confirm ? "Confirmation" : "Status"}>
                    {progress(r, confirm)}
                    {r.groups.includes("late") && (
                      <small className="is-late">
                        {r.groups.includes("missing") ? "Overdue" : "Late"}
                      </small>
                    )}
                  </td>
                  <td data-label="Possible reason">
                    {r.reason ?? "–"}
                    {r.reminded_at ? (
                      <small>Reminded {moment(r.reminded_at)}</small>
                    ) : (
                      r.blocked && <small>{r.blocked}</small>
                    )}
                  </td>
                  <td>
                    {(r.groups.includes("missing") || r.exempt_reason) && (
                      <button
                        type="button"
                        className="button compact"
                        onClick={() => {
                          setMessage("");
                          setExcusing(r);
                        }}
                      >
                        {r.exempt_reason ? "Undo excuse" : "Excuse"}
                        <span className="visually-hidden"> {r.name}</span>
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {page.more}
        </div>
      ) : (
        <p className="empty">
          {inList(show).length
            ? "No students match your search."
            : show === "missing"
              ? "Nobody is missing this."
              : "No students in this list."}
        </p>
      )}
      <p className="fine-print">
        Posts can be read without signing in, so “not opened” does not mean a
        student has not read it. Reasons are guesses from sign-ins and email
        delivery. Students are listed under their batch when this was published.
      </p>
      {reminding && (
        <RemindDialog
          revision={data.revision_id}
          rows={rows.filter((r) => r.groups.includes("missing"))}
          close={() => setReminding(false)}
          sent={(text) => {
            setReminding(false);
            setMessage(text);
            void reload();
          }}
        />
      )}
      {excusing && (
        <ReasonDialog
          heading={
            excusing.exempt_reason
              ? `Undo the excuse for ${excusing.name}?`
              : `Excuse ${excusing.name}?`
          }
          body={
            excusing.exempt_reason
              ? "They count as missing again if they have not done this."
              : "They no longer count as missing and are not reminded about this post."
          }
          required
          confirm={excusing.exempt_reason ? "Undo excuse" : "Excuse"}
          run={async (reason) => {
            await api("recipient-exemption", okSchema, {
              recipient_id: excusing.id,
              exempt: !excusing.exempt_reason,
              reason,
            });
            setMessage(
              excusing.exempt_reason
                ? `${excusing.name} is no longer excused.`
                : `${excusing.name} is excused.`,
            );
            void reload();
          }}
          close={() => setExcusing(null)}
        />
      )}
    </>
  );
}
