"use client";

import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { z } from "zod";
import {
  ArrowDown,
  ArrowUp,
  Lock,
  Plus,
  Search,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { ApiError, api, dateLabel, okSchema } from "../lib/api";
import {
  auditSchema,
  explainSchema,
  impactSchema,
  rolesSchema,
  type CatalogueEntry,
  type RolesData,
} from "../lib/management";
import { Dialog, LoadError, SectionTabs } from "./interaction";
import { Picker, groupedOptions, singleValue } from "./picker";

type Role = RolesData["roles"][number];
type Assignment = RolesData["assignments"][number];
type Draft = {
  id: number | null;
  name: string;
  description: string;
  rank: number;
  capabilities: string[];
  google_required: boolean;
};

const KINDS = [
  ["", "Any type"],
  ["general", "Announcements"],
  ["subject", "Subject updates"],
  ["exam", "Examinations"],
  ["policy", "Policies"],
  ["timetable", "Timetable"],
] as const;
const ACTIONS = [
  ["write", "Write"],
  ["review", "Review"],
  ["approve", "Approve"],
  ["publish", "Publish"],
  ["reports", "Reports"],
  ["export", "Export"],
] as const;
const STATUS_LABELS: Record<Assignment["status"], string> = {
  scheduled: "Scheduled",
  active: "Active",
  ended: "Ended",
  removed: "Removed",
};

function errorText(e: unknown) {
  return e instanceof Error ? e.message : "The request failed.";
}

function contentKey(kind: string, action: string) {
  return kind ? `content.${kind}.${action}` : `content.${action}`;
}

function draftFor(role: Role): Draft {
  return {
    id: role.id,
    name: role.name,
    description: role.description,
    rank: role.rank,
    capabilities: [...role.capabilities].sort(),
    google_required: role.google_required,
  };
}

function sameDraft(a: Draft, b: Draft) {
  return JSON.stringify(a) === JSON.stringify(b);
}

function dateTimeLabel(value: string, timeZone?: string) {
  return new Date(value).toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZone,
  });
}

function zoneName(timeZone: string) {
  return (
    new Intl.DateTimeFormat("en-IN", { timeZone, timeZoneName: "short" })
      .formatToParts(new Date())
      .find((part) => part.type === "timeZoneName")?.value ?? timeZone
  );
}

export function useCatalogue(catalogue: CatalogueEntry[]) {
  return useMemo(() => {
    const byKey = new Map(catalogue.map((entry) => [entry.key, entry]));
    return {
      byKey,
      label: (key: string) => byKey.get(key)?.label ?? key,
    };
  }, [catalogue]);
}

