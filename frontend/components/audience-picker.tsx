"use client";

import { useEffect, useId, useState } from "react";
import { z } from "zod";
import { api } from "../lib/api";
import {
  audienceCountSchema,
  audienceNodeSchema,
  offered,
  students,
  type AudienceKind,
  type AudienceNode,
} from "../lib/audiences";
import type { ScopeNode } from "../lib/management";
import { onReturn } from "../lib/saved";
import { Picker, singleValue, type PickerNode } from "./picker";

function loadAudiences(kind: AudienceKind) {
  return api(
    `audiences?kind=${encodeURIComponent(kind)}`,
    z.array(audienceNodeSchema),
  );
}

function countAudience(kind: AudienceKind, keys: string[]) {
  const query = keys.map((key) => `&key=${encodeURIComponent(key)}`).join("");
  return api(
    `audiences/count?kind=${encodeURIComponent(kind)}${query}`,
    audienceCountSchema,
  );
}

function pickerNodes(nodes: AudienceNode[]): PickerNode[] {
  return nodes.map((node) => ({
    value: node.key ?? undefined,
    label: node.label,
    summary: node.summary,
    hint: node.key ? students(node.count) : undefined,
    children: pickerNodes(node.children),
  }));
}

/**
 * Who receives a post, form, poll or meeting. Django builds the tree for the kind and limits it to
 * audiences this person may publish to; checking a parent includes everything inside it.
 */
export function AudiencePicker({
  kind,
  value,
  onChange,
  fixed,
  error,
  label = "Audience",
}: {
  kind: AudienceKind;
  value: string[];
  onChange: (keys: string[]) => void;
  /** A saved audience that can no longer change, shown read-only. */
  fixed?: string;
  error?: string;
  label?: string;
}) {
  const id = useId();
  const [tree, setTree] = useState<{ kind: string; nodes: AudienceNode[] }>();
  const [loadError, setLoadError] = useState("");
  // How many students a selection reaches, or why it cannot be used.
  const [reach, setReach] = useState<{
    key: string;
    count: number;
    problem: string;
  }>();
  // What is left of a selection that named audiences this person cannot choose.
  const [reduced, setReduced] = useState<string>();
  // Counts up to ask again after the portal could not be reached.
  const [round, setRound] = useState(0);
  const again = () => setRound((count) => count + 1);
  const selection = value.join("|");

  useEffect(() => {
    if (fixed !== undefined) return;
    let current = true;
    setLoadError("");
    loadAudiences(kind)
      .then((nodes) => current && setTree({ kind, nodes }))
      .catch(
        (e) =>
          current &&
          setLoadError(
            e instanceof Error ? e.message : "Unable to load audiences.",
          ),
      );
    return () => {
      current = false;
    };
  }, [kind, fixed, round]);

  const nodes = tree?.kind === kind ? pickerNodes(tree.nodes) : [];
  // A key that is not in the tree has no row to untick, so it would block saving for good.
  useEffect(() => {
    if (fixed !== undefined || tree?.kind !== kind || !selection) return;
    const kept = offered(tree.nodes, value);
    if (kept.length === value.length) return;
    setReduced(kept.join("|"));
    onChange(kept);
  }, [tree, kind, selection, fixed]);

  useEffect(() => {
    if (fixed !== undefined || !selection) return;
    let current = true;
    const timer = setTimeout(() => {
      countAudience(kind, selection.split("|"))
        .then(
          ({ count }) =>
            current && setReach({ key: kind + selection, count, problem: "" }),
        )
        .catch(
          (e) =>
            current &&
            setReach({
              key: kind + selection,
              count: 0,
              problem:
                e instanceof Error ? e.message : "Unable to count students.",
            }),
        );
    }, 200);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [kind, selection, fixed, round]);
  const failed = !!loadError || !!reach?.problem;
  useEffect(() => (failed ? onReturn(again) : undefined), [failed]);

  if (fixed !== undefined) {
    return (
      <div className="audience-field">
        <div className="field portal-picker">
          <span>{label}</span>
          <p className="picker-trigger" aria-disabled="true">
            {fixed || "Saved audience"}
          </p>
        </div>
        <p className="field-note">
          {kind === "form"
            ? "A form keeps its audience. Create a new form to reach different students."
            : "A post keeps its audience. Create a new post to reach different students."}
        </p>
      </div>
    );
  }
  const counted = reach?.key === kind + selection ? reach : undefined;
  const message =
    error ||
    loadError ||
    (value.length > 0 && counted?.problem) ||
    (tree?.kind === kind && !nodes.length
      ? "You cannot publish this to any audience."
      : "");
  const noteId = `${id}-note`;
  return (
    <div className="audience-field">
      <Picker
        label={label}
        nodes={nodes}
        selected={value}
        onChange={onChange}
        multiple
        disabled={!nodes.length}
        placeholder={
          kind === "subject"
            ? "Choose a subject, batch or lab group"
            : "Choose who receives this"
        }
        invalid={!!message}
        describedBy={noteId}
      />
      {message ? (
        <p id={noteId} className="field-error" role="alert">
          {message}{" "}
          {loadError && !error && (
            <button type="button" className="text-button" onClick={again}>
              Try again
            </button>
          )}
        </p>
      ) : (
        <p id={noteId} className="field-note" aria-live="polite">
          {!value.length
            ? "Nothing is selected yet."
            : counted
              ? `Reaches ${students(counted.count)} today.`
              : "Counting students…"}
        </p>
      )}
      {reduced === selection && (
        <p className="field-note" role="status">
          Some of the students this was for cannot be chosen, for example a
          batch of an earlier year. They were left out. Check who it is for.
        </p>
      )}
    </div>
  );
}

export function scopeNodes(nodes: ScopeNode[]): PickerNode[] {
  return nodes.map((node) => ({
    value: node.id ? String(node.id) : undefined,
    label: node.label,
    summary: node.summary,
    children: scopeNodes(node.children),
  }));
}

function findScope(nodes: ScopeNode[], id: number): ScopeNode | undefined {
  for (const node of nodes) {
    const found = node.id === id ? node : findScope(node.children, id);
    if (found) return found;
  }
}

export type Place = { scope: number; section: string };

/** One place in the college, then the section of content there. */
export function ScopeSection({
  tree,
  value,
  onChange,
}: {
  tree: ScopeNode[];
  value: Place;
  onChange: (place: Place) => void;
}) {
  const sections = findScope(tree, value.scope)?.sections ?? [];
  return (
    <>
      <Picker
        label="Scope"
        placeholder="Choose a scope"
        nodes={scopeNodes(tree)}
        selected={singleValue(value.scope)}
        onChange={([id]) => {
          const scope = Number(id);
          const offered = findScope(tree, scope)?.sections ?? [];
          onChange({
            scope,
            section: offered.includes(value.section)
              ? value.section
              : (offered[0] ?? ""),
          });
        }}
      />
      <label className="field">
        Section
        <select
          value={value.section}
          disabled={!sections.length}
          onChange={(e) =>
            onChange({ scope: value.scope, section: e.target.value })
          }
        >
          {!sections.length && <option value="">Choose a scope first</option>}
          {sections.map((section) => (
            <option key={section}>{section}</option>
          ))}
        </select>
      </label>
    </>
  );
}
