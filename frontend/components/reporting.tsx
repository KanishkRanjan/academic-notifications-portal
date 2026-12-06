"use client";
import { useEffect, useState, useRef } from "react";
import { z } from "zod";
import { api, okSchema, type Session } from "../lib/api";
import { errorMessage } from "../lib/academic";
import {
  managementSchema,
  reportsSchema,
  contentReportSchema,
  personalSchema,
  pollReportSchema,
  type Management,
} from "../lib/management";
import { LoadError, SectionTabs } from "./interaction";
import { ManagementControls } from "./management-controls";
const tabs = z.enum(["content", "polls", "delivery", "controls"]);
export function Reports({
  session,
  changed,
}: {
  session: Session;
  changed: () => Promise<void>;
}) {
  const [data, setData] = useState<Management | null>(null);
  const [generation, setGeneration] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [tab, setTab] = useState<z.infer<typeof tabs>>("content");
  const [message, setMessage] = useState("");
  const can = (c: string) =>
    session.areas.some((a) => a.permissions.includes(c));
  const content = session.areas.some((a) =>
    a.permissions.some(
      (p) => p === "content.reports" || /^content\.\w+\.reports$/.test(p),
    ),
  );
  const available = (
    [
      { id: "content", label: "Content reports", show: content },
      { id: "polls", label: "Poll reports", show: can("poll.participation") },
      {
        id: "delivery",
        label: "Email delivery",
        show: can("notification.retry"),
      },
      {
        id: "controls",
        label: "Rules & permissions",
        show: can("notification.rules.manage") || can("overwrites.manage"),
      },
    ] satisfies { id: z.infer<typeof tabs>; label: string; show: boolean }[]
  ).filter((item) => item.show);
  const current =
    available.find((item) => item.id === tab)?.id ?? available[0]?.id;
  async function refresh() {
    setData(await api("management", managementSchema));
  }
  async function reload() {
    setRefreshing(true);
    setMessage("");
    try {
      await refresh();
      setGeneration((v) => v + 1);
    } catch (err) {
      setMessage(errorMessage(err));
    } finally {
      setRefreshing(false);
    }
  }
  useEffect(() => {
    void reload();
  }, []);
  return (
    <section>
      <div className="page-heading">
        <div>
          <div className="eyebrow">MANAGEMENT</div>
          <h1>Reports and controls.</h1>
          <p>
            Review academic communication and configure the permissions you
            manage.
          </p>
        </div>
        <button
          className="button"
          disabled={refreshing}
          onClick={() => void reload()}
        >
          {refreshing ? "Refreshing…" : "Refresh reports"}
        </button>
      </div>
      {message && (
        <p role="alert" className="error">
          {message}
        </p>
      )}
      {current && (
        <SectionTabs
          label="Reports & controls"
          items={available}
          selected={current}
          onSelect={setTab}
        >
          {!data ? (
            !message && <p role="status">Loading management tools…</p>
          ) : current === "content" ? (
            <ContentReports key={generation} />
          ) : current === "polls" ? (
            <PollReports key={generation} data={data} />
          ) : current === "delivery" ? (
            <Deliveries data={data} refresh={refresh} />
          ) : (
            <ManagementControls
              data={data}
              changed={async () => {
                await refresh();
                await changed();
              }}
            />
          )}
        </SectionTabs>
      )}
    </section>
  );
}
function ContentReports() {
  const selectedRequest = useRef(0);
  const versionSelect = useRef<HTMLSelectElement>(null);
  const [reports, setReports] = useState<z.infer<typeof reportsSchema>>([]);
  const [listStatus, setListStatus] = useState<
    { kind: "loading" | "ready" } | { kind: "error"; message: string }
  >({ kind: "loading" });
  const [selected, setSelected] = useState<
    z.infer<typeof reportsSchema>[number] | null
  >(null);
  const [reportStatus, setReportStatus] = useState<
    | { kind: "idle" | "loading" }
    | { kind: "error"; message: string }
    | { kind: "ready"; detail: z.infer<typeof contentReportSchema> }
  >({ kind: "idle" });
  const detail = reportStatus.kind === "ready" ? reportStatus.detail : null;
  const [person, setPerson] = useState<z.infer<typeof personalSchema> | null>(
    null,
  );
  const [personName, setPersonName] = useState("");
  const [query, setQuery] = useState("");
  const [message, setMessage] = useState("");
  const [action, setAction] = useState<{ id: number; exempt: boolean } | null>(
    null,
  );
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  async function loadReports() {
    setListStatus({ kind: "loading" });
    try {
      setReports(await api("reports", reportsSchema));
      setListStatus({ kind: "ready" });
    } catch (err) {
      setListStatus({ kind: "error", message: errorMessage(err) });
    }
  }
  async function loadVersion(id: number) {
    const request = ++selectedRequest.current;
    if (!id) {
      setReportStatus({ kind: "idle" });
      return;
    }
    setReportStatus({ kind: "loading" });
    try {
      const detail = await api(`reports/content/${id}`, contentReportSchema);
      if (selectedRequest.current === request)
        setReportStatus({ kind: "ready", detail });
    } catch (err) {
      if (selectedRequest.current === request)
        setReportStatus({ kind: "error", message: errorMessage(err) });
    }
  }
  useEffect(() => {
    void loadReports();
  }, []);
  return (
    <section>
      <p className="notice">
        Authenticated opens record an account opening a version. They do not
        prove reading. No recorded open does not prove a student has not read
        it. Signed-out views are not attributed to students.
      </p>
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      {listStatus.kind === "loading" && (
        <p role="status">Loading published versions…</p>
      )}
      {listStatus.kind === "error" && (
        <LoadError
          message={listStatus.message}
          retry={() => void loadReports()}
        />
      )}
      {listStatus.kind === "ready" && (
        <label className="field">
          Published version
          <select
            ref={versionSelect}
            disabled={busy}
            value={selected?.revision_id ?? 0}
            onChange={(event) => {
              const id = Number(event.target.value);
              setPerson(null);
              setAction(null);
              setMessage("");
              setSelected(
                reports.find((report) => report.revision_id === id) ?? null,
              );
              void loadVersion(id);
            }}
          >
            <option value={0}>Choose a published version</option>
            {reports.map((r) => (
              <option key={r.revision_id} value={r.revision_id}>
                {r.title} · Version {r.number}
              </option>
            ))}
          </select>
        </label>
      )}
      {listStatus.kind === "ready" && !reports.length && (
        <p className="empty">
          No published versions within your reporting permissions.
        </p>
      )}
      {reportStatus.kind === "loading" && (
        <p role="status">Loading this version’s report…</p>
      )}
      {selected && reportStatus.kind === "error" && (
        <LoadError
          message={reportStatus.message}
          retry={() => {
            versionSelect.current?.focus();
            void loadVersion(selected.revision_id);
          }}
        />
      )}
      {selected && detail && (
        <>
          <div className="academic-stats">
            <div className="panel">
              <strong>{detail.recipients.length}</strong>
              <span>Snapshot recipients</span>
            </div>
            <div className="panel">
              <strong>
                {detail.recipients.filter((r) => r.opened_at).length}
              </strong>
              <span>Named recipient opens</span>
            </div>
            <div className="panel">
              <strong>
                {selected.acknowledgement
                  ? detail.recipients.filter(
                      (r) => !r.acknowledged_at && !r.exempt_reason,
                    ).length
                  : 0}
              </strong>
              <span>
                {selected.acknowledgement
                  ? "Pending acknowledgements"
                  : "No acknowledgement required"}
              </span>
            </div>
          </div>
          <GuestViewReport
            data={detail.guest_views}
            revision={selected.revision_id}
            canExport={selected.can_export}
          />
          {selected.can_export && (
            <a
              className="button"
              href={`/api/export/content/${selected.revision_id}`}
            >
              Export this version
            </a>
          )}
          <label className="field">
            Find recipient
            <input
              aria-label="Find recipient"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Name or username"
            />
          </label>
          <div
            className="panel table-wrap"
            role="region"
            aria-label="Version recipients"
            tabIndex={0}
          >
            <table>
              <thead>
                <tr>
                  <th>Recipient</th>
                  <th>Recorded open</th>
                  <th>Acknowledgement</th>
                  <th>Obligation</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {detail.recipients
                  .filter((r) =>
                    (
                      r.user__username +
                      " " +
                      r.user__first_name +
                      " " +
                      r.user__last_name
                    )
                      .toLowerCase()
                      .includes(query.toLowerCase()),
                  )
                  .map((r) => (
                    <tr key={r.id}>
                      <td>
                        <strong>
                          {[r.user__first_name, r.user__last_name]
                            .filter(Boolean)
                            .join(" ") || r.user__username}
                        </strong>
                        <small>
                          {r.user__username} ·{" "}
                          {r.batch__period__name ?? "Snapshot"} · Year{" "}
                          {r.batch__year__number ?? "?"} ·{" "}
                          {r.batch__name ?? "Unspecified batch"}
                        </small>
                      </td>
                      <td>
                        {r.opened_at
                          ? new Date(r.opened_at).toLocaleString()
                          : "No recorded open"}
                      </td>
                      <td>
                        {r.acknowledged_at
                          ? new Date(r.acknowledged_at).toLocaleString()
                          : "Not recorded"}
                      </td>
                      <td>
                        {r.exempt_reason
                          ? `Exempt: ${r.exempt_reason}`
                          : selected.acknowledgement
                            ? "Required"
                            : "Not required"}
                      </td>
                      <td>
                        <button
                          className="text-button"
                          onClick={async () => {
                            try {
                              setPerson(
                                await api(
                                  `management/people/${r.user_id}`,
                                  personalSchema,
                                ),
                              );
                              setPersonName(r.user__username);
                            } catch (e) {
                              setMessage(errorMessage(e));
                            }
                          }}
                        >
                          Student report
                        </button>
                        {selected.acknowledgement && !r.acknowledged_at && (
                          <button
                            className="button compact"
                            disabled={busy}
                            onClick={() => {
                              setAction({ id: r.id, exempt: !r.exempt_reason });
                              setReason("");
                            }}
                          >
                            {r.exempt_reason
                              ? "Restore requirement"
                              : "Exempt recipient"}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
          {action && (
            <form
              className="panel editor section-spaced"
              onSubmit={async (e) => {
                e.preventDefault();
                setBusy(true);
                try {
                  await api("recipient-exemption", okSchema, {
                    recipient_id: action.id,
                    exempt: action.exempt,
                    reason,
                  });
                  setAction(null);
                  setPerson(null);
                  await loadVersion(selected.revision_id);
                  setMessage(
                    "Recipient requirement updated. The audience snapshot and acknowledgement history are retained.",
                  );
                } catch (e) {
                  setMessage(errorMessage(e));
                } finally {
                  setBusy(false);
                }
              }}
            >
              <h3>
                {action.exempt
                  ? "Exempt this recipient"
                  : "Restore this requirement"}
              </h3>
              <label className="field">
                Reason
                <input
                  aria-label="Exemption reason"
                  required
                  maxLength={500}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                />
              </label>
              <button
                disabled={busy || !reason.trim()}
                className="button primary"
              >
                Confirm requirement change
              </button>
              <button
                type="button"
                className="button"
                onClick={() => setAction(null)}
              >
                Cancel
              </button>
            </form>
          )}
        </>
      )}
      {person && (
        <div
          className="panel table-wrap section-spaced"
          role="region"
          aria-label="Student report"
          tabIndex={0}
        >
          <h3>Student report: {personName}</h3>
          <p>Only versions within your reporting permissions are included.</p>
          <table>
            <thead>
              <tr>
                <th>Version</th>
                <th>Recorded open</th>
                <th>Acknowledgement</th>
                <th>Exemption</th>
              </tr>
            </thead>
            <tbody>
              {person.map((r) => (
                <tr key={r.id}>
                  <td>
                    {r.title} · {r.number}
                  </td>
                  <td>
                    {r.opened_at
                      ? new Date(r.opened_at).toLocaleString()
                      : "No recorded open"}
                  </td>
                  <td>
                    {r.acknowledged_at
                      ? new Date(r.acknowledged_at).toLocaleString()
                      : "Not recorded"}
                  </td>
                  <td>{r.exempt_reason || "None"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
function Deliveries({
  data,
  refresh,
}: {
  data: Management;
  refresh: () => Promise<void>;
}) {
  const [filter, setFilter] = useState("failed");
  const [id, setId] = useState(0);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  return (
    <section>
      <p className="notice">
        Transport acceptance does not prove inbox arrival or reading. Retrying
        queues a delivery; a configured worker must process it.
      </p>
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      <label className="field">
        Delivery status
        <select value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="failed">Failed</option>
          <option value="retry">Queued for retry</option>
          <option value="queued">Queued</option>
          <option value="sent">Accepted by transport</option>
          <option value="skipped">Skipped reminders</option>
          <option value="all">All</option>
        </select>
      </label>
      <div
        className="panel table-wrap"
        role="region"
        aria-label="Email delivery"
        tabIndex={0}
      >
        <table>
          <thead>
            <tr>
              <th>Update</th>
              <th>Recipient</th>
              <th>Status</th>
              <th>Attempts</th>
              <th>Diagnostic</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {data.deliveries
              .filter((d) => filter === "all" || d.status === filter)
              .map((d) => (
                <tr key={d.id}>
                  <td>
                    {d.title}
                    <small>
                      Version {d.version} · {d.reason}
                    </small>
                  </td>
                  <td>
                    {d.recipient}
                    <small>{d.username}</small>
                  </td>
                  <td>
                    {d.status}
                    <small>
                      {d.status === "retry"
                        ? `Due ${new Date(d.next_attempt).toLocaleString()}`
                        : ""}
                    </small>
                  </td>
                  <td>{d.attempts}</td>
                  <td>{d.error || "No recorded error"}</td>
                  <td>
                    {d.status === "failed" && (
                      <button
                        className="button compact"
                        onClick={() => {
                          setId(d.id);
                          setReason("");
                        }}
                      >
                        Retry delivery
                      </button>
                    )}
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
      {!data.deliveries.some(
        (d) => filter === "all" || d.status === filter,
      ) && (
        <p className="empty">No deliveries with this status in your scope.</p>
      )}
      {id > 0 && (
        <form
          className="panel editor section-spaced"
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            try {
              await api("notification-retry", okSchema, {
                outbox_id: id,
                reason,
              });
              setId(0);
              await refresh();
              setMessage(
                "Delivery queued for retry. This does not confirm delivery.",
              );
            } catch (e) {
              setMessage(errorMessage(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          <label className="field">
            Reason for retry
            <input
              required
              aria-label="Reason for retry"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              maxLength={500}
            />
          </label>
          <button disabled={busy || !reason.trim()} className="button primary">
            Confirm retry
          </button>
          <button className="button" type="button" onClick={() => setId(0)}>
            Cancel
          </button>
        </form>
      )}
    </section>
  );
}
function PollReports({ data }: { data: Management }) {
  const selectedRequest = useRef(0);
  const [poll, setPoll] = useState<Management["polls"][number] | null>(null);
  const [report, setReport] = useState<z.infer<typeof pollReportSchema> | null>(
    null,
  );
  const [filter, setFilter] = useState("all");
  const [message, setMessage] = useState("");
  return (
    <section>
      <p className="notice">
        Participation identifies who has voted. Anonymous-answer polls never
        expose a person's answer. Small-group aggregates remain suppressed.
      </p>
      {message && <p role="alert">{message}</p>}
      <label className="field">
        Poll report
        <select
          aria-label="Poll report"
          value={poll?.id ?? 0}
          onChange={async (e) => {
            const p = data.polls.find((p) => p.id === Number(e.target.value));
            setPoll(p ?? null);
            selectedRequest.current = p?.id ?? 0;
            setReport(null);
            if (p)
              try {
                const loaded = await api(
                  `reports/poll/${p.id}`,
                  pollReportSchema,
                );
                if (selectedRequest.current === p.id) setReport(loaded);
              } catch (err) {
                setMessage(errorMessage(err));
              }
          }}
        >
          <option value={0}>Choose a poll</option>
          {data.polls.map((p) => (
            <option key={p.id} value={p.id}>
              {p.title} ·{" "}
              {p.mode === "anonymous"
                ? "Anonymous answers"
                : "Identified answers"}
            </option>
          ))}
        </select>
      </label>
      {!data.polls.length && (
        <p className="empty">
          No polls within your participation-reporting permissions.
        </p>
      )}
      {poll && report && (
        <>
          <h3>{poll.title}</h3>
          {poll.can_export && (
            <a className="button" href={`/api/export/poll/${poll.id}`}>
              Export participation
            </a>
          )}
          <label className="field">
            Participation filter
            <select value={filter} onChange={(e) => setFilter(e.target.value)}>
              <option value="all">Everyone</option>
              <option value="voted">Voted</option>
              <option value="pending">Not yet voted</option>
            </select>
          </label>
          <div
            className="panel table-wrap"
            role="region"
            aria-label="Poll participation"
            tabIndex={0}
          >
            <table>
              <thead>
                <tr>
                  <th>Account</th>
                  <th>Participation</th>
                </tr>
              </thead>
              <tbody>
                {report.people
                  .filter(
                    (p) =>
                      filter === "all" ||
                      (filter === "voted" ? p.voted : !p.voted),
                  )
                  .map((p) => (
                    <tr key={p.id}>
                      <td>{p.username}</td>
                      <td>{p.voted ? "Voted" : "Not yet voted"}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
          {report.aggregate &&
            (report.aggregate.suppressed ? (
              <p className="notice">
                Results withheld to protect a small group.{" "}
                {report.aggregate.total} recorded participants.
              </p>
            ) : (
              <div className="panel editor">
                <h3>Aggregate answers</h3>
                {report.aggregate.counts.map((n, i) => (
                  <p key={i}>
                    {poll.options[i]}: {n}
                  </p>
                ))}
              </div>
            ))}
          {report.mode === "identified" && report.answers && (
            <div
              className="panel table-wrap section-spaced"
              role="region"
              aria-label="Identified answers"
              tabIndex={0}
            >
              <h3>Identified answers</h3>
              <table>
                <thead>
                  <tr>
                    <th>Account</th>
                    <th>Answer</th>
                  </tr>
                </thead>
                <tbody>
                  {report.answers.map((a) => (
                    <tr key={a.participation__user__username}>
                      <td>{a.participation__user__username}</td>
                      <td>{poll.options[a.choice]}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {!report.aggregate && (
            <p>
              You have participation access. Answer-reporting permission is
              required for results.
            </p>
          )}
        </>
      )}
    </section>
  );
}

function GuestViewReport({
  data,
  revision,
  canExport,
}: {
  data: z.infer<typeof contentReportSchema>["guest_views"];
  revision: number;
  canExport: boolean;
}) {
  const max = Math.max(1, ...data.daily.map((d) => d.views));
  return (
    <section className="panel guest-analytics section-spaced">
      <div className="guest-analytics-heading">
        <div>
          <div className="eyebrow">SIGNED-OUT READING</div>
          <h3>{data.total.toLocaleString()} recorded detail views</h3>
        </div>
        <span className="badge purple">
          {data.enabled ? "Counting enabled" : "Counting disabled"}
        </span>
      </div>
      <p>
        These are unattributed views, not unique people or student reads.
        Repeated page loads and bots can increase them. Privacy settings,
        blocked requests and failed requests can reduce them. Earlier reading is
        not backfilled.
      </p>
      <p className="fine-print">
        No visitor identity, IP, fingerprint or per-view timestamp is stored in
        this counter. The browser counts a version once per page load; reloading
        can count it again. Do Not Track and Global Privacy Control requests are
        excluded.
      </p>
      <h4>Last 30 days · UTC</h4>
      <div
        className="guest-view-chart"
        role="img"
        aria-label={`Signed-out detail views over the last 30 UTC days. ${data.daily.reduce((sum, d) => sum + d.views, 0)} recorded views. Exact daily values are available below.`}
      >
        {data.daily.map((d) => (
          <div
            key={d.day}
            title={`${d.day}: ${d.views}`}
            className={d.views ? "has-views" : ""}
            style={{ height: `${Math.max(3, (d.views / max) * 100)}%` }}
          />
        ))}
      </div>
      <details className="guest-view-details">
        <summary>Daily signed-out views</summary>
        <div
          className="table-wrap"
          role="region"
          aria-label="Daily signed-out views"
          tabIndex={0}
        >
          <table>
            <thead>
              <tr>
                <th>UTC date</th>
                <th>Detail views</th>
              </tr>
            </thead>
            <tbody>
              {data.daily.map((d) => (
                <tr key={d.day}>
                  <td>{d.day}</td>
                  <td>{d.views}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      {data.first_day && (
        <p className="fine-print">
          First recorded day for this version: {data.first_day} UTC.
        </p>
      )}
      {canExport && (
        <a className="button" href={`/api/export/views/${revision}`}>
          Export signed-out views
        </a>
      )}
    </section>
  );
}
