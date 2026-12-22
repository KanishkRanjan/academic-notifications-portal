"use client";
import { useEffect, useState } from "react";
import { z } from "zod";
import { api, okSchema, type Session } from "../lib/api";
import { errorMessage } from "../lib/academic";
import { managementSchema, type Management } from "../lib/management";
import { usePortalTab } from "../lib/portal-location";
import { LoadError, SectionTabs } from "./interaction";
import { ManagementControls } from "./management-controls";
import { FormsAndPolls } from "./reports/forms";
import { Overview } from "./reports/overview";
import { Posts } from "./reports/posts";
import { Students } from "./reports/students";

const tabs = z.enum([
  "overview",
  "posts",
  "students",
  "forms",
  "delivery",
  "controls",
]);
/** What one post, student, form or poll adds to the address; another tab starts without it. */
const DETAIL = ["notice", "edition", "show", "student", "form", "poll"];

export function Reports({
  session,
  changed,
}: {
  session: Session;
  changed: () => Promise<void>;
}) {
  const [generation, setGeneration] = useState(0);
  const [tab, setTab] = usePortalTab("tab", tabs.options, "overview");
  const can = (...wanted: string[]) =>
    session.areas.some((a) => a.permissions.some((p) => wanted.includes(p)));
  const content = session.areas.some((a) =>
    a.permissions.some(
      (p) => p === "content.reports" || /^content\.\w+\.reports$/.test(p),
    ),
  );
  const available = (
    [
      { id: "overview", label: "Needs attention", show: content },
      { id: "posts", label: "Posts", show: content },
      { id: "students", label: "Students", show: content },
      {
        id: "forms",
        label: "Forms & polls",
        show: can("form.responses", "poll.participation"),
      },
      {
        id: "delivery",
        label: "Email delivery",
        show: can("notification.retry"),
      },
      {
        id: "controls",
        label: "Rules & permissions",
        show: can("notification.rules.manage", "overwrites.manage"),
      },
    ] satisfies { id: z.infer<typeof tabs>; label: string; show: boolean }[]
  ).filter((item) => item.show);
  const current =
    available.find((item) => item.id === tab)?.id ?? available[0]?.id;
  return (
    <section className="reports">
      <div className="page-heading">
        <div>
          <h1>Reports and controls</h1>
          <p>
            See who has missed something and remind them, and manage the
            permissions you look after.
          </p>
        </div>
        <button
          type="button"
          className="button"
          onClick={() => setGeneration((v) => v + 1)}
        >
          Refresh
        </button>
      </div>
      {current && (
        <SectionTabs
          label="Reports & controls"
          items={available}
          selected={current}
          onSelect={(next) => setTab(next, DETAIL)}
        >
          {current === "overview" ? (
            <Overview key={generation} />
          ) : current === "posts" ? (
            <Posts key={generation} />
          ) : current === "students" ? (
            <Students
              key={generation}
              canExport={session.areas.some((a) =>
                a.permissions.some(
                  (p) =>
                    p === "content.export" || /^content\.\w+\.export$/.test(p),
                ),
              )}
            />
          ) : current === "forms" ? (
            <FormsAndPolls key={generation} />
          ) : (
            <Tools key={generation} tab={current} changed={changed} />
          )}
        </SectionTabs>
      )}
    </section>
  );
}

function Tools({
  tab,
  changed,
}: {
  tab: "delivery" | "controls";
  changed: () => Promise<void>;
}) {
  const [data, setData] = useState<Management | null>(null);
  const [error, setError] = useState("");
  async function refresh() {
    setData(await api("management", managementSchema));
  }
  async function load() {
    setError("");
    try {
      await refresh();
    } catch (err) {
      setError(errorMessage(err));
    }
  }
  useEffect(() => {
    void load();
  }, []);
  if (error) return <LoadError message={error} retry={() => void load()} />;
  if (!data) return <p role="status">Loading management tools…</p>;
  return tab === "delivery" ? (
    <Deliveries data={data} refresh={refresh} />
  ) : (
    <ManagementControls
      data={data}
      changed={async () => {
        await refresh();
        await changed();
      }}
    />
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
        className="table-wrap"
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
