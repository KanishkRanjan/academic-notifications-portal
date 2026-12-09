"use client";
import { useEffect, useRef, useState } from "react";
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
} from "lucide-react";
import {
  api,
  contentAllowed,
  okSchema,
  postSchema,
  workspaceSchema,
  type Detail,
  type Post,
  formSchema,
  upload,
  type Session,
  type PortalForm,
  dateLabel,
} from "../lib/api";

import { areaOptions, groupedOptions, Picker, singleValue } from "./picker";
import { LoadError } from "./interaction";
import { UploadStatus } from "./uploads";
import type { WorkspaceStart } from "../lib/academic";
function errorText(e: unknown) {
  return e instanceof Error ? e.message : "The request failed.";
}
export function Workspace({
  session,
  changed,
  build,
  initial = { type: "new" },
}: {
  session: Session;
  initial?: WorkspaceStart;
  changed: () => void;
  build: (form?: PortalForm) => void;
}) {
  const kinds = ["general", "subject", "exam", "policy", "timetable"];
  const areasFor = (kind: string) =>
    session.areas.filter(
      (area) =>
        contentAllowed(area, "write", kind) &&
        (kind !== "timetable" || area.batch_id !== null),
    );
  const availableKinds = kinds.filter((kind) => areasFor(kind).length > 0);
  const schema = workspaceSchema;
  const [workspace, setWorkspace] = useState<z.infer<typeof schema>>({
    drafts: [],
    published: [],
    forms: [],
  });
  const [open, setOpen] = useState(initial.type !== "new");
  const [title, setTitle] = useState(
    initial.type === "revision" ? initial.post.title : "",
  );
  const [body, setBody] = useState(
    initial.type === "revision" ? initial.post.body : "",
  );
  const [summary, setSummary] = useState("");
  const [kind, setKind] = useState(
    initial.type === "revision"
      ? initial.post.kind
      : initial.type === "targeted"
        ? initial.kind
        : (availableKinds[0] ?? "general"),
  );
  const [area, setArea] = useState(
    initial.type === "revision"
      ? initial.post.area_id
      : initial.type === "targeted"
        ? initial.areaId
        : kind === "timetable"
          ? 0
          : (areasFor(kind)[0]?.id ?? 0),
  );
  const [mandatory, setMandatory] = useState(
    initial.type === "revision" && initial.post.mandatory,
  );
  const [reason, setReason] = useState("");
  const [ack, setAck] = useState(
    initial.type === "revision" && initial.post.acknowledgement,
  );
  const [effective, setEffective] = useState("");
  const [links, setLinks] = useState(
    initial.type === "revision" ? initial.post.links.join("\n") : "",
  );
  const [itemId, setItemId] = useState<number | null>(
    initial.type === "revision" ? initial.post.id : null,
  );
  const [message, setMessage] = useState("");
  const [loadError, setLoadError] = useState("");
  const [draftError, setDraftError] = useState("");
  const [saving, setSaving] = useState(false);
  const editorTitle = useRef<HTMLInputElement>(null);
  const editorToggle = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (open) editorTitle.current?.focus();
  }, [open]);
  const allowed = (post: Post, action: string) =>
    session.areas.some(
      (a) => a.id === post.area_id && contentAllowed(a, action, post.kind),
    );
  const canWrite = availableKinds.length > 0;
  const writableAreas = areasFor(kind);
  function beginRevision(post: Detail) {
    setItemId(post.id);
    setTitle(post.title);
    setBody(post.body);
    setKind(post.kind);
    setArea(post.area_id);
    setLinks(post.links.join("\n"));
    setAck(post.acknowledgement);
    setMandatory(post.mandatory);
    setReason("");
    setSummary("");
    setEffective("");
    setOpen(true);
    setDraftError("");
    setMessage("");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
  function newUpdate() {
    setItemId(null);
    setTitle("");
    setBody("");
    setSummary("");
    setLinks("");
    setAck(false);
    setMandatory(false);
    setReason("");
    setEffective("");
    setOpen(true);
    setDraftError("");
    setMessage("");
  }
  async function refresh() {
    setWorkspace(await api("workspace", schema));
  }
  async function reload() {
    setLoadError("");
    try {
      await refresh();
    } catch (err) {
      setLoadError(errorText(err));
    }
  }
  useEffect(() => {
    void reload();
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
          <h1>Publishing workspace</h1>
          <p className="muted">
            Draft, review, and publish updates for the right audience.
          </p>
        </div>
        {canWrite && (
          <button
            ref={editorToggle}
            className="button primary"
            disabled={saving}
            onClick={() => (open ? setOpen(false) : newUpdate())}
          >
            <Plus size={17} />
            {open ? "Close editor" : "New update"}
          </button>
        )}
      </div>
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      {loadError && (
        <LoadError message={loadError} retry={() => void reload()} />
      )}
      {open && (
        <form
          className="panel editor"
          onSubmit={async (e) => {
            e.preventDefault();
            if (!area) {
              setDraftError("Choose an audience before saving.");
              return;
            }
            if (saving) return;
            setSaving(true);
            setDraftError("");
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
                  ...(itemId ? { item_id: itemId } : {}),
                },
              );
              setMessage(`Draft revision ${result.revision_id} saved.`);
              setOpen(false);
              void reload();
              requestAnimationFrame(() => editorToggle.current?.focus());
            } catch (e) {
              setDraftError(errorText(e));
            } finally {
              setSaving(false);
            }
          }}
        >
          <h2>{itemId ? "Create the next version" : "New update"}</h2>
          {itemId && (
            <p className="notice">
              The current published version stays in place until this revision
              is published and takes effect. Existing attachments stay with the
              previous version; attach new files to this draft when needed.
            </p>
          )}
          <div className="two-columns">
            <label className="field">
              Content type
              <select
                disabled={itemId !== null}
                value={kind}
                onChange={(e) => {
                  const next = e.target.value;
                  setKind(next);
                  setArea(
                    next === "timetable" ? 0 : (areasFor(next)[0]?.id ?? 0),
                  );
                }}
              >
                {availableKinds.map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
            </label>
            <Picker
              label="Audience & area"
              nodes={areaOptions(writableAreas)}
              selected={singleValue(area)}
              onChange={([id]) => setArea(Number(id))}
              disabled={itemId !== null}
              placeholder={
                kind === "timetable" ? "Choose a batch" : "Choose an audience"
              }
            />
          </div>
          <label className="field">
            Title
            <input
              required
              ref={editorTitle}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              maxLength={200}
            />
          </label>
          <label className="field">
            Message
            <textarea
              aria-label="Message"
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
          {draftError && (
            <p role="alert" className="error">
              {draftError}
            </p>
          )}
          <button
            className="button primary"
            disabled={saving || !writableAreas.some((a) => a.id === area)}
          >
            <Save size={16} />
            {saving ? "Saving draft…" : "Save draft"}
          </button>
        </form>
      )}
      <h2 className="section-title">Published updates</h2>
      <div className="stack">
        {workspace.published.map((post) => (
          <article className="panel draft-row" key={post.id}>
            <div>
              <span className="badge green">
                Current · Version {post.number}
              </span>
              <h3>{post.title}</h3>
              <p className="muted small">
                {post.kind} · {post.audience}
              </p>
            </div>
            <div className="draft-actions">
              <a className="button" href={`/?post=${post.id}`}>
                Read current version
              </a>
              {areasFor(post.kind).some((area) => area.id === post.area_id) && (
                <button
                  className="button"
                  aria-label={`Create new version of ${post.title}`}
                  onClick={() => beginRevision(post)}
                >
                  Create new version
                </button>
              )}
            </div>
          </article>
        ))}
      </div>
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
            <details className="revision-preview">
              <summary>Read this revision</summary>
              <p className="muted small">Change summary: {r.summary}</p>
              <div className="draft-body">{r.body}</div>
              {r.links.map((link) => (
                <a
                  className="attachment"
                  href={link}
                  target="_blank"
                  rel="noreferrer"
                  key={link}
                >
                  {link}
                </a>
              ))}
              {r.attachments.map((file) => (
                <UploadStatus
                  key={file.id}
                  id={file.id}
                  removable={r.state === "draft" && allowed(r, "write")}
                  changed={refresh}
                />
              ))}
            </details>
            <div className="draft-actions">
              {r.state === "draft" &&
                r.kind === "policy" &&
                allowed(r, "review") && (
                  <button
                    className="button"
                    onClick={() => void transition(r.revision_id, "review")}
                  >
                    Send for review
                  </button>
                )}
              {r.state === "review" &&
                allowed(r, "approve") &&
                r.author_id !== session.user?.id && (
                  <button
                    className="button"
                    onClick={() => void transition(r.revision_id, "approve")}
                  >
                    Approve exact revision
                  </button>
                )}
              {(r.state === "approved" || r.kind !== "policy") &&
                allowed(r, "publish") && (
                  <button
                    className="button primary"
                    onClick={() => void transition(r.revision_id, "publish")}
                  >
                    <Send size={16} />
                    Publish
                  </button>
                )}
              {r.state === "draft" && allowed(r, "write") && (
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
                            `Attachment stored: ${result.scan}. Use Refresh scan status after the scanner worker runs.`,
                          );
                          await refresh();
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
export function Preferences({
  session,
  changePassword,
}: {
  session: Session;
  changePassword: () => void;
}) {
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
      <button className="button new-button" onClick={changePassword}>
        Change password
      </button>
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
      google_required: z.boolean(),
    }),
  ),
  capabilities: z.array(z.string()),
  scopes: z.array(
    z.object({ id: z.number(), name: z.string(), path: z.array(z.string()) }),
  ),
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
  const [googleRequired, setGoogleRequired] = useState(false);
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
                    setGoogleRequired(r.google_required);
                    setCapabilities(r.capabilities);
                  }}
                >
                  Edit role
                </button>
                <h3>{r.name}</h3>
                <p className="muted">Delegation rank {r.rank}</p>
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
                    google_required: googleRequired,
                    capabilities,
                    scope_id: 1,
                    reason: "Created through permission manager",
                  });
                  setEditingRole(null);
                  setName("");
                  setCapabilities([]);
                  setGoogleRequired(false);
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
              <label className="choice">
                <input
                  type="checkbox"
                  checked={googleRequired}
                  onChange={(event) => setGoogleRequired(event.target.checked)}
                />
                Require Google sign-in for this role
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
              <Picker
                label="Person"
                nodes={groupedOptions(
                  data.users.map((user) => ({
                    id: user.id,
                    label: `${user.first_name} ${user.last_name} (${user.username})`,
                  })),
                )}
                selected={singleValue(user)}
                onChange={([id]) => setUser(Number(id))}
              />
              <Picker
                label="Role"
                nodes={groupedOptions(
                  data.roles.map((role) => ({ id: role.id, label: role.name })),
                )}
                selected={singleValue(role)}
                onChange={([id]) => setRole(Number(id))}
              />
              <Picker
                label="Scope"
                nodes={groupedOptions(
                  data.scopes.map((scope) => ({
                    id: scope.id,
                    label: scope.name,
                    path: scope.path,
                  })),
                )}
                selected={singleValue(scope)}
                onChange={([id]) => setScope(Number(id))}
              />
              <button
                className="button primary"
                disabled={!user || !role || !scope}
              >
                Assign role
              </button>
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
          <div
            className="panel table-wrap section-spaced"
            role="region"
            aria-label="Active assignments"
            tabIndex={0}
          >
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
