"use client";
import { useEffect, useState } from "react";
import { z } from "zod";
import {
  Plus,
  Save,
  Send,
  Check,
  FileText,
  ShieldCheck,
  Users,
  Download,
  ExternalLink,
} from "lucide-react";
import {
  api,
  contentAllowed,
  okSchema,
  postSchema,
  formSchema,
  upload,
  type Session,
  type PortalForm,
  dateLabel,
} from "../lib/api";

function errorText(e: unknown) {
  return e instanceof Error ? e.message : "The request failed.";
}
export function Workspace({
  session,
  changed,
  build,
}: {
  session: Session;
  changed: () => void;
  build: (form?: PortalForm) => void;
}) {
  const schema = z.object({
    drafts: z.array(postSchema),
    forms: z.array(formSchema),
  });
  const [workspace, setWorkspace] = useState<z.infer<typeof schema>>({
    drafts: [],
    forms: [],
  });
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [summary, setSummary] = useState("");
  const [kind, setKind] = useState(
    ["general", "subject", "exam", "policy", "timetable"].find((kind) =>
      session.areas.some((a) => contentAllowed(a, "write", kind)),
    ) ?? "general",
  );
  const [area, setArea] = useState(
    session.areas.find((a) => contentAllowed(a, "write"))?.id ?? 0,
  );
  const [mandatory, setMandatory] = useState(false);
  const [reason, setReason] = useState("");
  const [ack, setAck] = useState(false);
  const [effective, setEffective] = useState("");
  const [links, setLinks] = useState("");
  const [itemId, setItemId] = useState("");
  const [message, setMessage] = useState("");
  async function refresh() {
    setWorkspace(await api("workspace", schema));
  }
  useEffect(() => {
    void refresh().catch((e) => setMessage(errorText(e)));
  }, []);
  async function transition(id: number, action: string) {
    try {
      await api(`revisions/${id}/${action}`, okSchema, {});
      setMessage("Revision updated.");
      await refresh();
      changed();
    } catch (e) {
      setMessage(errorText(e));
    }
  }
  return (
    <section>
      <div className="section-heading">
        <div>
          <div className="eyebrow">PUBLISHING WORKSPACE</div>
          <h1>Clear communication starts here.</h1>
          <p className="muted">
            Draft, review, and publish updates for the right audience.
          </p>
        </div>
        <button className="button primary" onClick={() => setOpen((v) => !v)}>
          <Plus size={17} />
          New update
        </button>
      </div>
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      {open && (
        <form
          className="panel editor"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              const result = await api(
                "posts",
                z.object({ id: z.number(), revision_id: z.number() }),
                {
                  title,
                  body,
                  summary,
                  kind,
                  area_id: area,
                  mandatory,
                  mandatory_reason: reason,
                  acknowledgement: ack,
                  effective_at: effective
                    ? new Date(effective).toISOString()
                    : new Date().toISOString(),
                  links: links.split("\n").filter(Boolean),
                  ...(itemId ? { item_id: Number(itemId) } : {}),
                },
              );
              setMessage(`Draft revision ${result.revision_id} saved.`);
              setOpen(false);
              await refresh();
            } catch (e) {
              setMessage(errorText(e));
            }
          }}
        >
          <div className="two-columns">
            <label className="field">
              Content type
              <select value={kind} onChange={(e) => setKind(e.target.value)}>
                {["general", "subject", "exam", "policy", "timetable"]
                  .filter((kind) =>
                    session.areas.some((a) => contentAllowed(a, "write", kind)),
                  )
                  .map((v) => (
                    <option key={v}>{v}</option>
                  ))}
              </select>
            </label>
            <label className="field">
              Audience & area
              <select
                value={area}
                onChange={(e) => setArea(Number(e.target.value))}
              >
                {session.areas
                  .filter((a) => contentAllowed(a, "write"))
                  .map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name} · {a.scope}
                    </option>
                  ))}
              </select>
            </label>
          </div>
          <label className="field">
            Title
            <input
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              maxLength={200}
            />
          </label>
          <label className="field">
            Message
            <textarea
              required
              className="body-editor"
              value={body}
              onChange={(e) => setBody(e.target.value)}
            />
          </label>
          <label className="field">
            Change summary
            <input
              required
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
              maxLength={500}
            />
          </label>
          <div className="two-columns">
            <label className="field">
              Existing post ID, for a new version
              <input
                type="number"
                value={itemId}
                onChange={(e) => setItemId(e.target.value)}
              />
            </label>
            <label className="field">
              Effective at, leave blank for now
              <input
                type="datetime-local"
                value={effective}
                onChange={(e) => setEffective(e.target.value)}
                onInput={(e) => setEffective(e.currentTarget.value)}
              />
            </label>
          </div>
          <label className="field">
            Links, one per line
            <textarea
              value={links}
              onChange={(e) => setLinks(e.target.value)}
            />
          </label>
          <label className="choice">
            <input
              type="checkbox"
              checked={ack}
              onChange={(e) => setAck(e.target.checked)}
            />
            Request an acknowledgement
          </label>
          <label className="choice">
            <input
              type="checkbox"
              checked={mandatory}
              onChange={(e) => setMandatory(e.target.checked)}
            />
            Mandatory notification
          </label>
          {mandatory && (
            <label className="field">
              Mandatory override reason
              <input
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
          )}
          <button className="button primary">
            <Save size={16} />
            Save draft
          </button>
        </form>
      )}
      <h2 className="section-title">Unpublished revisions</h2>
      <div className="stack">
        {workspace.drafts.map((r) => (
          <div className="panel draft-row" key={r.revision_id}>
            <div>
              <span className="badge purple">{r.state}</span>
              <h3>{r.title}</h3>
              <p className="muted small">
                Post {r.id} · Version {r.number} · {r.audience} · {r.author}
              </p>
            </div>
            <div className="draft-actions">
              {r.state === "draft" && r.kind === "policy" && (
                <button
                  className="button"
                  onClick={() => void transition(r.revision_id, "review")}
                >
                  Send for review
                </button>
              )}
              {r.state === "review" && (
                <button
                  className="button"
                  onClick={() => void transition(r.revision_id, "approve")}
                >
                  Approve exact revision
                </button>
              )}
              {(r.state === "approved" || r.kind !== "policy") && (
                <button
                  className="button primary"
                  onClick={() => void transition(r.revision_id, "publish")}
                >
                  <Send size={16} />
                  Publish
                </button>
              )}
              {r.state === "draft" && (
                <label className="button file-button">
                  Attach file
                  <input
                    type="file"
                    accept=".pdf,.png,.jpg,.jpeg,.docx,.xlsx"
                    onChange={async (e) => {
                      const f = e.target.files?.[0];
                      if (f)
                        try {
                          const result = await upload(
                            `revisions/${r.revision_id}/upload`,
                            f,
                          );
                          setMessage(
                            `Attachment stored: ${result.scan}. Unscanned files cannot be published.`,
                          );
                        } catch (e) {
                          setMessage(errorText(e));
                        }
                    }}
                  />
                </label>
              )}
            </div>
          </div>
        ))}
        {!workspace.drafts.length && (
          <div className="panel empty">
            <Check />
            <h3>No drafts waiting</h3>
            <p>Create an update when you have something to share.</p>
          </div>
        )}
      </div>
      <div className="section-heading section-spaced">
        <div>
          <h2>Form versions</h2>
          <p className="muted small">
            Save drafts in the form studio, then publish them here.
          </p>
        </div>
        <button className="button" onClick={() => build()}>
          <Plus size={16} />
          New form
        </button>
      </div>
      <div className="stack">
        {workspace.forms.map((f) => (
          <div className="panel draft-row" key={f.version_id}>
            <div>
              <span className="badge purple">
                {f.published ? "Published" : "Draft"}
              </span>
              <h3>{f.title}</h3>
              <p className="muted small">
                Version {f.number} · {f.audience} · Closes{" "}
                {dateLabel(f.deadline)}
              </p>
            </div>
            <div className="draft-actions">
              <button className="button" onClick={() => build(f)}>
                Create next version
              </button>
              {!f.published && (
                <button
                  className="button primary"
                  onClick={async () => {
                    try {
                      await api(`forms/${f.version_id}/publish`, okSchema, {});
                      await refresh();
                      changed();
                      setMessage("Form published.");
                    } catch (e) {
                      setMessage(errorText(e));
                    }
                  }}
                >
                  Publish
                </button>
              )}
              {f.published && (
                <a className="button" href={`/api/export/form/${f.version_id}`}>
                  <Download size={16} />
                  Responses
                </a>
              )}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
export function Preferences({ session }: { session: Session }) {
  const schema = z.array(
    z.object({
      category_id: z.number(),
      inbox: z.boolean(),
      email: z.boolean(),
    }),
  );
  const [preferences, setPreferences] = useState<z.infer<typeof schema>>([]);
  const [message, setMessage] = useState("");
  useEffect(() => {
    void api("preferences", schema)
      .then(setPreferences)
      .catch((e) => setMessage(errorText(e)));
  }, []);
  async function update(id: number, key: "inbox" | "email", value: boolean) {
    const current = preferences.find((p) => p.category_id === id) ?? {
      category_id: id,
      inbox: true,
      email: true,
    };
    const next = { ...current, [key]: value };
    try {
      await api("preferences", okSchema, next);
      setPreferences((v) => [...v.filter((p) => p.category_id !== id), next]);
      setMessage("Preferences saved.");
    } catch (e) {
      setMessage(errorText(e));
    }
  }
  return (
    <section>
      <div className="page-heading">
        <div>
          <div className="eyebrow">MAKE IT YOURS</div>
          <h1>Choose what reaches you.</h1>
          <p>
            Optional updates follow your preferences. Required notifications
            always appear in your inbox.
          </p>
        </div>
      </div>
      <div className="panel">
        <div className="preference-row preference-header">
          <strong>Category</strong>
          <span>Inbox</span>
          <span>Email</span>
        </div>
        {session.categories.map((cat) => {
          const pref = preferences.find((p) => p.category_id === cat.id) ?? {
            inbox: true,
            email: true,
          };
          return (
            <div className="preference-row" key={cat.id}>
              <div>
                <strong>{cat.name}</strong>
                <small className="muted">
                  {cat.notification_rule === "forced"
                    ? "Required notifications override preferences"
                    : "Your optional notification preferences"}
                </small>
              </div>
              <input
                aria-label={`${cat.name} inbox`}
                type="checkbox"
                checked={pref.inbox}
                onChange={(e) => void update(cat.id, "inbox", e.target.checked)}
              />
              <input
                aria-label={`${cat.name} email`}
                type="checkbox"
                checked={pref.email}
                onChange={(e) => void update(cat.id, "email", e.target.checked)}
              />
            </div>
          );
        })}
      </div>
      <p className="notice">
        Email transport: {session.integrations.email}. Inbox settings do not
        affect public visibility.
      </p>
      {message && <p role="status">{message}</p>}
    </section>
  );
}
const roleDataSchema = z.object({
  roles: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      rank: z.number(),
      capabilities: z.array(z.string()),
      baseline: z.boolean(),
    }),
  ),
  capabilities: z.array(z.string()),
  scopes: z.array(z.object({ id: z.number(), name: z.string() })),
  users: z.array(
    z.object({
      id: z.number(),
      username: z.string(),
      first_name: z.string(),
      last_name: z.string(),
    }),
  ),
  assignments: z.array(
    z.object({
      id: z.number(),
      user_id: z.number(),
      role_id: z.number(),
      scope_id: z.number(),
      starts: z.string(),
      ends: z.string().nullable(),
    }),
  ),
});
export function AccessManager() {
  const [data, setData] = useState<z.infer<typeof roleDataSchema> | null>(null);
  const [name, setName] = useState("");
  const [rank, setRank] = useState(1);
  const [editingRole, setEditingRole] = useState<number | null>(null);
  const [capabilities, setCapabilities] = useState<string[]>([]);
  const [message, setMessage] = useState("");
  const [user, setUser] = useState(0);
  const [role, setRole] = useState(0);
  const [scope, setScope] = useState(1);
  const [inspectArea, setInspectArea] = useState("");
  const [inspection, setInspection] = useState("");
  async function refresh() {
    setData(await api("roles", roleDataSchema));
  }
  useEffect(() => {
    void refresh().catch((e) => setMessage(errorText(e)));
  }, []);
  return (
    <section>
      <div className="page-heading">
        <div>
          <div className="eyebrow">PERMISSIONS, YOUR WAY</div>
          <h1>Responsibilities can change.</h1>
          <p>
            Create permission bundles and assign them to people within an
            academic scope.
          </p>
        </div>
      </div>
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      {data && (
        <>
          <div className="content-grid">
            {data.roles.map((r) => (
              <div className="panel role-card" key={r.id}>
                <ShieldCheck className="accent" />
                <button
                  className="button compact"
                  onClick={() => {
                    setEditingRole(r.id);
                    setName(r.name);
                    setRank(r.rank);
                    setCapabilities(r.capabilities);
                  }}
                >
                  Edit role
                </button>
                <h3>{r.name}</h3>
                <p className="muted">
                  {r.baseline
                    ? "Baseline signed-in role"
                    : `Delegation rank ${r.rank}`}
                </p>
                <div className="capability-list">
                  {r.capabilities.map((c) => (
                    <span key={c}>{c}</span>
                  ))}
                  {!r.capabilities.length && (
                    <span>No privileged permissions</span>
                  )}
                </div>
              </div>
            ))}
          </div>
          <div className="two-columns section-spaced">
            <form
              className="panel editor"
              onSubmit={async (e) => {
                e.preventDefault();
                try {
                  await api("roles", z.object({ id: z.number() }), {
                    ...(editingRole ? { id: editingRole } : {}),
                    name,
                    rank,
                    capabilities,
                    scope_id: 1,
                    reason: "Created through permission manager",
                  });
                  setEditingRole(null);
                  setName("");
                  setCapabilities([]);
                  await refresh();
                  setMessage("Role saved.");
                } catch (e) {
                  setMessage(errorText(e));
                }
              }}
            >
              <h2>{editingRole ? "Edit role" : "Create a role"}</h2>
              <label className="field">
                Name
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </label>
              <label className="field">
                Delegation rank
                <input
                  type="number"
                  min="1"
                  value={rank}
                  onChange={(e) => setRank(Number(e.target.value))}
                />
              </label>
              <div className="capability-picker">
                {data.capabilities.map((c) => (
                  <label className="choice" key={c}>
                    <input
                      type="checkbox"
                      checked={capabilities.includes(c)}
                      onChange={(e) =>
                        setCapabilities((v) =>
                          e.target.checked
                            ? [...v, c]
                            : v.filter((x) => x !== c),
                        )
                      }
                    />
                    {c}
                  </label>
                ))}
              </div>
              <button className="button primary">Save role</button>
            </form>
            <form
              className="panel editor"
              onSubmit={async (e) => {
                e.preventDefault();
                try {
                  await api("assignments", z.object({ id: z.number() }), {
                    user_id: user,
                    role_id: role,
                    scope_id: scope,
                    reason: "Assigned through permission manager",
                  });
                  await refresh();
                  setMessage("Scoped assignment saved.");
                } catch (e) {
                  setMessage(errorText(e));
                }
              }}
            >
              <h2>Assign responsibility</h2>
              <label className="field">
                Person
                <select
                  value={user}
                  onChange={(e) => setUser(Number(e.target.value))}
                >
                  <option value={0}>Choose a person</option>
                  {data.users.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.first_name} {u.last_name} ({u.username})
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                Role
                <select
                  value={role}
                  onChange={(e) => setRole(Number(e.target.value))}
                >
                  <option value={0}>Choose a role</option>
                  {data.roles
                    .filter((r) => !r.baseline)
                    .map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.name}
                      </option>
                    ))}
                </select>
              </label>
              <label className="field">
                Scope
                <select
                  value={scope}
                  onChange={(e) => setScope(Number(e.target.value))}
                >
                  {data.scopes.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </label>
              <button className="button primary">Assign role</button>
              <p className="muted small">
                Role order controls delegation. It does not break ties between
                content permission overwrites.
              </p>
            </form>
          </div>
          <div className="panel editor section-spaced">
            <h2>Effective permissions inspector</h2>
            <label className="field">
              Area ID
              <input
                type="number"
                value={inspectArea}
                onChange={(e) => setInspectArea(e.target.value)}
              />
            </label>
            <button
              className="button"
              onClick={async () => {
                try {
                  const result = await api(
                    `permissions?area=${inspectArea}${user ? "&user=" + user : ""}`,
                    z.object({
                      permissions: z.array(z.string()),
                      stages: z.array(z.unknown()),
                      bypass: z.boolean(),
                    }),
                  );
                  setInspection(JSON.stringify(result, null, 2));
                } catch (e) {
                  setMessage(errorText(e));
                }
              }}
            >
              Inspect selected person
            </button>
            {inspection && <pre>{inspection}</pre>}
          </div>
          <div className="panel table-wrap section-spaced">
            <h2>Active assignments</h2>
            <table>
              <thead>
                <tr>
                  <th>Person</th>
                  <th>Role</th>
                  <th>Scope</th>
                  <th>Starts</th>
                </tr>
              </thead>
              <tbody>
                {data.assignments.map((a) => (
                  <tr key={a.id}>
                    <td>
                      {data.users.find((u) => u.id === a.user_id)?.username}
                    </td>
                    <td>{data.roles.find((r) => r.id === a.role_id)?.name}</td>
                    <td>
                      {data.scopes.find((s) => s.id === a.scope_id)?.name}
                    </td>
                    <td>
                      {dateLabel(a.starts)}
                      <button
                        className="button compact"
                        onClick={async () => {
                          try {
                            await api("assignments/revoke", okSchema, {
                              id: a.id,
                              reason:
                                "Responsibility removed in permission manager",
                            });
                            await refresh();
                            setMessage(
                              "Assignment revoked. Permission resolution updated.",
                            );
                          } catch (e) {
                            setMessage(errorText(e));
                          }
                        }}
                      >
                        Revoke
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
export function RosterManager() {
  const schema = z.object({
    students: z.array(
      z.object({
        id: z.number(),
        name: z.string(),
        registration: z.string(),
        batch: z.string().nullable(),
      }),
    ),
    batches: z.array(z.object({ id: z.number(), name: z.string() })),
  });
  const [data, setData] = useState<z.infer<typeof schema> | null>(null);
  const [moves, setMoves] = useState<Record<string, number>>({});
  const [status, setStatus] = useState("active");
  const [preview, setPreview] = useState<{
    id: string;
    payload: {
      at: string;
      moves: {
        student_id: number;
        batch_id: number;
        batch_name: string;
        status: string;
      }[];
    };
    confirmed: boolean;
  } | null>(null);
  const [message, setMessage] = useState("");
  async function refresh() {
    setData(await api("roster", schema));
  }
  useEffect(() => {
    void refresh().catch((e) => setMessage(errorText(e)));
  }, []);
  return (
    <section>
      <div className="page-heading">
        <div>
          <div className="eyebrow">ACADEMIC CONTINUITY</div>
          <h1>New year. Same history.</h1>
          <p>
            Preview transfers and promotions before confirming. Earlier
            notification audiences stay intact.
          </p>
        </div>
      </div>
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      <div className="panel table-wrap">
        <table>
          <thead>
            <tr>
              <th>Student</th>
              <th>Current batch</th>
              <th>Move to</th>
            </tr>
          </thead>
          <tbody>
            {data?.students.map((s) => (
              <tr key={s.id}>
                <td>
                  <strong>{s.name}</strong>
                  <small>{s.registration}</small>
                </td>
                <td>{s.batch ?? "No membership"}</td>
                <td>
                  <select
                    aria-label={`New batch for ${s.name}`}
                    value={moves[s.id] ?? 0}
                    onChange={(e) => {
                      setMoves((v) => ({
                        ...v,
                        [s.id]: Number(e.target.value),
                      }));
                      setPreview(null);
                    }}
                  >
                    <option value={0}>Keep current batch</option>
                    {data.batches.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.name}
                      </option>
                    ))}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="panel editor section-spaced">
        <label className="field">
          Membership outcome
          <select
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              setPreview(null);
            }}
          >
            {["active", "repeat", "defer", "leave", "withdraw", "graduate"].map(
              (s) => (
                <option key={s}>{s}</option>
              ),
            )}
          </select>
        </label>
        <button
          className="button"
          onClick={async () => {
            try {
              const result = await api(
                "roster/preview",
                z.object({
                  id: z.string(),
                  payload: z.object({
                    at: z.string(),
                    moves: z.array(
                      z.object({
                        student_id: z.number(),
                        batch_id: z.number(),
                        batch_name: z.string(),
                        status: z.string(),
                      }),
                    ),
                  }),
                  confirmed: z.boolean(),
                }),
                {
                  operation_id: crypto.randomUUID(),
                  at: new Date().toISOString(),
                  moves: Object.entries(moves)
                    .filter(([, id]) => id > 0)
                    .map(([student_id, batch_id]) => ({
                      student_id: Number(student_id),
                      batch_id,
                      status,
                    })),
                },
              );
              setPreview(result);
            } catch (e) {
              setMessage(errorText(e));
            }
          }}
        >
          Preview changes
        </button>
        {preview && (
          <div className="notice">
            <h3>{preview.payload.moves.length} membership changes</h3>
            {preview.payload.moves.map((m) => (
              <p key={m.student_id}>
                Student {m.student_id} → {m.batch_name} · {m.status}
              </p>
            ))}
            <button
              className="button primary"
              disabled={preview.confirmed}
              onClick={async () => {
                try {
                  await api(
                    "roster/confirm",
                    z.object({ confirmed: z.boolean() }),
                    { operation_id: preview.id },
                  );
                  setPreview({ ...preview, confirmed: true });
                  await refresh();
                  setMessage(
                    "Roster changes confirmed. Historical memberships and recipients preserved.",
                  );
                } catch (e) {
                  setMessage(errorText(e));
                }
              }}
            >
              {preview.confirmed ? "Confirmed" : "Confirm these changes"}
            </button>
          </div>
        )}
      </div>
    </section>
  );
}
export function Reports() {
  const schema = z.array(
    z.object({
      revision_id: z.number(),
      title: z.string(),
      number: z.number(),
      recipients: z.number(),
      opened: z.number(),
      acknowledged: z.number(),
      pending: z.number(),
      failed_email: z.number(),
    }),
  );
  const [reports, setReports] = useState<z.infer<typeof schema>>([]);
  const [message, setMessage] = useState("");
  useEffect(() => {
    void api("reports", schema)
      .then(setReports)
      .catch((e) => setMessage(errorText(e)));
  }, []);
  return (
    <section>
      <div className="page-heading">
        <div>
          <div className="eyebrow">A CLEARER PICTURE</div>
          <h1>Reach, with context.</h1>
          <p>
            Authenticated opens, acknowledgements, and delivery attempts are
            different signals.
          </p>
        </div>
      </div>
      <p className="notice">
        An authenticated open records that an eligible account opened a version.
        It does not prove reading. Signed-out visitors cannot be attributed to a
        student.
      </p>
      {message && <p role="alert">{message}</p>}
      <div className="panel table-wrap">
        <table>
          <thead>
            <tr>
              <th>Update</th>
              <th>Recipients</th>
              <th>Opened</th>
              <th>Acknowledged</th>
              <th>Pending</th>
              <th>Email failures</th>
              <th>Export</th>
            </tr>
          </thead>
          <tbody>
            {reports.map((r) => (
              <tr key={r.revision_id}>
                <td>
                  <strong>{r.title}</strong>
                  <small>Version {r.number}</small>
                </td>
                <td>{r.recipients}</td>
                <td>{r.opened}</td>
                <td>{r.acknowledged}</td>
                <td>{r.pending}</td>
                <td>{r.failed_email}</td>
                <td>
                  <a
                    aria-label={`Export ${r.title}`}
                    href={`/api/export/content/${r.revision_id}`}
                  >
                    <Download size={18} />
                  </a>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
export function Meetings({ session }: { session: Session }) {
  const schema = z.array(
    z.object({
      id: z.number(),
      title: z.string(),
      starts: z.string(),
      status: z.string(),
      area_id: z.number(),
    }),
  );
  const [meetings, setMeetings] = useState<z.infer<typeof schema>>([]);
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const [starts, setStarts] = useState("");
  const [area, setArea] = useState(
    session.areas.find((a) => a.permissions.includes("meeting.create"))?.id ??
      0,
  );
  const [message, setMessage] = useState("");
  async function refresh() {
    setMeetings(await api("meetings", schema));
  }
  useEffect(() => {
    void refresh().catch((e) => setMessage(errorText(e)));
  }, []);
  return (
    <section>
      <div className="page-heading">
        <div>
          <div className="eyebrow">MEET WITH YOUR COLLEGE</div>
          <h1>The details here. The call on Meet.</h1>
          <p>
            Find meeting notices and join through your authenticated college
            account.
          </p>
        </div>
      </div>
      <p className="notice">
        Google Meet API attendance import is not configured. Linking a meeting
        does not track attendance.
      </p>
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      <div className="content-grid">
        {meetings.map((m) => (
          <div className="panel response-card" key={m.id}>
            <span className="badge green">{m.status}</span>
            <h3>{m.title}</h3>
            <p>{new Date(m.starts).toLocaleString()}</p>
            <button
              className="button primary"
              onClick={async () => {
                try {
                  const result = await api(
                    `meetings/${m.id}/join`,
                    z.object({ url: z.url() }),
                    {},
                  );
                  window.open(result.url, "_blank", "noopener,noreferrer");
                } catch (e) {
                  setMessage(errorText(e));
                }
              }}
            >
              <ExternalLink size={16} />
              Open Google Meet
            </button>
          </div>
        ))}
      </div>
      {session.areas.some((a) => a.permissions.includes("meeting.create")) && (
        <form
          className="panel editor section-spaced"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              await api("meetings", z.object({ id: z.number() }), {
                title,
                join_uri: url,
                starts: new Date(starts).toISOString(),
                area_id: area,
              });
              await refresh();
              setTitle("");
              setUrl("");
            } catch (e) {
              setMessage(errorText(e));
            }
          }}
        >
          <h2>Share a Meet link</h2>
          <label className="field">
            Title
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              required
            />
          </label>
          <label className="field">
            Google Meet link
            <input
              type="url"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              required
            />
          </label>
          <label className="field">
            Starts
            <input
              type="datetime-local"
              value={starts}
              onChange={(e) => setStarts(e.target.value)}
              onInput={(e) => setStarts(e.currentTarget.value)}
              required
            />
          </label>
          <label className="field">
            Audience
            <select
              value={area}
              onChange={(e) => setArea(Number(e.target.value))}
            >
              {session.areas
                .filter((a) => a.permissions.includes("meeting.create"))
                .map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name} · {a.scope}
                  </option>
                ))}
            </select>
          </label>
          <button className="button primary">Share meeting</button>
        </form>
      )}
    </section>
  );
}
