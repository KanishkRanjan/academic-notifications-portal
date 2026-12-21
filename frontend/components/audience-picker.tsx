"use client";

import { useEffect, useId, useState } from "react";
import { z } from "zod";
import { api } from "../lib/api";
import {
  audienceCountSchema,
  audienceNodeSchema,
  students,
  type AudienceKind,
  type AudienceNode,
} from "../lib/audiences";
import { Picker, type PickerNode } from "./picker";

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
  const [tree, setTree] = useState<{ kind: string; nodes: PickerNode[] }>();
  const [loadError, setLoadError] = useState("");
  const [reach, setReach] = useState<{ key: string; count: number }>();
  const selection = value.join("|");

  useEffect(() => {
    if (fixed !== undefined) return;
    let current = true;
    loadAudiences(kind)
      .then((nodes) => current && setTree({ kind, nodes: pickerNodes(nodes) }))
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
  }, [kind, fixed]);

  useEffect(() => {
    if (fixed !== undefined || !selection) return;
    let current = true;
    const timer = setTimeout(() => {
      countAudience(kind, selection.split("|"))
        .then(
          ({ count }) => current && setReach({ key: kind + selection, count }),
        )
        .catch(() => current && setReach(undefined));
    }, 200);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [kind, selection, fixed]);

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
          A post keeps its audience. Create a new post to reach different
          students.
        </p>
      </div>
    );
  }
  const nodes = tree?.kind === kind ? tree.nodes : [];
  const message =
    error ||
    loadError ||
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
        multiple={kind !== "timetable"}
        disabled={!nodes.length}
        placeholder={
          kind === "timetable"
            ? "Choose a batch"
            : kind === "subject"
              ? "Choose a subject, batch or lab group"
              : "Choose who receives this"
        }
        invalid={!!message}
        describedBy={noteId}
      />
      {message ? (
        <p id={noteId} className="field-error" role="alert">
          {message}
        </p>
      ) : (
        <p id={noteId} className="field-note" aria-live="polite">
          {!value.length
            ? "Nothing is selected yet."
            : reach?.key === kind + selection
              ? `Reaches ${students(reach.count)} today.`
              : "Counting students…"}
        </p>
      )}
    </div>
  );
}
