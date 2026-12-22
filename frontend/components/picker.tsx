"use client";

import { useId, useRef, useState, type RefObject } from "react";
import { Check, ChevronDown, ChevronRight } from "lucide-react";
import type { AcademicData } from "../lib/academic";

export type PickerNode = {
  label: string;
  value?: string;
  summary?: string;
  /** Muted text after the label, such as a student count. */
  hint?: string;
  children?: PickerNode[];
};

function descendants(node: PickerNode): PickerNode[] {
  return [node, ...(node.children ?? []).flatMap(descendants)];
}

export function Picker({
  label,
  nodes,
  selected,
  onChange,
  multiple = false,
  disabled = false,
  placeholder = "Choose…",
  triggerRef,
  invalid = false,
  describedBy,
}: {
  label: string;
  nodes: PickerNode[];
  selected: string[];
  onChange: (values: string[]) => void;
  multiple?: boolean;
  disabled?: boolean;
  placeholder?: string;
  triggerRef?: RefObject<HTMLButtonElement | null>;
  invalid?: boolean;
  describedBy?: string;
}) {
  const id = useId();
  const defaultTrigger = useRef<HTMLButtonElement>(null);
  const trigger = triggerRef ?? defaultTrigger;
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [expanded, setExpanded] = useState<string[]>([]);
  const search = query.trim().toLowerCase();
  const picked = new Set(selected);
  const summary = nodes
    .flatMap(descendants)
    .filter((node) => node.value && picked.has(node.value))
    .map((node) => node.summary ?? node.label)
    .join(", ");

  /** Paths of every branch that contains a selected option, so opening shows the selection. */
  function selectionPaths(items: PickerNode[], parent = ""): string[] {
    return items.flatMap((node) => {
      const path = parent + "/" + (node.value ?? node.label);
      const children = node.children ?? [];
      const inside = children
        .flatMap(descendants)
        .some((item) => item.value && picked.has(item.value));
      return inside ? [path, ...selectionPaths(children, path)] : [];
    });
  }

  function close() {
    setOpen(false);
    setQuery("");
    trigger.current?.focus();
  }

  function choose(node: PickerNode) {
    const { value } = node;
    if (!value) return;
    if (!multiple) {
      onChange([value]);
      close();
      return;
    }
    const branch = descendants(node).map((item) => item.value);
    onChange(
      picked.has(value)
        ? selected.filter((id) => id !== value)
        : [...selected.filter((id) => !branch.includes(id)), value],
    );
  }

  // In a tree, rows without an expand button keep its space, so every level steps in evenly.
  const aligned = nodes.some((node) => node.children?.length);

  function matches(node: PickerNode): boolean {
    return (node.summary ?? node.label).toLowerCase().includes(search);
  }

  function render(
    items: PickerNode[],
    parent = "",
    inherited = false,
    showAll = !search,
  ) {
    return items.map((node) => {
      const path = parent + "/" + (node.value ?? node.label);
      const children = node.children ?? [];
      const showBranch = showAll || matches(node);
      const hasMatch =
        showBranch || children.flatMap(descendants).some(matches);
      if (!hasMatch) return null;
      const branchOpen = !!search || expanded.includes(path);
      const selected = !!node.value && picked.has(node.value);
      const pickedInside = children
        .flatMap(descendants)
        .filter((item) => item.value && picked.has(item.value)).length;
      const partly = !selected && !inherited && pickedInside > 0;
      // In a single choice the picked row covers what is inside it, and each row stays pickable.
      const included = !multiple && inherited && !selected && (
        <span className="picker-hint picker-included">
          <Check size={14} aria-hidden="true" /> Included
        </span>
      );
      return (
        <div key={path} className="picker-node">
          <div className="picker-row">
            {children.length > 0 && (
              <button
                type="button"
                className="picker-expand"
                aria-label={`${branchOpen ? "Collapse" : "Expand"} ${node.label}`}
                aria-expanded={branchOpen}
                disabled={!!search}
                onClick={() =>
                  setExpanded((items) =>
                    items.includes(path)
                      ? items.filter((item) => item !== path)
                      : [...items, path],
                  )
                }
              >
                {branchOpen ? (
                  <ChevronDown size={16} />
                ) : (
                  <ChevronRight size={16} />
                )}
              </button>
            )}
            {!children.length && aligned && (
              <span className="picker-spacer" aria-hidden="true" />
            )}
            {node.value ? (
              multiple ? (
                <label className="picker-option">
                  <input
                    type="checkbox"
                    checked={selected || inherited}
                    disabled={inherited}
                    aria-checked={partly ? "mixed" : selected || inherited}
                    ref={(input) => {
                      if (input) input.indeterminate = partly;
                    }}
                    onChange={() => choose(node)}
                  />
                  <span className="picker-name">{node.label}</span>
                  {node.hint && (
                    <span className="picker-hint">{node.hint}</span>
                  )}
                </label>
              ) : (
                <button
                  type="button"
                  className="picker-option"
                  aria-pressed={selected}
                  onClick={() => choose(node)}
                >
                  <span className="picker-name">{node.label}</span>
                  {node.hint && (
                    <span className="picker-hint">{node.hint}</span>
                  )}
                  {included}
                </button>
              )
            ) : (
              <>
                <span className="picker-group-label">{node.label}</span>
                {included}
              </>
            )}
            {!branchOpen && pickedInside > 0 && !selected && !inherited && (
              <span className="picker-hint">{pickedInside} selected</span>
            )}
          </div>
          {branchOpen && children.length > 0 && (
            <div className="picker-children">
              {render(children, path, inherited || selected, showBranch)}
            </div>
          )}
        </div>
      );
    });
  }

  return (
    <div
      className="field portal-picker"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) {
          setOpen(false);
          setQuery("");
        }
      }}
      onKeyDown={(event) => {
        if (open && event.key === "Escape") {
          // Close only the options, not the dialog or filter panel around them.
          event.preventDefault();
          event.stopPropagation();
          close();
        }
      }}
    >
      <span id={id}>{label}</span>
      <button
        ref={trigger}
        type="button"
        className="picker-trigger"
        disabled={disabled}
        aria-labelledby={`${id} ${id}-value`}
        aria-expanded={open && !disabled}
        aria-controls={id + "-options"}
        aria-invalid={invalid || undefined}
        aria-describedby={describedBy}
        onClick={() => {
          if (open) close();
          else {
            setExpanded((items) =>
              Array.from(
                new Set([
                  ...items,
                  ...selectionPaths(nodes),
                  // A single root, such as College-wide, opens to show what is inside it.
                  ...(nodes.length === 1
                    ? ["/" + (nodes[0].value ?? nodes[0].label)]
                    : []),
                ]),
              ),
            );
            setOpen(true);
          }
        }}
      >
        <span id={id + "-value"}>{summary || placeholder}</span>
        <ChevronDown size={16} aria-hidden="true" />
      </button>
      {open && !disabled && (
        <div
          id={id + "-options"}
          className="picker-panel"
          role="group"
          aria-labelledby={id}
        >
          <input
            type="search"
            aria-label={`Search ${label.toLowerCase()}`}
            placeholder="Search…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              // Searching must not submit the surrounding form.
              if (e.key === "Enter") e.preventDefault();
            }}
          />
          <div className="picker-options">
            {nodes.flatMap(descendants).some(matches) ? (
              render(nodes)
            ) : (
              <p className="muted small">No matching options.</p>
            )}
          </div>
          {multiple && (
            <button type="button" className="button compact" onClick={close}>
              Done
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export function singleValue(value: number) {
  return value ? [String(value)] : [];
}

export function groupedOptions(
  options: { id: number; label: string; path?: string[] }[],
) {
  const root: PickerNode[] = [];
  for (const option of options) {
    let level = root;
    for (const segment of option.path ?? []) {
      let branch = level.find((node) => !node.value && node.label === segment);
      if (!branch) {
        branch = { label: segment, children: [] };
        level.push(branch);
      }
      level = branch.children!;
    }
    level.push({ value: String(option.id), label: option.label });
  }
  return root;
}

export function academicOptions(
  data: AcademicData,
  period: number | null,
  {
    audience = false,
    yearNumber,
    showYear = true,
    selectableYears = false,
  }: {
    audience?: boolean;
    yearNumber?: number;
    showYear?: boolean;
    /** Give years the value `years:<id>`; `batchIds` expands them. */
    selectableYears?: boolean;
  } = {},
): PickerNode[] {
  const years = data.years.filter(
    (year) => !yearNumber || year.number === yearNumber,
  );
  const nodes = years.map((year): PickerNode => {
    const name = `Year ${year.number}`;
    return {
      label: name,
      ...(audience || selectableYears
        ? { value: `years:${year.id}`, summary: `${name} · All batches` }
        : {}),
      children: data.batches
        .filter((batch) => batch.period === period && batch.year === year.id)
        .map((batch) => {
          const label = `${name} · Batch ${batch.name}`;
          return {
            label: `Batch ${batch.name}`,
            summary: label,
            value: audience ? `batches:${batch.id}` : String(batch.id),
            children: audience
              ? batch.labs.map((lab) => ({
                  value: `labs:${lab.id}`,
                  label: lab.name,
                  summary: `${label} · ${lab.name}`,
                }))
              : [],
          };
        }),
    };
  });
  if (!period) return [];
  const available = nodes.filter((node) => audience || node.children?.length);
  return showYear
    ? available
    : available.flatMap((node) => node.children ?? []);
}

/** The batches a selection covers, with each `years:<id>` expanded to its batches in the period. */
export function batchIds(
  data: AcademicData,
  period: number,
  selected: string[],
) {
  return data.batches
    .filter(
      (batch) =>
        batch.period === period &&
        (selected.includes(String(batch.id)) ||
          selected.includes(`years:${batch.year}`)),
    )
    .map((batch) => batch.id);
}
