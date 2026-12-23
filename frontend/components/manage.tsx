"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { z } from "zod";
import { Plus, Save, Send, Check, Download, Tags, X } from "lucide-react";
import {
  api,
  announcementTopicSchema,
  topicUsageSchema,
  type TopicUsage,
  contentAllowed,
  okSchema,
  workspaceSchema,
  type Detail,
  type Post,
  type PostIconName,
  upload,
  type Session,
  type PortalForm,
  dateLabel,
  capital,
} from "../lib/api";

import { useConnection } from "../lib/saved";
import { AudiencePicker } from "./audience-picker";
import { InstallBand } from "./install";
import { PhoneNotifications } from "./phone";
import type { AudienceKind } from "../lib/audiences";
import { PostBody } from "./post-body";
import { IconField, PostIcon, suggestIcon } from "./post-icon";
import {
  asking,
  askingProblem,
  asksAnything,
  fields,
  RequestEditor,
  RequestSummary,
} from "./post-requests";
import {
  Dialog,
  LoadError,
  SectionTabs,
  FileField,
  PageHeading,
} from "./interaction";
import { addTimetablePath, Timetables } from "./timetables";
import { UploadStatus } from "./uploads";
import {
  routeId,
  updatePortalLocation,
  updatePortalParams,
  usePortalLocation,
} from "../lib/portal-location";
import {
  supportsContentCategories,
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

const topicUsageLabels: Record<TopicUsage, string> = {
  announcements: "Announcements",
  policies: "Policies",
  both: "Both",
};

function TopicUsageOptions() {
  return topicUsageSchema.options.map((usage) => (
    <option value={usage} key={usage}>
      {topicUsageLabels[usage]}
    </option>
  ));
}

function dateTimeInput(value: string | null | undefined) {
  if (!value) return "";
  const date = new Date(value);
  date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
  return date.toISOString().slice(0, 16);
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
  // Django decides who each kind may reach; here we only need to know a kind is writable at all.
  const areasFor = (kind: string) =>
    session.areas.filter((area) => contentAllowed(area, "write", kind));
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
    selection?.category ??
    workspaceType(
      availableKinds[0] ??
        (areasFor("timetable").length ? "timetable" : "general"),
    );
  const publication = selection?.publication ?? "drafts";
  const composeMode = params.get("compose");
  const editId = routeId(params, "edit");
  const reminderId =
    category === "general" ? routeId(params, "reminder") : null;
  const draftId = routeId(params, "draft");
  const editingPost = editId
    ? workspace.published.find(
        (post) => post.id === editId && post.kind === category,
      )
    : undefined;
  const editorKey = editId
    ? `edit:${category}:${editId}`
    : composeMode
      ? `compose:${category}:${composeMode}:${reminderId ?? ""}`
      : "";
  const reminder = reminderId
    ? workspace.published.find(
        (post) => post.id === reminderId && post.kind === "general",
      )
    : undefined;
  const [loadedEditor, setLoadedEditor] = useState("");
  const [workspaceReady, setWorkspaceReady] = useState(false);
  const open = !!editorKey && editorKey === loadedEditor;
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [summary, setSummary] = useState("");
  const [description, setDescription] = useState("");
  const kind = category;
  const [audience, setAudience] = useState<string[]>([]);
  const revisions = workspace.drafts.filter((post) => post.kind === category);
  const published = workspace.published.filter(
    (post) => post.kind === category,
  );
  const forms = workspace.forms.filter(
    (form) => form.published === (publication === "published"),
  );
  const [topics, setTopics] = useState<string[]>([]);
  const [availableTopics, setAvailableTopics] = useState(
    session.announcement_topics,
  );
  const [topicName, setTopicName] = useState("");
  const [topicUsage, setTopicUsage] = useState<TopicUsage>("announcements");
  const editorTopics = availableTopics.filter(
    (topic) =>
      topic.usage === "both" ||
      topic.usage === (category === "policy" ? "policies" : "announcements"),
  );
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
    supportsContentCategories(category) &&
    session.can_manage_announcement_topics;
  async function updateTopicUsage(id: string, requested: string) {
    if (addingTopic) return;
    const usage = topicUsageSchema.parse(requested);
    setAddingTopic(true);
    setTopicError("");
    setTopicStatus("");
    try {
      const updated = await api(
        `announcement-topics/${encodeURIComponent(id)}`,
        announcementTopicSchema,
        { usage },
      );
      setAvailableTopics((current) =>
        current.map((topic) => (topic.id === id ? updated : topic)),
      );
      setTopicStatus(`${updated.label} updated.`);
      changed();
    } catch (error) {
      setTopicError(errorText(error));
    } finally {
      setAddingTopic(false);
    }
  }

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
  const [asks, setAsks] = useState(() => asking());
  const [effective, setEffective] = useState("");
  const [links, setLinks] = useState("");
  const [deadline, setDeadline] = useState("");
  const [includeAction, setIncludeAction] = useState(false);
  // Empty until staff pick one. Until then the icon follows the title.
  const [icon, setIcon] = useState<PostIconName | "">("");
  const [actionLabel, setActionLabel] = useState("");
  const [actionUrl, setActionUrl] = useState("");
  const itemId = editingPost?.id ?? null;
  const [message, setMessage] = useState("");
  const [draftActionHints, setDraftActionHints] = useState<
    Record<number, string>
  >({});
  const [loadError, setLoadError] = useState("");
  const [draftError, setDraftError] = useState("");
  const [actionError, setActionError] = useState("");
  const [saving, setSaving] = useState(false);
  const [selectedAttachment, setSelectedAttachment] = useState("");
  const [draftUploads, setDraftUploads] = useState<
    Record<
      number,
      | { state: "uploading" | "error"; message: string }
      | { state: "added"; id: string; message: string }
    >
  >({});
  const [overrideDraft, setOverrideDraft] = useState<Detail | null>(null);
  const [overrideError, setOverrideError] = useState("");
  const [overrideBusy, setOverrideBusy] = useState(false);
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
  // Staff choose the icon of these posts. The value is the icon when no word in the title fits.
  const ownIcon =
    kind === "general"
      ? "announcement"
      : kind === "subject"
        ? "subject"
        : kind === "exam"
          ? "exam"
          : undefined;
  const editorLabel = {
    general: "announcement",
    exam: "exam notice",
    policy: "policy",
    subject: "subject update",
    forms: "form",
    timetable: "timetable",
  }[category];
  const canAddTimetable =
    category === "timetable" &&
    areasFor("timetable").length > 0 &&
    !params.has("timetable");
  const editorAllowed = Boolean(
    editId
      ? editingPost && allowed(editingPost, "write")
      : composeMode === "new" && canWrite && (!reminderId || reminder),
  );

  useEffect(() => {
    if (!editorKey) {
      setLoadedEditor("");
      return;
    }
    if (!editorAllowed || editorKey === loadedEditor) return;
    // Nothing is chosen for the writer: an untouched draft must not reach the whole college.
    setAudience(reminder?.audience_keys ?? []);
    setTitle(
      editingPost?.title ??
        (reminder ? `Reminder: ${reminder.title}`.slice(0, 200) : ""),
    );
    setIcon((editingPost ?? reminder)?.icon ?? "");
    setBody(editingPost?.body ?? "");
    setTopics((editingPost ?? reminder)?.topics.map((topic) => topic.id) ?? []);
    setDeadline(dateTimeInput((editingPost ?? reminder)?.deadline));
    setIncludeAction(!!(editingPost ?? reminder)?.action_url);
    setActionLabel((editingPost ?? reminder)?.action_label ?? "");
    setActionUrl((editingPost ?? reminder)?.action_url ?? "");
    setLinks(editingPost?.links.join("\n") ?? "");
    setAsks(asking(editingPost?.asks));
    setMandatory(editingPost?.mandatory ?? false);
    setReason("");
    setSummary("");
    setDescription(editingPost?.description ?? "");
    setEffective("");
    setSelectedAttachment("");
    setDraftError("");
    setMessage("");
    setActionError("");
    setLoadedEditor(editorKey);
  }, [editorAllowed, editingPost, editorKey, loadedEditor, reminder]);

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
    setMessage("");
    setActionError("");
    try {
      await api(`revisions/${id}/${action}`, okSchema, {});
      if (action === "publish" && draftId === id)
        updatePortalParams({ draft: null }, true);
      setMessage("Revision updated.");
      await refresh();
      changed();
    } catch (e) {
      setActionError(errorText(e));
    }
  }
  function requestDraftAction(
    revision: Detail,
    action: "review" | "approve" | "publish",
  ) {
    const permission = {
      review: "send this draft for review",
      approve: "approve this revision",
      publish: "publish to this audience",
    }[action];
    const hint = !allowed(revision, action)
      ? `You don’t have permission to ${permission}. Ask a staff member with that permission.`
      : action === "approve" && revision.author_id === session.user?.id
        ? "Ask another authorized staff member to approve your revision."
        : "";
    setDraftActionHints((current) => ({
      ...current,
      [revision.revision_id]: hint,
    }));
    if (!hint) void transition(revision.revision_id, action);
  }
  return (
    <section>
      <PageHeading
        title="Workspace"
        help="Draft, review, and publish updates for the right audience."
        actions={
          <>
            {canAddTimetable && (
              <button
                type="button"
                className="button primary"
                onClick={() => updatePortalLocation(addTimetablePath())}
              >
                <Plus size={17} aria-hidden="true" /> Add timetable
              </button>
            )}
            {(canWrite || open || category === "forms") && (
              <button
                ref={editorToggle}
                className={open ? "button" : "button primary"}
                disabled={saving}
                onClick={() => {
                  if (open)
                    updatePortalParams(
                      {
                        compose: null,
                        edit: null,
                        type: null,
                        reminder: null,
                      },
                      true,
                    );
                  else if (category === "forms") build();
                  else
                    updatePortalParams({
                      compose: "new",
                      draft: null,
                      type: null,
                      reminder: null,
                    });
                }}
              >
                {open ? <X size={17} /> : <Plus size={17} />}
                {open ? "Close editor" : `New ${editorLabel}`}
              </button>
            )}
            {showTopicMenu && (
              <button
                ref={topicMenu}
                type="button"
                className="button workspace-topic-menu"
                aria-label="Manage categories"
                aria-haspopup="dialog"
                title="Manage categories"
                onClick={() => {
                  setTopicStatus("");
                  setTopicError("");
                  setTopicUsage(
                    category === "policy" ? "policies" : "announcements",
                  );
                  setTopicManagerOpen(true);
                }}
              >
                <Tags size={20} aria-hidden="true" />
              </button>
            )}
          </>
        }
      />
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      {actionError && (
        <p role="alert" className="error">
          {actionError}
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
            aria-label="Close category manager"
            onClick={closeTopicManager}
          >
            <X size={20} aria-hidden="true" />
          </button>
          <h2 id="workspace-topics-heading">Categories</h2>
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
                  { label: topicName.trim(), usage: topicUsage },
                );
                setAvailableTopics((current) => [...current, topic]);
                setTopicName("");
                setTopicStatus(`${topic.label} added.`);
                changed();
              } catch (error) {
                setTopicError(errorText(error));
              } finally {
                setAddingTopic(false);
              }
            }}
          >
            <div
              className="category-manager-list"
              aria-label="Existing categories"
            >
              {availableTopics.map((topic) => (
                <label key={topic.id}>
                  <span>{topic.label}</span>
                  <select
                    aria-label={`Where ${topic.label} can be used`}
                    value={topic.usage}
                    onChange={(event) =>
                      void updateTopicUsage(topic.id, event.target.value)
                    }
                  >
                    <TopicUsageOptions />
                  </select>
                </label>
              ))}
            </div>
            <label className="field">
              New category name
              <input
                data-initial-focus
                value={topicName}
                onChange={(event) => setTopicName(event.target.value)}
                maxLength={60}
                required
              />
            </label>
            <label className="field">
              Available in
              <select
                value={topicUsage}
                onChange={(event) =>
                  setTopicUsage(topicUsageSchema.parse(event.target.value))
                }
              >
                <TopicUsageOptions />
              </select>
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
              Add category
            </button>
          </form>
        </Dialog>
      )}
      {overrideDraft && (
        <Dialog
          heading="upload-override-title"
          onDismiss={() => {
            if (!overrideBusy) setOverrideDraft(null);
          }}
        >
          <h2 id="upload-override-title">Attach without scan</h2>
          <p className="notice">
            This file will skip the malware scan. The reason will be recorded in
            the audit log.
          </p>
          <form
            onSubmit={async (event) => {
              event.preventDefault();
              if (overrideBusy) return;
              const data = new FormData(event.currentTarget);
              const file = data.get("file");
              const reason = String(data.get("reason") ?? "").trim();
              if (!(file instanceof File) || !file.size || !reason) {
                setOverrideError("Choose a file and enter a reason.");
                return;
              }
              setOverrideBusy(true);
              setOverrideError("");
              try {
                await upload(
                  `revisions/${overrideDraft.revision_id}/upload-without-scan`,
                  file,
                  reason,
                );
                await refresh();
                updatePortalParams({
                  draft: String(overrideDraft.revision_id),
                });
                setOverrideDraft(null);
                setMessage("Attachment added with the scan skipped.");
              } catch (error) {
                setOverrideError(errorText(error));
              } finally {
                setOverrideBusy(false);
              }
            }}
          >
            <label className="field">
              File
              <FileField
                name="file"
                required
                accept=".pdf,.png,.jpg,.jpeg,.docx,.xlsx"
              />
            </label>
            <label className="field">
              Reason for skipping the scan{" "}
              <textarea name="reason" required maxLength={500} />
            </label>
            {overrideError && (
              <p role="alert" className="error">
                {overrideError}
              </p>
            )}
            <div className="dialog-actions">
              <button
                type="button"
                className="button"
                onClick={() => setOverrideDraft(null)}
                disabled={overrideBusy}
              >
                Cancel
              </button>
              <button
                type="submit"
                className="button primary"
                disabled={overrideBusy}
              >
                {overrideBusy ? "Uploading…" : "Upload without scan"}
              </button>
            </div>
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
          className="editor workspace-editor"
          onSubmit={async (e) => {
            e.preventDefault();
            if (!itemId && !audience.length) {
              setDraftError("Choose who receives this before saving.");
              return;
            }
            const problem = askingProblem(asks);
            if (problem) {
              setDraftError(problem);
              return;
            }
            if (saving) return;
            const attachment = new FormData(e.currentTarget).get("attachment");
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
                  description: kind === "policy" ? description : "",
                  kind,
                  icon: ownIcon ? icon || suggestIcon(title, ownIcon) : "",
                  topics: supportsContentCategories(kind)
                    ? topics.filter((id) =>
                        editorTopics.some((topic) => topic.id === id),
                      )
                    : [],
                  mandatory,
                  mandatory_reason: reason,
                  ...fields(asks),
                  deadline: deadline ? new Date(deadline).toISOString() : null,
                  action_label: includeAction ? actionLabel : "",
                  action_url: includeAction ? actionUrl : "",
                  reminder_of: reminderId ?? editingPost?.reminder_of ?? null,
                  effective_at: effective
                    ? new Date(effective).toISOString()
                    : new Date().toISOString(),
                  links: links.split("\n").filter(Boolean),
                  ...(itemId ? { item_id: itemId } : { audience }),
                },
              );
              let savedMessage = "Draft saved.";
              if (attachment instanceof File && attachment.size > 0) {
                try {
                  await upload(
                    `revisions/${result.revision_id}/upload`,
                    attachment,
                  );
                  savedMessage =
                    "Draft saved. Check the attachment’s scan status below.";
                } catch (error) {
                  savedMessage = `Draft saved. Attachment could not be added: ${errorText(error)}`;
                }
              }
              updatePortalLocation(
                `${workspacePath(workspaceType(kind), "drafts")}?draft=${result.revision_id}`,
                true,
              );
              setMessage(savedMessage);
              void reload();
              requestAnimationFrame(() => editorToggle.current?.focus());
            } catch (e) {
              setDraftError(errorText(e));
            } finally {
              setSaving(false);
            }
          }}
        >
          <h2>
            {reminder
              ? "New reminder"
              : itemId
                ? `New ${editorLabel} version`
                : `New ${editorLabel}`}
          </h2>
          {itemId && (
            <p className="notice">
              The current published version stays in place until this revision
              is published and takes effect. Existing attachments stay with the
              previous version; attach new files to this draft when needed.
            </p>
          )}
          <AudiencePicker
            kind={kind as AudienceKind}
            value={audience}
            onChange={(keys) => {
              setAudience(keys);
              if (composeMode === "new")
                updatePortalParams({ audience: keys.join(",") || null }, true);
            }}
            fixed={(editingPost ?? reminder)?.audience}
          />
          {supportsContentCategories(kind) && !!editorTopics.length && (
            <fieldset className="category-fields">
              <legend>Categories (optional)</legend>
              {editorTopics.map((topic) => (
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
          {kind === "policy" && (
            <label className="field">
              Short description (optional)
              <input
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                maxLength={140}
                aria-describedby="policy-description-help"
              />
              <small className="muted" id="policy-description-help">
                One line under the title that says what the policy is about. For
                example: Time off for a wedding, a death or an emergency at
                home. Left empty, students see the start of the message.
              </small>
            </label>
          )}
          {ownIcon && (
            <IconField
              key={editorKey}
              title={title}
              value={icon}
              fallback={ownIcon}
              onChange={setIcon}
            />
          )}
          <label className="field">
            Message
            <textarea
              aria-label="Message"
              required
              className="body-editor"
              value={body}
              onChange={(e) => setBody(e.target.value)}
            />
            {kind === "general" && (
              <small className="muted">
                Use # for a heading, - for a list item, or [Link
                name](https://example.com) for a named link.
              </small>
            )}
          </label>
          <label className="field">
            {kind === "general" ? "Short summary" : "Change summary"}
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
          {kind === "general" && (
            <>
              <div className="two-columns">
                <label className="field">
                  Deadline (optional)
                  <input
                    type="datetime-local"
                    value={deadline}
                    onChange={(e) => setDeadline(e.target.value)}
                  />
                </label>
                <label className="field">
                  Attachment (optional)
                  <FileField
                    key={editorKey}
                    name="attachment"
                    accept=".pdf,.png,.jpg,.jpeg,.docx,.xlsx"
                    aria-describedby="selected-draft-attachment"
                    onChange={(event) =>
                      setSelectedAttachment(
                        event.currentTarget.files?.[0]?.name ?? "",
                      )
                    }
                  />
                  <span
                    id="selected-draft-attachment"
                    className="attachment-feedback"
                    role="status"
                  >
                    {selectedAttachment &&
                      (saving
                        ? `Saving draft and attaching ${selectedAttachment}…`
                        : "Save the draft to upload it.")}
                  </span>
                </label>
              </div>
              <label className="choice">
                <input
                  type="checkbox"
                  checked={includeAction}
                  onChange={(e) => setIncludeAction(e.target.checked)}
                />
                Add an action link
              </label>
              {includeAction && (
                <div className="two-columns">
                  <label className="field">
                    Link label
                    <input
                      required
                      maxLength={80}
                      value={actionLabel}
                      onChange={(e) => setActionLabel(e.target.value)}
                    />
                  </label>
                  <label className="field">
                    Link URL
                    <input
                      required
                      type="url"
                      maxLength={2000}
                      value={actionUrl}
                      onChange={(e) => setActionUrl(e.target.value)}
                    />
                  </label>
                </div>
              )}
            </>
          )}
          {supportsContentCategories(kind) && title && summary && (
            <details className="workspace-post-preview">
              <summary>Preview announcement</summary>
              <div className="icon-now">
                {ownIcon && (
                  <PostIcon name={icon || suggestIcon(title, ownIcon)} />
                )}
                <div>
                  <strong>{title}</strong>
                  <p>{summary}</p>
                </div>
              </div>
              {deadline && (
                <p>Deadline {dateLabel(new Date(deadline).toISOString())}</p>
              )}
              {includeAction && actionLabel && (
                <p className="muted">{actionLabel}</p>
              )}
              {kind === "general" && <PostBody text={body} />}
            </details>
          )}
          <RequestEditor
            value={asks}
            onChange={setAsks}
            audience={(editingPost ?? reminder)?.audience_keys ?? audience}
          />
          {kind !== "general" && asksAnything(asks) && (
            <label className="field">
              Deadline (optional)
              <input
                type="datetime-local"
                value={deadline}
                onChange={(e) => setDeadline(e.target.value)}
              />
            </label>
          )}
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
            disabled={saving || (!itemId && !audience.length)}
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
        {category === "timetable" ? (
          <Timetables publication={publication} changed={changed} />
        ) : (
          <SectionTabs
            label="Publication status"
            items={[...publicationTabs]}
            selected={publication}
            onSelect={(next) => showWorkspace(category, next)}
          >
            {category !== "forms" && publication === "published" && (
              <div className="workspace-list">
                {!published.length && (
                  <p className="empty">
                    Nothing published in this category yet.
                  </p>
                )}
                {published.map((post) => (
                  <article className="draft-row" key={post.revision_id}>
                    <div>
                      <span className="badge green">
                        {post.upcoming ? "Upcoming" : "Current"} · Version{" "}
                        {post.number}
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
                      {!post.upcoming && (
                        <a
                          className="button"
                          href={`/?post=${post.id}`}
                          aria-label={`Read ${post.title}`}
                        >
                          Read
                        </a>
                      )}
                      {post.announcement_notice && (
                        <a
                          className="button"
                          href={`/announcements?notice=${post.revision_id}`}
                        >
                          Find in Announcements
                        </a>
                      )}
                      {post.kind === "general" && allowed(post, "write") && (
                        <button
                          type="button"
                          className="button"
                          aria-label={`Create a reminder of ${post.title}`}
                          onClick={() => {
                            updatePortalLocation(
                              `${workspacePath("general", "drafts")}?compose=new&reminder=${post.id}`,
                            );
                            window.scrollTo({ top: 0, behavior: "smooth" });
                          }}
                        >
                          Create reminder
                        </button>
                      )}
                      {allowed(post, "write") && (
                        <button
                          className="button"
                          aria-label={`Create new version of ${post.title}`}
                          onClick={() => beginRevision(post)}
                        >
                          New version
                        </button>
                      )}
                    </div>
                  </article>
                ))}
              </div>
            )}
            {category !== "forms" && publication === "drafts" && (
              <div className="workspace-list">
                {revisions.map((r) => {
                  const canPublish = allowed(r, "publish");
                  const canApprove =
                    allowed(r, "approve") && r.author_id !== session.user?.id;
                  const draftUpload = draftUploads[r.revision_id];
                  const uploading = draftUpload?.state === "uploading";
                  const attachmentMessage =
                    draftUpload?.state === "added" &&
                    !r.attachments.some((file) => file.id === draftUpload.id)
                      ? undefined
                      : draftUpload?.message;
                  const blockedByFiles = r.attachments.some(
                    (file) =>
                      file.scan !== "clean" &&
                      !(r.kind === "general" && file.scan === "bypassed"),
                  );
                  const canBypass =
                    r.kind === "general" &&
                    r.state === "draft" &&
                    allowed(r, "write") &&
                    session.areas.some(
                      (entry) =>
                        entry.id === r.area_id &&
                        entry.permissions.includes("files.scan.skip"),
                    );
                  const scanHelp = `draft-scan-${r.revision_id}`;
                  return (
                    <div
                      className="draft-row revision-row"
                      key={r.revision_id}
                      id={`workspace-draft-${r.revision_id}`}
                    >
                      <div>
                        <span className="badge purple">
                          {r.state === "review"
                            ? "In review"
                            : capital(r.state)}
                        </span>
                        <h3>{r.title}</h3>
                        <p className="muted small">
                          Post {r.id} · Version {r.number} · {r.audience} ·{" "}
                          {r.author} ·{" "}
                          {r.attachments.length === 0
                            ? "No files attached"
                            : r.attachments.length === 1
                              ? "1 file attached"
                              : `${r.attachments.length} files attached`}
                        </p>
                      </div>
                      <div className="draft-actions">
                        {r.state === "draft" && r.kind === "policy" && (
                          <button
                            type="button"
                            className="button"
                            onClick={() => requestDraftAction(r, "review")}
                          >
                            Send for review
                          </button>
                        )}
                        {r.state === "review" && (
                          <button
                            type="button"
                            className="button"
                            disabled={canApprove && blockedByFiles}
                            aria-describedby={
                              canApprove && blockedByFiles
                                ? scanHelp
                                : undefined
                            }
                            onClick={() => requestDraftAction(r, "approve")}
                          >
                            Approve this version
                          </button>
                        )}
                        {(r.state === "approved" || r.kind !== "policy") && (
                          <button
                            type="button"
                            className={canPublish ? "button primary" : "button"}
                            disabled={
                              canPublish && (blockedByFiles || uploading)
                            }
                            aria-describedby={
                              canPublish && blockedByFiles
                                ? scanHelp
                                : undefined
                            }
                            onClick={() => requestDraftAction(r, "publish")}
                          >
                            <Send size={16} />
                            Publish
                          </button>
                        )}
                        {r.state === "draft" && allowed(r, "write") && (
                          <div className="draft-attachment-control">
                            <FileField
                              button={uploading ? "Uploading…" : "Attach file"}
                              aria-label="Attach file"
                              accept=".pdf,.png,.jpg,.jpeg,.docx,.xlsx"
                              disabled={uploading}
                              onChange={async (event) => {
                                const input = event.currentTarget;
                                const file = input.files?.[0];
                                if (!file) return;
                                input.value = "";
                                setDraftUploads((current) => ({
                                  ...current,
                                  [r.revision_id]: {
                                    state: "uploading",
                                    message: `Uploading ${file.name}…`,
                                  },
                                }));
                                let uploaded;
                                try {
                                  uploaded = await upload(
                                    `revisions/${r.revision_id}/upload`,
                                    file,
                                  );
                                } catch (error) {
                                  setDraftUploads((current) => ({
                                    ...current,
                                    [r.revision_id]: {
                                      state: "error",
                                      message: `${file.name} could not be attached. ${errorText(error)}`,
                                    },
                                  }));
                                  return;
                                }
                                await reload();
                                setDraftUploads((current) => ({
                                  ...current,
                                  [r.revision_id]: {
                                    state: "added",
                                    id: uploaded.id,
                                    message: `${file.name} attached. See the revision for its scan status.`,
                                  },
                                }));
                              }}
                            />
                            <span className="attachment-feedback" role="status">
                              {attachmentMessage}
                            </span>
                          </div>
                        )}
                        {canBypass && (
                          <button
                            type="button"
                            className="button"
                            onClick={() => {
                              setOverrideError("");
                              setOverrideDraft(r);
                            }}
                          >
                            Attach without scan
                          </button>
                        )}
                      </div>
                      <p
                        className="revision-scan-note draft-action-hint muted small"
                        role="status"
                      >
                        {draftActionHints[r.revision_id]}
                      </p>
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
                            : "Read this version"}
                        </button>
                        {draftId === r.revision_id && (
                          <div>
                            <p className="muted small">
                              {r.kind === "general"
                                ? "Summary"
                                : "Change summary"}
                              : {r.summary}
                            </p>
                            {r.description && (
                              <p className="muted small">
                                Short description: {r.description}
                              </p>
                            )}
                            <PostBody text={r.body} />
                            {r.action_url && (
                              <a href={r.action_url}>{r.action_label}</a>
                            )}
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
                            <RequestSummary
                              asks={r.asks}
                              deadline={r.deadline}
                            />
                          </div>
                        )}
                      </div>
                      {blockedByFiles && (
                        <p
                          id={scanHelp}
                          className="revision-scan-note muted small"
                        >
                          Attachments need a passed scan before this draft can
                          be published.
                        </p>
                      )}
                    </div>
                  );
                })}
                {!revisions.length && (
                  <div className="empty">
                    <Check />
                    <h3>No drafts waiting</h3>
                  </div>
                )}
              </div>
            )}
            {category === "forms" && (
              <div className="workspace-list">
                {!forms.length && (
                  <p className="empty">
                    No{" "}
                    {publication === "published" ? "published" : "unpublished"}{" "}
                    forms yet.
                  </p>
                )}
                {forms.map((f) => (
                  <div
                    className="draft-row"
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
                        New version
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
                              setActionError("");
                            } catch (e) {
                              setMessage("");
                              setActionError(errorText(e));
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
        )}
      </SectionTabs>
    </section>
  );
}
const preferencesSchema = z.array(
  z.object({ category_id: z.number(), inbox: z.boolean(), email: z.boolean() }),
);
const DELIVERY = [
  { label: "Inbox and email", inbox: true, email: true },
  { label: "Inbox only", inbox: true, email: false },
  { label: "Off", inbox: false, email: false },
];
const CATEGORY_ICONS: Record<string, PostIconName> = {
  Academics: "subject",
  Policies: "policy",
};
const categoryIcon = (name: string) =>
  CATEGORY_ICONS[name] ?? suggestIcon(name);

export function Preferences({
  session,
  changePassword,
}: {
  session: Session;
  changePassword: () => void;
}) {
  const [preferences, setPreferences] = useState<z.infer<
    typeof preferencesSchema
  > | null>(null);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");
  const { offline } = useConnection();
  const staff = session.user?.category === "management";
  const always = session.categories.filter(
    (category) => category.notification_rule === "forced",
  );
  const [failed, setFailed] = useState("");
  const load = useCallback(() => {
    setFailed("");
    api("preferences", preferencesSchema)
      .then(setPreferences)
      .catch((e) => setFailed(errorText(e)));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    if (!saved) return;
    const timer = setTimeout(() => setSaved(false), 2500);
    return () => clearTimeout(timer);
  }, [saved]);
  async function choose(id: number, inbox: boolean, email: boolean) {
    const next = { category_id: id, inbox, email };
    setSaved(false);
    setError("");
    try {
      await api("preferences", okSchema, next);
      setPreferences((all) => [
        ...(all ?? []).filter((p) => p.category_id !== id),
        next,
      ]);
      setSaved(true);
    } catch (e) {
      setError(errorText(e));
    }
  }
  return (
    <section>
      <PageHeading
        title="Preferences"
        help="Choose how much you want to hear about each one."
        actions={
          <span role="status" className="preference-saved">
            {saved && "Saved"}
          </span>
        }
      />
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <InstallBand />
      {failed && <LoadError message={failed} retry={load} />}
      {preferences && (
        <>
          <div className="preference-list">
            <PhoneNotifications
              phoneKey={session.integrations.phone}
              failed={setError}
            />
            {session.categories
              .filter((category) => !always.includes(category))
              .map(({ id, name }) => {
                const current = preferences.find(
                  (p) => p.category_id === id,
                ) ?? { inbox: true, email: true };
                return (
                  <div className="preference-row" key={id}>
                    <strong>
                      <PostIcon name={categoryIcon(name)} size={26} />
                      {name}
                    </strong>
                    <div
                      className="preference-choice"
                      role="radiogroup"
                      aria-label={name}
                    >
                      {DELIVERY.map(({ label, inbox, email }) => (
                        <label key={label}>
                          <input
                            type="radio"
                            name={`preference-${id}`}
                            disabled={offline}
                            checked={
                              current.inbox === inbox && current.email === email
                            }
                            onChange={() => void choose(id, inbox, email)}
                          />
                          {label}
                        </label>
                      ))}
                    </div>
                  </div>
                );
              })}
          </div>
          <div className="preference-always">
            <PostIcon
              name={always[0] ? categoryIcon(always[0].name) : "important"}
              size={24}
            />
            <div>
              <strong>
                Always sent to you:{" "}
                {always.length
                  ? always.map((category) => category.name).join(", ")
                  : "required notices"}
              </strong>
              <p>
                {always.length > 0 && "So is anything marked as required. "}
                You get these in your inbox and by email.
              </p>
            </div>
          </div>
        </>
      )}
      {staff && (
        <>
          <p className="fine-print">
            {session.integrations.email.startsWith("local")
              ? "Email is off on this portal: messages are saved to a folder instead of being sent."
              : "Email is on. Check that a test message arrives before you rely on it."}
            {!session.integrations.phone &&
              " Phone notifications are not set up on this portal."}
          </p>
          <div className="preference-password">
            <h2>Password</h2>
            <button className="button" onClick={changePassword}>
              Change password
            </button>
          </div>
        </>
      )}
    </section>
  );
}
