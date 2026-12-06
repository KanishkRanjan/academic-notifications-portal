"use client";
import { useEffect, useState } from "react";
import { z } from "zod";
import { ExternalLink, CalendarDays, RefreshCw } from "lucide-react";
import { api, areaLabel, okSchema, type Session } from "../lib/api";
import {
  googleStatusSchema,
  meetingsSchema,
  attendanceSchema,
} from "../lib/meetings";

type Mode = "link" | "create" | "associate";
const errorText = (error: unknown) =>
  error instanceof Error ? error.message : "The request failed.";

export function Meetings({ session }: { session: Session }) {
  const [meetings, setMeetings] = useState<z.infer<typeof meetingsSchema>>([]);
  const [connection, setConnection] = useState<z.infer<
    typeof googleStatusSchema
  > | null>(null);
  const [report, setReport] = useState<z.infer<typeof attendanceSchema> | null>(
    null,
  );
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [title, setTitle] = useState("");
  const [uri, setUri] = useState("");
  const [starts, setStarts] = useState("");
  const [mode, setMode] = useState<Mode>("link");
  const areas = session.areas.filter((a) =>
    a.permissions.includes("meeting.create"),
  );
  const [area, setArea] = useState(areas[0]?.id ?? 0);
  const [operation, setOperation] = useState("");
  async function refresh() {
    const [items, status] = await Promise.all([
      api("meetings", meetingsSchema),
      api("google/status", googleStatusSchema),
    ]);
    setMeetings(items);
    setConnection(status);
    if (status.connection_error) setMessage(status.connection_error);
    if (report)
      setReport(
        await api(
          `conferences/${report.conference_id}/attendance`,
          attendanceSchema,
        ),
      );
  }
  useEffect(() => {
    void refresh().catch((e) => setMessage(errorText(e)));
  }, []);
  async function action(work: () => Promise<void>) {
    setBusy(true);
    setMessage("");
    try {
      await work();
    } catch (e) {
      setMessage(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  async function connect(purpose: "identity" | "organizer") {
    const result = await api("google/connect", z.object({ url: z.url() }), {
      purpose,
    });
    window.location.assign(result.url);
  }
  async function queue(
    id: number,
    kind: "discover" | "import" | "associate",
    conference_id?: number,
    join_uri?: string,
  ) {
    await api(`meetings/${id}/jobs`, z.object({ id: z.string() }), {
      operation: crypto.randomUUID(),
      kind,
      ...(conference_id ? { conference_id } : {}),
      ...(join_uri ? { join_uri } : {}),
    });
    await refresh();
    setMessage(
      "Job queued. Refresh after the connector worker runs to see its result.",
    );
  }
  return (
    <section>
      <div className="page-heading">
        <div>
          <div className="eyebrow">MEET WITH YOUR COLLEGE</div>
          <h1>The details here. The call on Meet.</h1>
          <p>
            Private join links and attendance metadata. Google hosts every call.
          </p>
        </div>
        <button
          className="button"
          disabled={busy}
          onClick={() => void action(refresh)}
        >
          <RefreshCw size={16} />
          Refresh meetings
        </button>
      </div>
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      <div className="panel editor section-spaced">
        <div className="eyebrow">YOUR GOOGLE CONNECTION</div>
        <h2>Connect the account you use for college.</h2>
        {!connection ? (
          <p>Loading connection status…</p>
        ) : (
          <>
            <p>
              {connection.configured
                ? "Google API configuration is available. Connecting requires Google consent and the verified email recorded on your college account."
                : "Google API access is not configured. You can still share existing Meet links. Automatic creation and attendance import remain unavailable."}
            </p>
            <div className="meeting-actions">
              <span className="badge purple">
                {connection.identity_connected
                  ? "Identity verified"
                  : "Identity not connected"}
              </span>
              <span className="badge">
                {connection.organizer_connected
                  ? "Organizer connected"
                  : "Organizer not connected"}
              </span>
            </div>
            <div className="meeting-actions">
              {!connection.identity_connected && (
                <button
                  className="button"
                  disabled={busy || !connection.configured}
                  onClick={() => void action(() => connect("identity"))}
                >
                  Verify my Google identity
                </button>
              )}
              {connection.can_organize && (
                <button
                  className="button primary"
                  disabled={busy || !connection.configured}
                  onClick={() => void action(() => connect("organizer"))}
                >
                  {connection.organizer_connected
                    ? "Reconnect organizer"
                    : "Connect organizer"}
                </button>
              )}
              {connection.organizer_connected && (
                <button
                  className="button"
                  disabled={busy || !connection.configured}
                  onClick={() =>
                    void action(async () => {
                      await api("google/disconnect", okSchema, {});
                      await refresh();
                      setMessage(
                        "Organizer access revoked. Verified identity and imported records are retained.",
                      );
                    })
                  }
                >
                  Revoke organizer access
                </button>
              )}
            </div>
            <p className="fine-print">
              Verification links your Google identity for attendance matching.
              It does not sign you into this portal or grant a role. Display
              names never establish a match.
            </p>
          </>
        )}
      </div>
      {!meetings.length && (
        <div className="empty-state section-spaced">
          <CalendarDays />
          <h3>No meetings to show yet.</h3>
          <p>Meeting notices appear for your academic audience.</p>
        </div>
      )}
      <div className="content-grid section-spaced">
        {meetings.map((m) => (
          <article className="panel response-card" key={m.id}>
            <span className="badge purple">{m.status}</span>
            <h3>{m.title}</h3>
            <p>{new Date(m.starts).toLocaleString()}</p>
            {m.error && <p className="notice">{m.error}</p>}
            <div className="meeting-actions">
              <button
                className="button primary"
                disabled={busy || !m.joinable}
                onClick={() =>
                  void action(async () => {
                    const result = await api(
                      `meetings/${m.id}/join`,
                      z.object({ url: z.url() }),
                      {},
                    );
                    window.location.assign(result.url);
                  })
                }
              >
                <ExternalLink size={16} />
                Open Google Meet
              </button>
              {m.can_import && (
                <button
                  className="button"
                  disabled={busy}
                  onClick={() => void action(() => queue(m.id, "discover"))}
                >
                  Find conferences
                </button>
              )}
            </div>
            {m.can_associate && (
              <form
                className="section-spaced"
                onSubmit={(e) => {
                  e.preventDefault();
                  const data = new FormData(e.currentTarget);
                  const value = data.get("link");
                  if (typeof value === "string")
                    void action(() =>
                      queue(m.id, "associate", undefined, value),
                    );
                }}
              >
                <label className="field">
                  Associate an existing Google space
                  <input
                    name="link"
                    type="url"
                    placeholder="https://meet.google.com/abc-defg-hij"
                    required
                  />
                </label>
                <button className="button" disabled={busy}>
                  Verify and associate link
                </button>
                <p className="fine-print">
                  Use this to enable imports for a shared link or reconcile
                  uncertain creation. The organizer's Google account must have
                  access.
                </p>
              </form>
            )}
            {m.conferences.map((c) => (
              <div className="meeting-conference" key={c.id}>
                <strong>
                  {c.starts ? new Date(c.starts).toLocaleString() : c.resource}
                </strong>
                <p>
                  {c.status} ·{" "}
                  {c.ends
                    ? "Ended " + new Date(c.ends).toLocaleString()
                    : "Still active"}
                </p>
                <div className="meeting-actions">
                  {m.can_import && (
                    <button
                      className="button"
                      disabled={busy || !c.ends}
                      onClick={() =>
                        void action(() => queue(m.id, "import", c.id))
                      }
                    >
                      {c.imported_at
                        ? "Reimport this conference"
                        : "Import this conference"}
                    </button>
                  )}
                  {m.can_read && (
                    <button
                      className="button"
                      disabled={busy}
                      onClick={() =>
                        void action(async () =>
                          setReport(
                            await api(
                              `conferences/${c.id}/attendance`,
                              attendanceSchema,
                            ),
                          ),
                        )
                      }
                    >
                      View attendance report
                    </button>
                  )}
                </div>
              </div>
            ))}
            {!!m.jobs.length && (
              <details className="section-spaced">
                <summary>Connector jobs</summary>
                {m.jobs.map((j) => (
                  <p key={j.id}>
                    {j.kind} · {j.status} · {j.attempts} attempt(s)
                    {j.error ? " · " + j.error : ""}
                  </p>
                ))}
              </details>
            )}
          </article>
        ))}
      </div>
      {report && (
        <section
          className="panel editor section-spaced"
          aria-label="Conference attendance report"
        >
          <h2>Attendance for one conference</h2>
          <p>
            {report.resource} · {report.status}
          </p>
          <p className="notice">{report.explanation}</p>
          {!report.imported_at ? (
            <p>No completed import is available.</p>
          ) : (
            <>
              <p>
                Last imported {new Date(report.imported_at).toLocaleString()}.
                Totals merge overlapping devices and rejoins.
              </p>
              <div
                className="table-wrap"
                role="region"
                aria-label="Conference attendance"
                tabIndex={0}
              >
                <table>
                  <thead>
                    <tr>
                      <th>Participant</th>
                      <th>Identity</th>
                      <th>Connection duration</th>
                      <th>Sessions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.rows.map((r, i) => (
                      <tr key={r.user_id ?? `guest-${i}`}>
                        <td>{r.display_name}</td>
                        <td>
                          {r.user_id
                            ? `${r.portal_name} · verified${r.in_audience ? " · audience" : " · outside audience"}`
                            : "Unmatched participant"}
                        </td>
                        <td>
                          {Math.floor(r.seconds / 60)}m {r.seconds % 60}s
                        </td>
                        <td>{r.sessions}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <h3>Audience without a matched session</h3>
              <p className="fine-print">
                These accounts may have joined using an unlinked or anonymous
                identity.
              </p>
              {report.without_matched_session.map((u) => (
                <p key={u.user_id}>{u.name}</p>
              ))}
              {!report.without_matched_session.length && (
                <p>Every audience account has a matched session.</p>
              )}
            </>
          )}
        </section>
      )}
      {!!areas.length && (
        <form
          className="panel editor section-spaced"
          onSubmit={(e) => {
            e.preventDefault();
            void action(async () => {
              const id = operation || crypto.randomUUID();
              setOperation(id);
              await api("meetings", z.object({ id: z.number() }), {
                operation: id,
                title,
                starts: new Date(starts).toISOString(),
                area_id: area,
                mode,
                join_uri: mode === "create" ? "" : uri,
              });
              setOperation("");
              setTitle("");
              setUri("");
              await refresh();
              setMessage(
                mode === "link"
                  ? "Meeting shared with the selected audience."
                  : "Meeting saved and connector job queued. Refresh after the worker runs.",
              );
            });
          }}
        >
          <h2>Share a meeting</h2>
          <label className="field">
            Title
            <input
              required
              maxLength={200}
              value={title}
              onChange={(e) => {
                setTitle(e.target.value);
                setOperation("");
              }}
            />
          </label>
          <label className="field">
            Meeting source
            <select
              value={mode}
              onChange={(e) => {
                const value = e.target.value;
                if (
                  value === "link" ||
                  value === "create" ||
                  value === "associate"
                )
                  setMode(value);
                setOperation("");
              }}
            >
              <option value="link">Share an existing link</option>
              <option
                value="create"
                disabled={
                  !connection?.configured || !connection.organizer_connected
                }
              >
                Create a new Google space
              </option>
              {session.areas
                .find((a) => a.id === area)
                ?.permissions.includes("meeting.manage") && (
                <option
                  value="associate"
                  disabled={
                    !connection?.configured || !connection.organizer_connected
                  }
                >
                  Associate and verify an existing space
                </option>
              )}
            </select>
          </label>
          {mode !== "link" && (
            <p className="notice">
              This queues Google API work. It does not start a live call or
              create a Calendar invitation. Do not submit again while creation
              is running.
            </p>
          )}
          {mode !== "create" && (
            <label className="field">
              Google Meet link
              <input
                type="url"
                required
                value={uri}
                onChange={(e) => {
                  setUri(e.target.value);
                  setOperation("");
                }}
                placeholder="https://meet.google.com/abc-defg-hij"
              />
            </label>
          )}
          <label className="field">
            Starts
            <input
              type="datetime-local"
              required
              value={starts}
              onChange={(e) => {
                setStarts(e.target.value);
                setOperation("");
              }}
              onInput={(e) => {
                setStarts(e.currentTarget.value);
                setOperation("");
              }}
            />
          </label>
          <label className="field">
            Audience
            <select
              value={area}
              onChange={(e) => {
                setArea(Number(e.target.value));
                setMode("link");
                setOperation("");
              }}
            >
              {areas.map((a) => (
                <option key={a.id} value={a.id}>
                  {areaLabel(a)}
                </option>
              ))}
            </select>
          </label>
          <p className="fine-print">
            Current students in this audience are captured when you save. Later
            batch changes do not rewrite the meeting audience. Join links remain
            private, but Google admission controls must also protect the call.
          </p>
          <button className="button primary" disabled={busy}>
            Save meeting
          </button>
        </form>
      )}
    </section>
  );
}