export function RolesManager() {
  const [data, setData] = useState<RolesData | null>(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<"roles" | "people" | "checker" | "activity">(
    "roles",
  );
  const refresh = useCallback(async () => {
    try {
      setData(await api("roles", rolesSchema));
      setError("");
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => {
    void refresh();
  }, [refresh]);

  const tabs = [
    { id: "roles" as const, label: "Roles" },
    { id: "people" as const, label: "People" },
    { id: "checker" as const, label: "Permission checker" },
    ...(data?.can_audit
      ? [{ id: "activity" as const, label: "Activity" }]
      : []),
  ];

  return (
    <section className="roles-page">
      <div className="page-heading">
        <div>
          <div className="eyebrow">PERMISSIONS</div>
          <h1>Roles</h1>
          <p>
            Roles are bundles of permissions you name yourself. People can hold
            several roles, each within an academic scope.
          </p>
        </div>
      </div>
      {error && !data && <LoadError message={error} retry={refresh} />}
      {data && (
        <SectionTabs
          label="Permission tools"
          items={tabs}
          selected={tab}
          onSelect={setTab}
        >
          {tab === "roles" && <RolesTab data={data} refresh={refresh} />}
          {tab === "people" && <PeopleTab data={data} refresh={refresh} />}
          {tab === "checker" && <CheckerTab data={data} />}
          {tab === "activity" && <ActivityTab data={data} />}
        </SectionTabs>
      )}
    </section>
  );
}

function RolesTab({
  data,
  refresh,
}: {
  data: RolesData;
  refresh: () => Promise<void>;
}) {
  const [selected, setSelected] = useState<number | "new" | null>(
    data.roles[0]?.id ?? null,
  );
  const [message, setMessage] = useState("");
  const role =
    typeof selected === "number"
      ? data.roles.find((r) => r.id === selected)
      : undefined;
  const blank: Draft = {
    id: null,
    name: "",
    description: "",
    rank: Math.max(
      1,
      ...data.roles.filter((r) => r.can_edit).map((r) => r.rank),
    ),
    capabilities: [],
    google_required: false,
  };

  async function move(target: Role, direction: "up" | "down") {
    try {
      await api(`roles/${target.id}/move`, okSchema, {
        direction,
        reason: `Moved ${target.name} ${direction} in the role order`,
      });
      await refresh();
      setMessage(`${target.name} moved ${direction}.`);
    } catch (e) {
      setMessage(errorText(e));
    }
  }

  return (
    <div className="roles-layout">
      <nav className="roles-list" aria-label="Roles">
        <div className="roles-list-head">
          <span>Roles · {data.roles.length}</span>
          {data.can_manage && (
            <button
              type="button"
              className="icon-button"
              aria-label="Create role"
              title="Create role"
              onClick={() => setSelected("new")}
            >
              <Plus size={18} />
            </button>
          )}
        </div>
        <ol>
          {data.roles.map((r, index) => (
            <li key={r.id}>
              <button
                type="button"
                className={
                  "roles-list-item" + (selected === r.id ? " selected" : "")
                }
                aria-current={selected === r.id ? "true" : undefined}
                onClick={() => setSelected(r.id)}
              >
                <ShieldCheck size={16} aria-hidden />
                <span className="roles-list-name">{r.name}</span>
                <span className="roles-list-count">{r.members}</span>
                {!r.can_edit && !r.can_assign && (
                  <Lock size={14} aria-label="Locked" />
                )}
              </button>
              {r.can_edit && (
                <span className="roles-move">
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={`Move ${r.name} up`}
                    disabled={index === 0 || !data.roles[index - 1]?.can_edit}
                    onClick={() => void move(r, "up")}
                  >
                    <ArrowUp size={14} />
                  </button>
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={`Move ${r.name} down`}
                    disabled={index === data.roles.length - 1}
                    onClick={() => void move(r, "down")}
                  >
                    <ArrowDown size={14} />
                  </button>
                </span>
              )}
            </li>
          ))}
        </ol>
        <p className="muted small">
          Higher roles manage the roles below them. Order never decides between
          conflicting area overrides.
        </p>
        {message && (
          <p className="muted small" role="status">
            {message}
          </p>
        )}
      </nav>
      <div className="roles-editor">
        {selected === "new" ? (
          <RoleEditor
            key="new"
            data={data}
            role={undefined}
            initial={blank}
            refresh={refresh}
            onSaved={(id) => setSelected(id)}
            onDeleted={() => setSelected(data.roles[0]?.id ?? null)}
          />
        ) : role ? (
          <RoleEditor
            key={role.id}
            data={data}
            role={role}
            initial={draftFor(role)}
            refresh={refresh}
            onSaved={(id) => setSelected(id)}
            onDeleted={() => setSelected(null)}
          />
        ) : (
          <p className="muted">
            {data.can_manage
              ? "Choose a role, or create one with the plus button."
              : "No roles yet."}
          </p>
        )}
      </div>
    </div>
  );
}

function RoleEditor({
  data,
  role,
  initial,
  refresh,
  onSaved,
  onDeleted,
}: {
  data: RolesData;
  role: Role | undefined;
  initial: Draft;
  refresh: () => Promise<void>;
  onSaved: (id: number) => void;
  onDeleted: () => void;
}) {
  const [draft, setDraft] = useState(initial);
  // Saved changes come back as new props: adopt them without remounting the editor.
  const initialKey = JSON.stringify(initial);
  const [seenInitial, setSeenInitial] = useState(initialKey);
  if (seenInitial !== initialKey) {
    setSeenInitial(initialKey);
    setDraft(initial);
  }
  const [section, setSection] = useState<"display" | "permissions" | "members">(
    "display",
  );
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [impact, setImpact] = useState<z.infer<typeof impactSchema> | null>(
    null,
  );
  const [deleting, setDeleting] = useState(false);
  const editable = role ? role.can_edit : data.can_manage;
  const dirty = !sameDraft(draft, initial);
  const capabilityKey = draft.capabilities.join();
  const savedCapabilities = initial.capabilities.join();

  const roleId = role?.id;
  useEffect(() => {
    if (!roleId || capabilityKey === savedCapabilities) {
      setImpact(null);
      return;
    }
    const timer = window.setTimeout(() => {
      api(`roles/${roleId}/impact`, impactSchema, {
        capabilities: capabilityKey ? capabilityKey.split(",") : [],
      })
        .then(setImpact)
        .catch(() => setImpact(null));
    }, 300);
    return () => window.clearTimeout(timer);
  }, [roleId, capabilityKey, savedCapabilities]);

  async function save() {
    setBusy(true);
    try {
      const result = await api("roles", z.object({ id: z.number() }), {
        ...(draft.id ? { id: draft.id } : {}),
        name: draft.name,
        description: draft.description,
        rank: draft.rank,
        capabilities: draft.capabilities,
        google_required: draft.google_required,
        reason,
      });
      setReason("");
      await refresh();
      onSaved(result.id);
      setMessage("Role saved.");
    } catch (e) {
      setMessage(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const members = data.assignments.filter(
    (a) =>
      role &&
      a.role_id === role.id &&
      (a.status === "active" || a.status === "scheduled"),
  );

  return (
    <div className="role-editor">
      <header className="role-editor-head">
        <div>
          <h2>{role ? role.name : "New role"}</h2>
          <p className="muted small">
            {role
              ? `${role.members} ${role.members === 1 ? "person" : "people"} · rank ${role.rank}`
              : "Set a name and permissions, then save."}
          </p>
          {role && !role.can_edit && role.locked_reason && (
            <p className="muted small">
              <Lock size={12} aria-hidden /> {role.locked_reason}
            </p>
          )}
        </div>
        {role && role.can_edit && (
          <button
            type="button"
            className="button compact danger-button"
            disabled={role.members > 0}
            title={
              role.members > 0
                ? "Remove everyone from this role before deleting it."
                : undefined
            }
            onClick={() => setDeleting(true)}
          >
            <Trash2 size={14} aria-hidden /> Delete role
          </button>
        )}
      </header>
      <SectionTabs
        label="Role settings"
        items={[
          { id: "display" as const, label: "Display" },
          { id: "permissions" as const, label: "Permissions" },
          ...(role
            ? [{ id: "members" as const, label: `Members · ${members.length}` }]
            : []),
        ]}
        selected={section}
        onSelect={setSection}
      >
        {section === "display" && (
          <div className="role-display">
            <label className="field">
              Role name
              <input
                required
                maxLength={80}
                value={draft.name}
                disabled={!editable}
                onChange={(e) => setDraft({ ...draft, name: e.target.value })}
              />
            </label>
            <label className="field">
              Description
              <textarea
                rows={3}
                maxLength={300}
                value={draft.description}
                disabled={!editable}
                placeholder="What this role is for, so others know when to use it."
                onChange={(e) =>
                  setDraft({ ...draft, description: e.target.value })
                }
              />
            </label>
            <label className="choice">
              <input
                type="checkbox"
                checked={draft.google_required}
                disabled={!editable}
                onChange={(e) =>
                  setDraft({ ...draft, google_required: e.target.checked })
                }
              />
              Members must sign in with Google
            </label>
          </div>
        )}
        {section === "permissions" && (
          <PermissionEditor
            data={data}
            selected={draft.capabilities}
            editable={editable}
            onChange={(capabilities) => setDraft({ ...draft, capabilities })}
          />
        )}
        {section === "members" && role && (
          <MembersPanel
            data={data}
            role={role}
            members={members}
            refresh={refresh}
          />
        )}
      </SectionTabs>
      {message && (
        <p className="muted small" role="status">
          {message}
        </p>
      )}
      {editable && dirty && (
        <div className="unsaved-bar" role="region" aria-label="Unsaved changes">
          <div className="unsaved-summary">
            <strong>You have unsaved changes.</strong>
            {impact &&
              (impact.added.length > 0 || impact.removed.length > 0) && (
                <span className="muted small">
                  {impact.added.length > 0 && `Adds ${impact.added.length}`}
                  {impact.added.length > 0 &&
                    impact.removed.length > 0 &&
                    " and "}
                  {impact.removed.length > 0 &&
                    `removes ${impact.removed.length}`}{" "}
                  {impact.added.length + impact.removed.length === 1
                    ? "permission"
                    : "permissions"}{" "}
                  for{" "}
                  {impact.people.length
                    ? `${impact.people.length} ${impact.people.length === 1 ? "person" : "people"} (${impact.people.slice(0, 3).join(", ")}${impact.people.length > 3 ? "…" : ""})`
                    : "nobody yet"}
                  .
                </span>
              )}
          </div>
          <label className="field unsaved-reason">
            Reason
            <input
              value={reason}
              maxLength={500}
              placeholder="Why is this changing?"
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <div className="unsaved-actions">
            <button
              type="button"
              className="button compact"
              onClick={() => {
                setDraft(initial);
                setMessage("");
              }}
            >
              Reset
            </button>
            <button
              type="button"
              className="button primary compact"
              disabled={busy || !draft.name.trim() || !reason.trim()}
              onClick={() => void save()}
            >
              Save changes
            </button>
          </div>
        </div>
      )}
      {deleting && role && (
        <ReasonDialog
          heading={`Delete ${role.name}?`}
          body="People who held this role in the past keep it in their history. Area overrides for this role are removed."
          action="Delete role"
          onCancel={() => setDeleting(false)}
          onConfirm={async (why) => {
            await api(`roles/${role.id}/delete`, okSchema, { reason: why });
            setDeleting(false);
            await refresh();
            onDeleted();
          }}
        />
      )}
    </div>
  );
}

function PermissionEditor({
  data,
  selected,
  editable,
  onChange,
}: {
  data: RolesData;
  selected: string[];
  editable: boolean;
  onChange: (values: string[]) => void;
}) {
  const [query, setQuery] = useState("");
  const chosen = new Set(selected);
  const delegatable = new Set(data.delegatable);
  const search = query.trim().toLowerCase();
  const { byKey } = useCatalogue(data.catalogue);

  function toggle(key: string, on: boolean) {
    const next = new Set(chosen);
    if (on) next.add(key);
    else next.delete(key);
    onChange([...next].sort());
  }
  const canToggle = (key: string) =>
    editable && (delegatable.has(key) || chosen.has(key));

  const groups = new Map<string, CatalogueEntry[]>();
  for (const entry of data.catalogue) {
    if (entry.key.startsWith("content.") && entry.group === "Content") continue;
    if (
      search &&
      !`${entry.label} ${entry.description} ${entry.key}`
        .toLowerCase()
        .includes(search)
    )
      continue;
    groups.set(entry.group, [...(groups.get(entry.group) ?? []), entry]);
  }
  const contentExtras = groups.get("Content") ?? [];
  groups.delete("Content");
  const rowsFor = (entries: CatalogueEntry[]) => (
    <ul className="permission-rows">
      {entries.map((entry) => (
        <li key={entry.key}>
          <label className="permission-row">
            <span className="permission-text">
              <span className="permission-label">
                {entry.label}
                {entry.owner_only && (
                  <span className="badge warning-badge">Owner only</span>
                )}
                {entry.global_only && !entry.owner_only && (
                  <span className="badge">College-wide</span>
                )}
              </span>
              <span className="muted small">{entry.description}</span>
            </span>
            <input
              type="checkbox"
              role="switch"
              className="switch"
              checked={chosen.has(entry.key)}
              disabled={!canToggle(entry.key)}
              onChange={(e) => toggle(entry.key, e.target.checked)}
            />
          </label>
        </li>
      ))}
    </ul>
  );
  const showGrid =
    !search ||
    "content announcements policies examinations subject timetable write publish approve review reports export"
      .split(" ")
      .some((word) => word.includes(search) || search.includes(word));

  return (
    <div className="permission-editor">
      <div className="permission-tools">
        <label className="search-box permission-search">
          <Search size={16} aria-hidden />
          <input
            type="search"
            placeholder="Search permissions"
            aria-label="Search permissions"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <span className="muted small">
          {selected.length} of {data.catalogue.length} on
        </span>
        {editable && selected.length > 0 && (
          <button
            type="button"
            className="text-button"
            onClick={() => onChange([])}
          >
            Clear all
          </button>
        )}
      </div>
      {(showGrid || contentExtras.length > 0) && (
        <section className="permission-group">
          <h3>Content</h3>
          {showGrid && (
            <>
              <p className="muted small">
                Choose what this role can do with each type of post. “Any type”
                covers every type.
              </p>
              <div
                className="table-wrap"
                role="region"
                aria-label="Content permissions"
                tabIndex={0}
              >
                <table className="content-grid-table">
                  <thead>
                    <tr>
                      <th scope="col">Type</th>
                      {ACTIONS.map(([action, label]) => (
                        <th
                          scope="col"
                          key={action}
                          title={byKey.get(contentKey("", action))?.description}
                        >
                          {label}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {KINDS.map(([kind, kindLabel]) => (
                      <tr key={kind || "any"}>
                        <th scope="row">{kindLabel}</th>
                        {ACTIONS.map(([action, actionLabel]) => {
                          const key = contentKey(kind, action);
                          return (
                            <td key={action}>
                              <input
                                type="checkbox"
                                aria-label={`${kindLabel}: ${actionLabel}`}
                                checked={chosen.has(key)}
                                disabled={!canToggle(key)}
                                onChange={(e) => toggle(key, e.target.checked)}
                              />
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          {contentExtras.length > 0 && rowsFor(contentExtras)}
        </section>
      )}
      {[...groups].map(([group, entries]) => (
        <section className="permission-group" key={group}>
          <h3>{group}</h3>
          {rowsFor(entries)}
        </section>
      ))}
      {!showGrid && !contentExtras.length && groups.size === 0 && (
        <p className="muted">No permissions match “{query}”.</p>
      )}
      <p className="muted small">
        College-wide permissions only apply when the role is assigned to the
        whole college. Greyed-out permissions are ones you cannot hand out.
      </p>
    </div>
  );
}

function MembersPanel({
  data,
  role,
  members,
  refresh,
}: {
  data: RolesData;
  role: Role;
  members: Assignment[];
  refresh: () => Promise<void>;
}) {
  const [adding, setAdding] = useState(false);
  return (
    <div className="role-members">
      {role.can_assign && (
        <button
          type="button"
          className="button compact"
          onClick={() => setAdding(true)}
        >
          <Plus size={14} aria-hidden /> Add member
        </button>
      )}
      {members.length ? (
        <AssignmentTable
          data={data}
          rows={members}
          refresh={refresh}
          hideRole
        />
      ) : (
        <p className="muted">Nobody holds this role yet.</p>
      )}
      {adding && (
        <AssignDialog
          data={data}
          role={role}
          onClose={() => setAdding(false)}
          refresh={refresh}
        />
      )}
    </div>
  );
}

function AssignDialog({
  data,
  role,
  onClose,
  refresh,
}: {
  data: RolesData;
  role?: Role;
  onClose: () => void;
  refresh: () => Promise<void>;
}) {
  const [user, setUser] = useState(0);
  const [roleId, setRoleId] = useState(role?.id ?? 0);
  const [scope, setScope] = useState(data.scopes[0]?.id ?? 0);
  const [starts, setStarts] = useState("");
  const [ends, setEnds] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const [busy, setBusy] = useState(false);
  const assignable = data.roles.filter((r) => r.can_assign);
  const zone = zoneName(data.time_zone);
  return (
    <Dialog heading="assign-role-heading" onDismiss={onClose}>
      <h2 id="assign-role-heading">Add a role to someone</h2>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError("");
          setFieldErrors({});
          try {
            await api("assignments", z.object({ id: z.number() }), {
              user_id: user,
              role_id: roleId,
              scope_id: scope,
              starts: starts || null,
              ends: ends || null,
              reason,
            });
            await refresh();
            onClose();
          } catch (err) {
            const fields = err instanceof ApiError ? err.fields : {};
            setFieldErrors(fields);
            if (!fields.starts && !fields.ends) setError(errorText(err));
          } finally {
            setBusy(false);
          }
        }}
      >
        <Picker
          label="Person"
          nodes={groupedOptions(
            data.users.map((u) => ({
              id: u.id,
              label: `${u.name} (${u.username})`,
            })),
          )}
          selected={singleValue(user)}
          onChange={([id]) => setUser(Number(id))}
        />
        {!role && (
          <Picker
            label="Role"
            nodes={groupedOptions(
              assignable.map((r) => ({ id: r.id, label: r.name })),
            )}
            selected={singleValue(roleId)}
            onChange={([id]) => setRoleId(Number(id))}
          />
        )}
        <Picker
          label="Scope"
          nodes={groupedOptions(
            data.scopes.map((s) => ({ id: s.id, label: s.name, path: s.path })),
          )}
          selected={singleValue(scope)}
          onChange={([id]) => setScope(Number(id))}
        />
        <div className="two-fields">
          <label className="field">
            Starts ({zone})
            <input
              type="datetime-local"
              value={starts}
              aria-invalid={Boolean(fieldErrors.starts)}
              aria-describedby="assign-starts-note"
              onChange={(e) => setStarts(e.target.value)}
            />
            <span
              id="assign-starts-note"
              className={fieldErrors.starts ? "error small" : "muted small"}
            >
              {fieldErrors.starts?.join(" ") ?? "Leave empty to start now."}
            </span>
          </label>
          <label className="field">
            Ends ({zone})
            <input
              type="datetime-local"
              value={ends}
              aria-invalid={Boolean(fieldErrors.ends)}
              aria-describedby="assign-ends-note"
              onChange={(e) => setEnds(e.target.value)}
            />
            <span
              id="assign-ends-note"
              className={fieldErrors.ends ? "error small" : "muted small"}
            >
              {fieldErrors.ends?.join(" ") ?? "Leave empty for no end."}
            </span>
          </label>
        </div>
        <label className="field">
          Reason
          <input
            required
            maxLength={500}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
          <button
            className="button primary"
            disabled={busy || !user || !roleId || !scope || !reason.trim()}
          >
            Add role
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function ReasonDialog({
  heading,
  body,
  action,
  onCancel,
  onConfirm,
}: {
  heading: string;
  body: string;
  action: string;
  onCancel: () => void;
  onConfirm: (reason: string) => Promise<void>;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const headingId = useId();
  return (
    <Dialog heading={headingId} onDismiss={onCancel}>
      <h2 id={headingId}>{heading}</h2>
      <p className="muted">{body}</p>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await onConfirm(reason);
          } catch (err) {
            setError(errorText(err));
            setBusy(false);
          }
        }}
      >
        <label className="field">
          Reason
          <input
            data-initial-focus
            required
            maxLength={500}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <button type="button" className="button" onClick={onCancel}>
            Cancel
          </button>
          <button
            className="button primary danger-button"
            disabled={busy || !reason.trim()}
          >
            {action}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function AssignmentTable({
  data,
  rows,
  refresh,
  hideRole = false,
}: {
  data: RolesData;
  rows: Assignment[];
  refresh: () => Promise<void>;
  hideRole?: boolean;
}) {
  const [removing, setRemoving] = useState<Assignment | null>(null);
  const people = new Map(data.users.map((u) => [u.id, u]));
  const roles = new Map(data.roles.map((r) => [r.id, r]));
  return (
    <div
      className="table-wrap"
      role="region"
      aria-label="Role assignments"
      tabIndex={0}
    >
      <table className="assignment-table">
        <thead>
          <tr>
            <th>Person</th>
            {!hideRole && <th>Role</th>}
            <th>Scope and dates</th>
            <th>Status</th>
            <th>Assigned by</th>
            <th>
              <span className="visually-hidden">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((a) => {
            const person = people.get(a.user_id);
            const current = a.status === "active" || a.status === "scheduled";
            return (
              <tr key={a.id}>
                <td>
                  {person ? person.name : "Former account"}
                  {person && (
                    <div className="muted small">{person.username}</div>
                  )}
                </td>
                {!hideRole && <td>{a.role}</td>}
                <td>
                  {a.scope}
                  <div className="muted small nowrap">
                    {dateTimeLabel(a.starts, data.time_zone)}
                    {" – "}
                    {a.ends ? dateTimeLabel(a.ends, data.time_zone) : "no end"}
                  </div>
                </td>
                <td>
                  <span className={`status-pill ${a.status}`}>
                    {STATUS_LABELS[a.status]}
                  </span>
                </td>
                <td>
                  <div className="small">{a.assigned_by}</div>
                  <div className="muted small">{a.reason}</div>
                </td>
                <td>
                  {current && roles.get(a.role_id)?.can_assign && (
                    <button
                      type="button"
                      className="button compact"
                      onClick={() => setRemoving(a)}
                    >
                      Remove
                    </button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {removing && (
        <ReasonDialog
          heading={`Remove ${removing.role} from ${people.get(removing.user_id)?.name ?? "this person"}?`}
          body="Their permissions from this assignment stop immediately. The assignment stays in their history."
          action="Remove role"
          onCancel={() => setRemoving(null)}
          onConfirm={async (reason) => {
            await api("assignments/revoke", okSchema, {
              id: removing.id,
              reason,
            });
            setRemoving(null);
            await refresh();
          }}
        />
      )}
    </div>
  );
}

function PeopleTab({
  data,
  refresh,
}: {
  data: RolesData;
  refresh: () => Promise<void>;
}) {
  const [query, setQuery] = useState("");
  const [show, setShow] = useState<"current" | "all">("current");
  const [adding, setAdding] = useState(false);
  const people = new Map(data.users.map((u) => [u.id, u]));
  const search = query.trim().toLowerCase();
  const rows = data.assignments.filter((a) => {
    if (show === "current" && a.status !== "active" && a.status !== "scheduled")
      return false;
    if (!search) return true;
    const person = people.get(a.user_id);
    return `${person?.name ?? ""} ${person?.username ?? ""} ${a.role} ${a.scope}`
      .toLowerCase()
      .includes(search);
  });
  return (
    <div className="people-tab">
      <div className="permission-tools">
        <label className="search-box permission-search">
          <Search size={16} aria-hidden />
          <input
            type="search"
            placeholder="Search people, roles or scopes"
            aria-label="Search assignments"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <label className="field inline-field">
          Show
          <select
            value={show}
            onChange={(e) => setShow(e.target.value as "current" | "all")}
          >
            <option value="current">Current and scheduled</option>
            <option value="all">Full history</option>
          </select>
        </label>
        {data.can_assign && data.roles.some((r) => r.can_assign) && (
          <button
            type="button"
            className="button compact"
            onClick={() => setAdding(true)}
          >
            <Plus size={14} aria-hidden /> Add role to someone
          </button>
        )}
      </div>
      {rows.length ? (
        <AssignmentTable data={data} rows={rows} refresh={refresh} />
      ) : (
        <p className="muted">No assignments match.</p>
      )}
      {adding && (
        <AssignDialog
          data={data}
          onClose={() => setAdding(false)}
          refresh={refresh}
        />
      )}
    </div>
  );
}

function CheckerTab({ data }: { data: RolesData }) {
  const { label, byKey } = useCatalogue(data.catalogue);
  const [user, setUser] = useState(0);
  const [area, setArea] = useState(0);
  const [focus, setFocus] = useState("");
  const [result, setResult] = useState<z.infer<typeof explainSchema> | null>(
    null,
  );
  const [error, setError] = useState("");

  async function check(nextUser = user, nextArea = area) {
    if (!nextUser || !nextArea) return;
    try {
      setResult(
        await api(
          `permissions?area=${nextArea}&user=${nextUser}`,
          explainSchema,
        ),
      );
      setError("");
    } catch (e) {
      setResult(null);
      setError(errorText(e));
    }
  }

  const verdict = (() => {
    if (!result || !focus) return null;
    if (result.bypass)
      return `Allowed: ${result.owner ? "the portal owner" : "Administrator"} has every permission.`;
    let reason = "";
    for (const stage of result.stages) {
      if (stage.stage === "base")
        reason = stage.permissions?.includes(focus)
          ? `granted by ${stage.roles?.length ? stage.roles.join(", ") : "a role"}`
          : "not in any of their roles here";
      else if (stage.denies?.includes(focus))
        reason = `denied by the ${stage.stage} override`;
      if (stage.stage !== "base" && stage.allows?.includes(focus))
        reason = `allowed by the ${stage.stage} override`;
    }
    return `${result.permissions.includes(focus) ? "Allowed" : "Not allowed"}: ${reason}.`;
  })();

  const stageTitles: Record<string, string> = {
    base: "1. Their roles in this scope",
    baseline: "2. Signed-in baseline override",
    roles: "3. Role overrides",
    member: "4. Personal override",
  };

  return (
    <div className="checker-tab">
      <div className="checker-controls">
        <Picker
          label="Person"
          nodes={groupedOptions(
            data.users.map((u) => ({
              id: u.id,
              label: `${u.name} (${u.username})`,
            })),
          )}
          selected={singleValue(user)}
          onChange={([id]) => {
            setUser(Number(id));
            void check(Number(id), area);
          }}
        />
        <Picker
          label="Area"
          nodes={groupedOptions(
            data.areas.map((a) => ({
              id: a.id,
              label: `${a.name} · ${a.scope}`,
              path: [a.category],
            })),
          )}
          selected={singleValue(area)}
          onChange={([id]) => {
            setArea(Number(id));
            void check(user, Number(id));
          }}
        />
        <label className="field">
          Permission (optional)
          <select value={focus} onChange={(e) => setFocus(e.target.value)}>
            <option value="">Show everything</option>
            {data.catalogue.map((entry) => (
              <option key={entry.key} value={entry.key}>
                {entry.group}: {entry.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {!result && !error && (
        <p className="muted">
          Choose a person and an area to see how each step decides their
          permissions.
        </p>
      )}
      {result && (
        <div className="checker-result">
          <h3>
            {result.person} in {result.area.name} · {result.area.scope}
          </h3>
          {verdict && (
            <p className="notice" role="status">
              {verdict}
            </p>
          )}
          {result.bypass ? (
            <p>
              {result.owner ? "The portal owner" : "Administrator"} skips every
              override and holds all {result.permissions.length} permissions.
            </p>
          ) : (
            <ol className="checker-stages">
              {result.stages.map((stage) => (
                <li key={stage.stage}>
                  <strong>{stageTitles[stage.stage] ?? stage.stage}</strong>
                  {stage.stage === "base" ? (
                    <p className="muted small">
                      {stage.roles?.length
                        ? `From ${stage.roles.join(", ")}: ${stage.permissions?.length ?? 0} permissions.`
                        : "No role applies to this area's scope."}
                    </p>
                  ) : (
                    <p className="muted small">
                      {stage.allows?.length || stage.denies?.length ? (
                        <>
                          {stage.denies?.length
                            ? `Denies ${stage.denies.map(label).join(", ")}. `
                            : ""}
                          {stage.allows?.length
                            ? `Allows ${stage.allows.map(label).join(", ")}.`
                            : ""}
                        </>
                      ) : (
                        `Nothing set${stage.source ? ` on this ${stage.source}` : ""}.`
                      )}
                    </p>
                  )}
                </li>
              ))}
            </ol>
          )}
          {result.not_counted.length > 0 && (
            <div className="notice">
              <strong>Not counted right now</strong>
              <ul>
                {result.not_counted.map((a) => (
                  <li key={`${a.role}-${a.scope}-${a.starts}`}>
                    {a.role} · {a.scope}:{" "}
                    {a.status === "scheduled"
                      ? `scheduled, starts ${dateTimeLabel(a.starts, data.time_zone)}`
                      : `ended ${dateTimeLabel(a.ends ?? a.starts, data.time_zone)}`}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <p className="muted small">
            {result.synced
              ? `This area follows the ${result.area.category} category's overrides.`
              : "This area has its own overrides."}
          </p>
          <h4>Final permissions · {result.permissions.length}</h4>
          <div className="capability-list">
            {result.permissions.map((key) => (
              <span key={key} title={byKey.get(key)?.description}>
                {label(key)}
              </span>
            ))}
            {!result.permissions.length && <span>None</span>}
          </div>
        </div>
      )}
    </div>
  );
}

const ACTION_LABELS: Record<string, string> = {
  "role.save": "Saved role",
  "role.move": "Reordered role",
  "role.delete": "Deleted role",
  "role.archive": "Deleted role (kept in history)",
  "role.assign": "Gave role",
  "role.revoke": "Removed role",
  "overwrite.save": "Changed override",
  "area.sync": "Changed area sync",
  "accounts.domains": "Changed email domains",
};

function ActivityTab({ data }: { data: RolesData }) {
  const { label } = useCatalogue(data.catalogue);
  const [rows, setRows] = useState<z.infer<typeof auditSchema> | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      setRows(await api("audit", auditSchema));
      setError("");
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  if (error) return <LoadError message={error} retry={load} />;
  if (!rows) return <p className="muted">Loading activity…</p>;

  function summary(details: Record<string, unknown>) {
    const text = (value: unknown) => (typeof value === "string" ? value : "");
    const before = details.before as { capabilities?: string[] } | null;
    const after = details.after as { capabilities?: string[] } | null;
    const parts = [
      text(details.role),
      text(details.person) && `for ${text(details.person)}`,
      text(details.scope) && `in ${text(details.scope)}`,
      text(details.area) && `in ${text(details.area)}`,
      text(details.applies_to) && `for ${text(details.applies_to)}`,
    ].filter(Boolean);
    if (after?.capabilities) {
      const old = new Set(before?.capabilities ?? []);
      const now = new Set(after.capabilities);
      const added = [...now].filter((k) => !old.has(k)).map(label);
      const removed = [...old].filter((k) => !now.has(k)).map(label);
      if (added.length) parts.push(`added ${added.join(", ")}`);
      if (removed.length) parts.push(`removed ${removed.join(", ")}`);
    }
    return parts.join(" · ");
  }

  return (
    <div
      className="table-wrap"
      role="region"
      aria-label="Activity log"
      tabIndex={0}
    >
      <table className="assignment-table activity-table">
        <thead>
          <tr>
            <th>When</th>
            <th>Who</th>
            <th>What</th>
            <th>Reason</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <td className="nowrap">{dateTimeLabel(row.at)}</td>
              <td>{row.actor}</td>
              <td>
                <div>{ACTION_LABELS[row.action] ?? row.action}</div>
                <div className="muted small">{summary(row.details)}</div>
              </td>
              <td className="small">{row.reason}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
