"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { z } from "zod";
import { api, capital, type Session } from "../lib/api";
import { errorMessage } from "../lib/academic";
import {
  deliveriesSchema,
  managementSchema,
  retriedSchema,
  type Delivery,
  type Management,
} from "../lib/management";
import {
  routeId,
  usePortalLocation,
  usePortalTab,
} from "../lib/portal-location";
import { LoadError, SectionTabs, PageHeading } from "./interaction";
import { ReasonDialog } from "./document-review";
import { ManagementControls } from "./management-controls";
import { FormsAndPolls } from "./reports/forms";
import { Overview } from "./reports/overview";
import { Posts } from "./reports/posts";
import { Student, Students } from "./reports/students";
import { moment, plural } from "../lib/reports";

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
        label: "Delivery",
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
  // A name in a form or poll opens that student, also for staff without the list of students.
  const { params } = usePortalLocation();
  const student =
    !content && tab === "students" ? routeId(params, "student") : null;
  return (
    <section className="reports">
      <PageHeading
        title="Reports & controls"
        help="See who has missed something and remind them, and manage the permissions you look after."
        actions={
          <button
            type="button"
            className="button"
            onClick={() => setGeneration((v) => v + 1)}
          >
            Refresh
          </button>
        }
      />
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
              canExport={(kind) =>
                session.areas.some((a) =>
                  a.permissions.some(
                    (p) =>
                      p === "content.export" ||
                      (kind
                        ? p === `content.${kind}.export`
                        : /^content\.\w+\.export$/.test(p)),
                  ),
                )
              }
            />
          ) : current === "forms" && student ? (
            <Student key={`${generation}-${student}`} id={student} onlyForms />
          ) : current === "forms" ? (
            <FormsAndPolls key={generation} />
          ) : current === "delivery" ? (
            <Deliveries key={generation} />
          ) : (
            <Controls key={generation} changed={changed} />
          )}
        </SectionTabs>
      )}
    </section>
  );
}

function Controls({ changed }: { changed: () => Promise<void> }) {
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
  return (
    <ManagementControls
      data={data}
      changed={async () => {
        await refresh();
        await changed();
      }}
    />
  );
}

const DELIVERY_STATUS: Record<string, string> = {
  failed: "Failed",
  retry: "Waiting to try again",
  queued: "Waiting to be sent",
  sent: "Sent",
  skipped: "Not sent",
};
function Deliveries() {
  const [filter, setFilter] = useState("failed");
  const [rows, setRows] = useState<Delivery[] | null>(null);
  const [more, setMore] = useState(false);
  const [failed, setFailed] = useState(0);
  const [error, setError] = useState("");
  const asked = useRef(0);
  const read = useCallback(
    async (after?: Delivery[]) => {
      const turn = ++asked.current;
      const query = new URLSearchParams(
        filter === "all" ? {} : { status: filter },
      );
      const last = after?.at(-1);
      if (last) query.set("before", String(last.id));
      const page = await api(
        `management/deliveries?${query}`,
        deliveriesSchema,
      );
      // Another status may have been chosen while this one was on its way.
      if (turn !== asked.current) return;
      setRows([...(after ?? []), ...page.rows]);
      setMore(page.more);
      setFailed(page.failed);
    },
    [filter],
  );
  const load = useCallback(() => {
    setError("");
    setRows(null);
    void read().catch((e) => setError(errorMessage(e)));
  }, [read]);
  useEffect(load, [load]);
  // One failed message to send again, or all of them.
  const [retrying, setRetrying] = useState<Delivery | "all" | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  return (
    <section>
      <p className="notice">
        “Sent” means that the mail or notification service accepted it. It does
        not prove that it arrived or was read.
      </p>
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      <label className="field delivery-filter">
        Delivery status
        <select value={filter} onChange={(e) => setFilter(e.target.value)}>
          {Object.entries(DELIVERY_STATUS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
          <option value="all">All</option>
        </select>
      </label>
      {filter === "failed" && failed > 1 && (
        <p>
          <button
            type="button"
            className="button"
            onClick={() => {
              setMessage("");
              setRetrying("all");
            }}
          >
            Retry all {failed.toLocaleString("en-IN")}
          </button>
        </p>
      )}
      <div
        className="table-wrap"
        role="region"
        aria-label="Emails and device notifications"
        tabIndex={0}
      >
        <table className="stacked-table">
          <thead>
            <tr>
              <th>Update</th>
              <th>Recipient</th>
              <th>Status</th>
              <th>Attempts</th>
              <th>Problem</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {(rows ?? []).map((d) => (
              <tr key={d.id}>
                <td>
                  {d.title}
                  <small>
                    {d.channel === "phone" ? "Device notification" : "Email"} ·
                    version {d.version} ·{" "}
                    {d.reason.startsWith("reminder:") ? "Reminder" : "Post"}
                  </small>
                </td>
                <td data-label="Recipient">
                  {d.recipient}
                  <small className="nowrap">{d.username}</small>
                </td>
                <td data-label="Status">
                  {DELIVERY_STATUS[d.status] ?? capital(d.status)}
                  {d.status === "retry" && (
                    <small>Due {moment(d.next_attempt)}</small>
                  )}
                </td>
                <td data-label="Attempts">{d.attempts}</td>
                <td data-label="Problem">
                  {d.error || "None recorded"}
                  {d.blocked && <small>{d.blocked}</small>}
                </td>
                <td>
                  {d.status === "failed" && !d.blocked && (
                    <button
                      type="button"
                      className="button"
                      onClick={() => {
                        setMessage("");
                        setRetrying(d);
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
      {error ? (
        <LoadError message={error} retry={load} />
      ) : !rows ? (
        <p role="status">Loading deliveries…</p>
      ) : (
        rows.length === 0 && (
          <p className="empty">No deliveries with this status in your scope.</p>
        )
      )}
      {rows && more && (
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            setMessage("");
            try {
              await read(rows);
            } catch (e) {
              setMessage(errorMessage(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          Show more
        </button>
      )}
      {retrying && (
        <ReasonDialog
          heading={
            retrying === "all"
              ? `Send all ${plural(failed, "failed message")} again?`
              : `Send this to ${retrying.recipient} again?`
          }
          body={
            retrying === "all"
              ? "Every failed email and device notification that can still go out is sent again."
              : `${retrying.channel === "phone" ? "Device notification" : "Email"} about “${retrying.title}”.`
          }
          required
          confirm="Send again"
          run={async (reason) => {
            const { count } = await api("notification-retry", retriedSchema, {
              ...(retrying === "all"
                ? { all: true }
                : { outbox_id: retrying.id }),
              reason,
            });
            setMessage(
              `${plural(count, "message")} waiting to be sent again. This does not mean that ${count === 1 ? "it has" : "they have"} arrived.`,
            );
            load();
          }}
          close={() => setRetrying(null)}
        />
      )}
    </section>
  );
}
