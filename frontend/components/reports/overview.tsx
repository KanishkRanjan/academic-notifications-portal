"use client";
import { updatePortalParams } from "../../lib/portal-location";
import {
  dueLabel,
  KIND_NAMES,
  overviewSchema,
  plural,
  type PostRow,
} from "../../lib/reports";
import {
  Filters,
  Loading,
  ShareBar,
  Stat,
  StudentName,
  percent,
  useFilters,
  useReport,
} from "./shared";

export function openPost(id: number) {
  updatePortalParams({
    tab: "posts",
    notice: String(id),
    student: null,
    edition: null,
    show: null,
  });
}

/** What is still missing for one post, in a sentence. */
export function missingLine(post: PostRow) {
  const verb = post.acknowledgement
    ? post.missing === 1
      ? "has not confirmed"
      : "have not confirmed"
    : post.missing === 1
      ? "has not opened it"
      : "have not opened it";
  return `${post.missing} of ${plural(post.sent, "student")} ${verb}`;
}

export function Overview() {
  const report = useReport("reports/overview" + useFilters(), overviewSchema);
  const data = report.data;
  return (
    <section aria-label="Needs attention">
      <Filters />
      <Loading report={report}>
        {data && (
          <>
            <dl className="report-stats">
              <Stat
                label="Important posts with students missing"
                value={data.totals.attention}
                hint={`of ${plural(data.totals.important, "important post")}`}
              />
              <Stat
                label="Opened while signed in"
                value={`${percent(data.totals.opened, data.totals.sent)}%`}
                hint={`${data.totals.opened.toLocaleString("en-IN")} of ${data.totals.sent.toLocaleString("en-IN")} notices`}
              />
              <Stat
                label="Overdue confirmations"
                value={data.totals.overdue}
                hint="past their deadline"
              />
            </dl>
            <h2>Important posts students are missing</h2>
            {data.attention.length ? (
              <ul className="attention-list">
                {data.attention.map((post) => (
                  <li key={post.revision_id}>
                    <button
                      type="button"
                      className="attention-row"
                      onClick={() => openPost(post.id)}
                    >
                      <span className="attention-title">
                        <strong>{post.title}</strong>
                        <small>
                          {KIND_NAMES[post.kind]} ·{" "}
                          {post.own_batches_only
                            ? "Your students only"
                            : post.audience}
                        </small>
                      </span>
                      <span className="attention-missing">
                        {missingLine(post)}
                        {post.deadline && post.acknowledgement && (
                          <small className={post.overdue ? "is-late" : ""}>
                            {dueLabel(post.deadline)}
                          </small>
                        )}
                      </span>
                      <ShareBar
                        label={post.acknowledgement ? "Confirmed" : "Opened"}
                        part={post.done}
                        whole={post.sent}
                      />
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="empty">
                {data.totals.important
                  ? "Nobody is missing an important post."
                  : "No important posts for these filters."}
              </p>
            )}
            <p className="fine-print">
              Important posts are mandatory, ask for a confirmation or have a
              deadline.
            </p>
            {data.batches.length > 0 && (
              <>
                <h2>Batches</h2>
                <div
                  className="table-wrap"
                  role="region"
                  aria-label="Batches compared"
                  tabIndex={0}
                >
                  <table className="report-table">
                    <thead>
                      <tr>
                        <th>Batch</th>
                        <th>Opened while signed in</th>
                        <th>Confirmed when asked</th>
                        <th>Overdue</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.batches.map((b) => (
                        <tr key={b.id}>
                          <td>
                            <button
                              type="button"
                              className="text-button report-name"
                              onClick={() =>
                                updatePortalParams({ batch: String(b.id) })
                              }
                            >
                              {b.label}
                            </button>
                          </td>
                          <td data-label="Opened">
                            <ShareBar
                              label={`${b.opened} of ${b.sent}`}
                              part={b.opened}
                              whole={b.sent}
                            />
                          </td>
                          <td data-label="Confirmed">
                            {b.required ? (
                              <ShareBar
                                label={`${b.confirmed} of ${b.required}`}
                                part={b.confirmed}
                                whole={b.required}
                              />
                            ) : (
                              "Nothing asked"
                            )}
                          </td>
                          <td data-label="Overdue">{b.overdue}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
            {data.students.length > 0 && (
              <>
                <h2>Students with the most to catch up on</h2>
                <ul className="behind-list">
                  {data.students.map((s) => (
                    <li key={s.user_id}>
                      <div>
                        <StudentName person={s} />
                      </div>
                      <span>
                        {s.overdue > 0 && (
                          <strong className="is-late">
                            {s.overdue} overdue
                          </strong>
                        )}
                        <small>{plural(s.todo, "post")} to confirm</small>
                      </span>
                    </li>
                  ))}
                </ul>
                <button
                  type="button"
                  className="button"
                  onClick={() => updatePortalParams({ tab: "students" })}
                >
                  See all students
                </button>
              </>
            )}
          </>
        )}
      </Loading>
    </section>
  );
}
