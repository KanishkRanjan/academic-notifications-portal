"use client";

import { useId, useRef, useState, type RefObject } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { AcademicData } from "../lib/academic";
import { areaLabel, type Session } from "../lib/api";

export type PickerNode = {
  label: string;
  value?: string;
  summary?: string;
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
}: {
  label: string;
  nodes: PickerNode[];
  selected: string[];
  onChange: (values: string[]) => void;
  multiple?: boolean;
  disabled?: boolean;
  placeholder?: string;
  triggerRef?: RefObject<HTMLButtonElement | null>;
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
            {node.value ? (
              multiple ? (
                <label className="picker-option">
                  <input
                    type="checkbox"
                    checked={selected || inherited}
                    disabled={inherited}
                    onChange={() => choose(node)}
                  />
                  {node.label}
                </label>
              ) : (
                <button
                  type="button"
                  className="picker-option"
                  aria-pressed={selected}
                  onClick={() => choose(node)}
                >
                  {node.label}
                </button>
              )
            ) : (
              <span className="picker-group-label">{node.label}</span>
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
        onClick={() => {
          if (open) close();
          else setOpen(true);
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

export function areaOptions(areas: Session["areas"]) {
  return groupedOptions(
    areas.map((area) => ({
      id: area.id,
      label: areaLabel(area),
      path: area.scope_path,
    })),
  );
}

export function academicOptions(
  data: AcademicData,
  period: number | null,
  {
    audience = false,
    yearNumber,
    showYear = true,
  }: { audience?: boolean; yearNumber?: number; showYear?: boolean } = {},
): PickerNode[] {
  const years = data.years.filter(
    (year) => !yearNumber || year.number === yearNumber,
  );
  const nodes = years.map((year): PickerNode => {
    const name = `Year ${year.number}`;
    return {
      label: name,
      ...(audience
        ? { value: `years:${year.id}`, summary: `${name} · All batches` }
        : {}),
      children: data.batches
        .filter((batch) => batch.period === period && batch.year === year.id)
        .map((batch) => {
          const label = `${name} · ${batch.name}`;
          return {
            label: batch.name,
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
