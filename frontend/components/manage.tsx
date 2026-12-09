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
  Menu,
  X,
} from "lucide-react";
import {
  api,
  announcementTopicSchema,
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
import { Dialog, LoadError, SectionTabs } from "./interaction";
import { UploadStatus } from "./uploads";
import {
  routeId,
  updatePortalLocation,
  updatePortalParams,
  usePortalLocation,
} from "../lib/portal-location";
import {
  workspaceLocation,
  workspacePath,
  workspaceTypes,
  type PublicationStatus,
  type WorkspaceType,
} from "../lib/content-navigation";
function errorText(e: unknown) {
  return e instanceof Error ? e.message : "The request failed.";
}
const publicationTabs = [
  { id: "drafts", label: "Unpublished" },
  { id: "published", label: "Published" },
] as const;

function workspaceType(kind: string): WorkspaceType {
  return workspaceTypes.find((item) => item.id === kind)?.id ?? "general";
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
  const kinds = ["general", "subject", "exam", "policy"];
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
  const { pathname, params } = usePortalLocation();
  const selection = workspaceLocation(pathname);
  const category =
    selection?.category ?? workspaceType(availableKinds[0] ?? "general");
  const publication = selection?.publication ?? "drafts";
  const composeMode = params.get("compose");
  const editId = routeId(params, "edit");
  const requestedArea = routeId(params, "area");
  const requestedKind = params.get("type");
  const draftId = routeId(params, "draft");
  const editingPost = editId
    ? workspace.published.find(
        (post) => post.id === editId && post.kind === category,
      )
    : undefined;
  const editorKey = editId
    ? `edit:${category}:${editId}`
    : composeMode
      ? `compose:${category}:${composeMode}`
      : "";
  const [loadedEditor, setLoadedEditor] = useState("");
  const [workspaceReady, setWorkspaceReady] = useState(false);
  const open = !!editorKey && editorKey === loadedEditor;
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [summary, setSummary] = useState("");
  const [kind, setKind] = useState("general");
  const [area, setArea] = useState(0);
  const revisions = workspace.drafts.filter((post) => post.kind === category);
  const published = workspace.published.filter(
    (post) => post.kind === category,
  );
  const forms = workspace.forms.filter(
    (form) => form.published === (publication === "published"),
  );
  const editorKinds = kind === "timetable" ? ["timetable"] : availableKinds;
  const [topics, setTopics] = useState<string[]>([]);
  const [availableTopics, setAvailableTopics] = useState(
    session.announcement_topics,
  );
  const [topicName, setTopicName] = useState("");
  const [topicError, setTopicError] = useState("");
  const [addingTopic, setAddingTopic] = useState(false);
  useEffect(
    () => setAvailableTopics(session.announcement_topics),
    [session.announcement_topics],
  );
  const [topicManagerOpen, setTopicManagerOpen] = useState(false);
  const [topicStatus, setTopicStatus] = useState("");
  const topicMenu = useRef<HTMLButtonElement>(null);
  const showTopicMenu =
    category === "general" && session.can_manage_announcement_topics;
  function closeTopicManager() {
    setTopicManagerOpen(false);
    requestAnimationFrame(() => topicMenu.current?.focus());
  }
  useEffect(() => {
    if (window.location.pathname === "/workspace") {
      const url = new URL(window.location.href);
      url.pathname = workspacePath(category, "drafts");
      updatePortalLocation(url, true);
    }
  }, [category]);

  function showWorkspace(
    nextCategory: WorkspaceType,
    nextPublication: PublicationStatus,
  ) {
    updatePortalLocation(workspacePath(nextCategory, nextPublication));
  }
  const [mandatory, setMandatory] = useState(false);
  const [reason, setReason] = useState("");
  const [ack, setAck] = useState(false);
  const [effective, setEffective] = useState("");
  const [links, setLinks] = useState("");
  const itemId = editingPost?.id ?? null;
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
  const canWrite = availableKinds.includes(category);
  const writableAreas = areasFor(kind);
  const editorKind =
    composeMode === "new" &&
    requestedKind &&
    availableKinds.includes(requestedKind)
      ? requestedKind
      : category;
  const initialAreas = areasFor(editorKind);
  const editorArea =
    editingPost?.area_id ??
    (initialAreas.some((item) => item.id === requestedArea)
      ? requestedArea
      : composeMode === "targeted"
        ? null
        : (initialAreas[0]?.id ?? null));
  const editorAllowed = Boolean(
    editorArea &&
    initialAreas.some((item) => item.id === editorArea) &&
    (editId
      ? editingPost
      : composeMode === "targeted"
        ? category === "subject" || category === "timetable"
        : composeMode === "new" && availableKinds.includes(editorKind)),
  );

  useEffect(() => {
    if (!editorKey) {
      setLoadedEditor("");
      return;
    }
    if (!editorAllowed || editorKey === loadedEditor) return;
    setKind(editorKind);
    setArea(editorArea ?? 0);
    setTitle(editingPost?.title ?? "");
    setBody(editingPost?.body ?? "");
    setTopics(editingPost?.topics.map((topic) => topic.id) ?? []);
    setLinks(editingPost?.links.join("\n") ?? "");
    setAck(editingPost?.acknowledgement ?? false);
    setMandatory(editingPost?.mandatory ?? false);
    setReason("");
    setSummary("");
    setEffective("");
    setDraftError("");
    setMessage("");
    setLoadedEditor(editorKey);
  }, [
    editorAllowed,
    editorArea,
    editingPost,
    editorKey,
    loadedEditor,
    editorKind,
  ]);

  function beginRevision(post: Detail) {
    updatePortalLocation(
      `${workspacePath(workspaceType(post.kind), "published")}?edit=${post.id}`,
    );
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  useEffect(() => {
    if (draftId)
      document
        .getElementById(`workspace-draft-${draftId}`)
        ?.scrollIntoView({ block: "nearest" });
  }, [draftId, workspace]);
  async function refresh() {
    setWorkspace(await api("workspace", schema));
    setWorkspaceReady(true);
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
      if (action === "publish" && draftId === id)
        updatePortalParams({ draft: null }, true);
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
        <div className="workspace-heading-actions">
          {(canWrite || open || category === "forms") && (
            <button
              ref={editorToggle}
              className="button primary"
              disabled={saving}
              onClick={() => {
                if (open)
                  updatePortalParams(
                    { compose: null, edit: null, type: null, area: null },
                    true,
                  );
                else if (category === "forms") build();
                else
                  updatePortalParams({
                    compose: "new",
                    draft: null,
                    type: null,
                    area: null,
                  });
              }}
            >
              <Plus size={17} />
              {open
                ? "Close editor"
                : category === "forms"
                  ? "New form"
                  : "New update"}
            </button>
          )}
          {showTopicMenu && (
            <button
              ref={topicMenu}
              type="button"
              className="button workspace-topic-menu"
              aria-label="Manage announcement topics"
              aria-haspopup="dialog"
              title="Manage announcement topics"
              onClick={() => {
                setTopicStatus("");
                setTopicError("");
                setTopicManagerOpen(true);
              }}
            >
              <Menu size={20} aria-hidden="true" />
            </button>
          )}
        </div>
      </div>
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      {loadError && (
        <LoadError message={loadError} retry={() => void reload()} />
      )}
      {showTopicMenu && topicManagerOpen && (
        <Dialog
          heading="workspace-topics-heading"
          onDismiss={closeTopicManager}
          dismissOnBackdrop
        >
          <button
            type="button"
            className="icon-button modal-close"
            aria-label="Close topic manager"
            onClick={closeTopicManager}
          >
            <X size={20} aria-hidden="true" />
          </button>
          <h2 id="workspace-topics-heading">Announcement topics</h2>
          <form
            className="editor"
            onSubmit={async (event) => {
              event.preventDefault();
              if (!topicName.trim() || addingTopic) return;
              setAddingTopic(true);
              setTopicError("");
              setTopicStatus("");
              try {
                const topic = await api(
                  "announcement-topics",
                  announcementTopicSchema,
                  { label: topicName.trim() },
                );
                setAvailableTopics((current) => [...current, topic]);
                setTopicName("");
                setTopicStatus(
                  `${topic.label} is now available in announcements.`,
                );
                changed();
              } catch (error) {
                setTopicError(errorText(error));
              } finally {
                setAddingTopic(false);
              }
            }}
          >
            <div
              className="topic-filters"
              aria-label="Existing announcement topics"
            >
              {availableTopics.map((topic) => (
                <span key={topic.id} className="badge">
                  {topic.label}
                </span>
              ))}
            </div>
            <label className="field">
              New topic name
              <input
                data-initial-focus
                value={topicName}
                onChange={(event) => setTopicName(event.target.value)}
                maxLength={60}
                required
              />
            </label>
            {topicStatus && (
              <p role="status" className="notice">
                {topicStatus}
              </p>
            )}
            {topicError && (
              <p role="alert" className="error">
                {topicError}
              </p>
            )}
            <button
              className="button primary"
              disabled={addingTopic || !topicName.trim()}
            >
              Add topic
            </button>
          </form>
        </Dialog>
      )}
      {editorKey && !open && workspaceReady && !editorAllowed && (
        <p className="notice" role="status">
          This editor is unavailable. Check your publishing permissions.
        </p>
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
                  topics: kind === "general" ? topics : [],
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
              updatePortalLocation(
                `${workspacePath(workspaceType(kind), "drafts")}?draft=${result.revision_id}`,
                true,
              );
              setMessage(
                kind === "policy"
                  ? "Policy draft saved. Use Attach file on the draft to add documents."
                  : `Draft revision ${result.revision_id} saved.`,
              );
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
                disabled={itemId !== null || kind === "timetable"}
                value={kind}
                onChange={(e) => {
                  const next = e.target.value;
                  setKind(next);
                  setArea(areasFor(next)[0]?.id ?? 0);
                  if (composeMode === "new")
                    updatePortalParams({ type: next, area: null }, true);
                }}
              >
                {editorKinds.map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
            </label>
            <Picker
              label="Audience & area"
              nodes={areaOptions(writableAreas)}
              selected={singleValue(area)}
              onChange={([id]) => {
                setArea(Number(id));
                if (composeMode === "new")
                  updatePortalParams({ area: id }, true);
              }}
              disabled={itemId !== null}
              placeholder={
                kind === "timetable" ? "Choose a batch" : "Choose an audience"
              }
            />
          </div>
          {kind === "general" && !!availableTopics.length && (
            <fieldset className="announcement-topic-fields">
              <legend>Announcement topics (optional)</legend>
              {availableTopics.map((topic) => (
                <label className="choice" key={topic.id}>
                  <input
                    type="checkbox"
                    checked={topics.includes(topic.id)}
                    onChange={(e) => {
                      const checked = e.target.checked;
                      setTopics((selected) =>
                        checked
                          ? [...selected, topic.id]
                          : selected.filter((id) => id !== topic.id),
                      );
                    }}
                  />
                  {topic.label}
                </label>
              ))}
            </fieldset>
          )}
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
      <SectionTabs
        label="Workspace categories"
        items={[...workspaceTypes]}
        selected={category}
        onSelect={(next) => {
          showWorkspace(next, publication);
          setTopicManagerOpen(false);
          setMessage("");
        }}
      >
        {category === "timetable" && (
          <p className="muted">
            To start a class card, choose a batch in Academic administration.
          </p>
        )}
        <SectionTabs
          label="Publication status"
          items={[...publicationTabs]}
          selected={publication}
          onSelect={(next) => showWorkspace(category, next)}
        >
          {category !== "forms" && publication === "published" && (
            <div className="stack">
              {!published.length && (
                <p className="empty">Nothing published in this category yet.</p>
              )}
              {published.map((post) => (
                <article className="panel draft-row" key={post.id}>
                  <div>
                    <span className="badge green">
                      Current · Version {post.number}
                    </span>
                    <h3>{post.title}</h3>
                    <p className="muted small">
                      {[
                        post.audience,
                        ...post.topics.map((topic) => topic.label),
                      ].join(" · ")}
                    </p>
                  </div>
                  <div className="draft-actions">
                    <a className="button" href={`/?post=${post.id}`}>
                      Read current version
                    </a>
                    {areasFor(post.kind).some(
                      (area) => area.id === post.area_id,
                    ) && (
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
          )}
          {category !== "forms" && publication === "drafts" && (
            <div className="stack">
              {revisions.map((r) => (
                <div
                  className="panel draft-row"
                  key={r.revision_id}
                  id={`workspace-draft-${r.revision_id}`}
                >
                  <div>
                    <span className="badge purple">{r.state}</span>
                    <h3>{r.title}</h3>
                    <p className="muted small">
                      Post {r.id} · Version {r.number} · {r.audience} ·{" "}
                      {r.author}
                    </p>
                  </div>
                  <div className="revision-preview">
                    <button
                      type="button"
                      className="text-button"
                      aria-expanded={draftId === r.revision_id}
                      onClick={() =>
                        updatePortalParams({
                          draft:
                            draftId === r.revision_id
                              ? null
                              : String(r.revision_id),
                        })
                      }
                    >
                      {draftId === r.revision_id
                        ? "Hide revision"
                        : "Read this revision"}
                    </button>
                    {draftId === r.revision_id && (
                      <div>
                        <p className="muted small">
                          Change summary: {r.summary}
                        </p>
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
                            removable={
                              r.state === "draft" && allowed(r, "write")
                            }
                            changed={refresh}
                          />
                        ))}
                      </div>
                    )}
                  </div>
                  <div className="draft-actions">
                    {r.state === "draft" &&
                      r.kind === "policy" &&
                      allowed(r, "review") && (
                        <button
                          className="button"
                          onClick={() =>
                            void transition(r.revision_id, "review")
                          }
                        >
                          Send for review
                        </button>
                      )}
                    {r.state === "review" &&
                      allowed(r, "approve") &&
                      r.author_id !== session.user?.id && (
                        <button
                          className="button"
                          onClick={() =>
                            void transition(r.revision_id, "approve")
                          }
                        >
                          Approve exact revision
                        </button>
                      )}
                    {(r.state === "approved" || r.kind !== "policy") &&
                      allowed(r, "publish") && (
                        <button
                          className="button primary"
                          onClick={() =>
                            void transition(r.revision_id, "publish")
                          }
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
              {!revisions.length && (
                <div className="panel empty">
                  <Check />
                  <h3>No drafts waiting</h3>
                </div>
              )}
            </div>
          )}
          {category === "forms" && (
            <div className="stack">
              {!forms.length && (
                <p className="empty">
                  No {publication === "published" ? "published" : "unpublished"}{" "}
                  forms yet.
                </p>
              )}
              {forms.map((f) => (
                <div
                  className="panel draft-row"
                  key={f.version_id}
                  id={`workspace-draft-${f.version_id}`}
                >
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
                            await api(
                              `forms/${f.version_id}/publish`,
                              okSchema,
                              {},
                            );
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
                      <a
                        className="button"
                        href={`/api/export/form/${f.version_id}`}
                      >
                        <Download size={16} />
                        Responses
                      </a>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </SectionTabs>
      </SectionTabs>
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
