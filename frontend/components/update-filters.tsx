import { useId, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { ArrowDownUp, Search, SlidersHorizontal } from "lucide-react";
import type { Post } from "../lib/api";
import type { ReadingNode } from "../lib/audiences";
import {
  updatePortalLocation,
  updatePortalParams,
} from "../lib/portal-location";
import { Picker, type PickerNode } from "./picker";

const filterKeys = ["for", "from", "to", "topic", "tag-mode"];

const sortOptions = [
  { value: "newest", label: "Newest first" },
  { value: "oldest", label: "Oldest first" },
  { value: "title", label: "Title A–Z" },
] as const;

/** What these pages need to know of a post or a form to search, filter and sort it. */
export type Listed = Pick<
  Post,
  | "kind"
  | "title"
  | "description"
  | "summary"
  | "body"
  | "topics"
  | "audience_keys"
  | "published_at"
  | "effective_at"
>;

/** These pages list posts by the day they were posted, with search and sort beside the title. */
export const listsByDay = (kind: string) =>
  kind === "general" || kind === "subject" || kind === "forms";

function readFilters(params: URLSearchParams, kind: string) {
  return {
    query: params.get("q") ?? "",
    audience: params.get("for") ?? "",
    type: params.get("type") ?? "",
    from: params.get("from") ?? "",
    to: params.get("to") ?? "",
    topics: params.getAll("topic"),
    exclude: params.get("tag-mode") === "exclude",
    sort:
      sortOptions.find(({ value }) => value === params.get("sort"))?.value ??
      "newest",
  };
}

// Date inputs and the dates shown on posts both use the reader's local day.
const localDate = new Intl.DateTimeFormat("sv-SE", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

function updateDate(post: Listed, kind: string) {
  return listsByDay(kind)
    ? (post.published_at ?? post.effective_at)
    : post.effective_at;
}

/** For each audience, the audiences whose posts concern it: itself, what contains it, what is inside. */
function relatedAudiences(tree: ReadingNode[]) {
  const related = new Map<string, Set<string>>();
  function visit(node: ReadingNode, outer: string[]): string[] {
    const path = node.key ? [...outer, node.key] : outer;
    const inside = node.children.flatMap((child) => visit(child, path));
    if (!node.key) return inside;
    related.set(node.key, new Set([...path, ...inside]));
    return [node.key, ...inside];
  }
  tree.forEach((node) => visit(node, []));
  return related;
}

function concerns(
  post: Listed,
  audience: string,
  related: Map<string, Set<string>>,
) {
  return post.audience_keys.some(
    (key) => key === audience || related.get(audience)?.has(key),
  );
}

/** The audiences that listed posts concern, or nothing when no choice would shorten the list. */
function audienceChoices(posts: Listed[], tree: ReadingNode[]) {
  const related = relatedAudiences(tree);
  let narrows = false;
  function prune(nodes: ReadingNode[]): PickerNode[] {
    return nodes.flatMap((node) => {
      const count = node.key
        ? posts.filter((post) => concerns(post, node.key!, related)).length
        : 0;
      const children = prune(node.children);
      if (!count && !children.length) return [];
      if (count && count < posts.length) narrows = true;
      // "All audiences" already stands for the whole college.
      if (node.key === "college") return children;
      return [
        {
          label: node.label,
          summary: node.summary,
          value: count ? node.key! : undefined,
          children,
        },
      ];
    });
  }
  const nodes = prune(tree);
  const only = nodes.length === 1 && !nodes[0].value ? nodes[0] : null;
  return narrows ? (only?.children ?? nodes) : [];
}

export function filterUpdates<T extends Listed>(
  posts: T[],
  params: URLSearchParams,
  kind: string,
  tree: ReadingNode[],
) {
  const related = relatedAudiences(tree);
  const { query, audience, type, from, to, topics, exclude, sort } =
    readFilters(params, kind);
  const term = query.trim().toLowerCase();
  return posts
    .filter((post) => {
      const date =
        from || to ? localDate.format(new Date(updateDate(post, kind))) : "";
      const matchesTopic = post.topics.some(({ id }) => topics.includes(id));
      return (
        (!term ||
          `${post.title} ${post.description} ${post.summary} ${post.body}`
            .toLowerCase()
            .includes(term)) &&
        (!audience || concerns(post, audience, related)) &&
        (!type || type === "todo" || post.kind === type) &&
        (!from || date >= from) &&
        (!to || date <= to) &&
        (!topics.length || matchesTopic !== exclude)
      );
    })
    .sort((first, second) => {
      if (sort === "title") return first.title.localeCompare(second.title);
      const order =
        Date.parse(updateDate(first, kind)) -
        Date.parse(updateDate(second, kind));
      return sort === "oldest" ? order : -order;
    });
}

export function UpdateFilters({
  posts,
  tree,
  params,
  kind,
}: {
  posts: Listed[];
  tree: ReadingNode[];
  params: URLSearchParams;
  kind: string;
}) {
  const things = kind === "forms" ? "forms" : "updates";
  const id = useId();
  const panel = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  // On a phone these pages show search as an icon until it is used.
  const [searching, setSearching] = useState(false);
  const [categoryQuery, setCategoryQuery] = useState("");
  const filters = readFilters(params, kind);
  const [audience, setAudience] = useState(filters.audience);
  const choices = audienceChoices(posts, tree);
  const topics = Array.from(
    new Map(
      posts.flatMap((post) => post.topics.map((topic) => [topic.id, topic])),
    ).values(),
  ).sort((first, second) => first.label.localeCompare(second.label));
  const categoryTerm = categoryQuery.trim().toLowerCase();
  const matchingTopics = new Set(
    topics
      .filter((topic) => topic.label.toLowerCase().includes(categoryTerm))
      .map((topic) => topic.id),
  );
  const count =
    Number(!!filters.audience) +
    Number(!!(filters.from || filters.to)) +
    Number(!!filters.topics.length);

  function apply(form: HTMLFormElement) {
    const data = new FormData(form);
    const from = String(data.get("from") ?? "");
    const to = String(data.get("to") ?? "");
    if (from && to && from > to) {
      const end = form.elements.namedItem("to");
      if (end instanceof HTMLInputElement) {
        end.setCustomValidity("Choose an end date on or after the start date.");
        end.reportValidity();
      }
      return;
    }
    const url = new URL(window.location.href);
    for (const key of filterKeys) {
      url.searchParams.delete(key);
      for (const value of data.getAll(key)) {
        if (
          !value ||
          (key === "tag-mode" && (value !== "exclude" || !data.has("topic")))
        )
          continue;
        url.searchParams.append(key, String(value));
      }
    }
    const sort = data.get("sort");
    if (sort === "newest") url.searchParams.delete("sort");
    else if (sort) url.searchParams.set("sort", String(sort));
    updatePortalLocation(url);
    panel.current?.hidePopover();
    trigger.current?.focus();
  }

  return (
    <div className="filter-bar updates-toolbar">
      {listsByDay(kind) && (
        <button
          type="button"
          className="icon-button search-toggle"
          aria-label="Search"
          aria-expanded={searching || !!filters.query}
          onClick={() => {
            const show = !(searching || filters.query);
            if (!show) updatePortalParams({ q: null }, true);
            flushSync(() => setSearching(show));
            if (show) search.current?.focus();
          }}
        >
          <Search size={20} aria-hidden="true" />
        </button>
      )}
      <label
        className={`search-box${searching || filters.query ? " in-use" : ""}`}
      >
        <Search size={18} aria-hidden="true" />
        <input
          ref={search}
          aria-label={`Search ${things}`}
          placeholder={`Search ${things}…`}
          value={filters.query}
          onChange={(event) =>
            updatePortalParams({ q: event.target.value }, true)
          }
        />
      </label>
      <button
        className="button filters-button"
        type="button"
        ref={trigger}
        popoverTarget={id}
        aria-expanded={open}
      >
        <SlidersHorizontal size={16} aria-hidden="true" />
        <span className="filters-label">Filters</span>
        {count > 0 && <span>({count})</span>}
      </button>
      <div
        id={id}
        ref={panel}
        className="updates-filter-panel"
        popover="auto"
        role="region"
        aria-label="Update filters"
        onToggle={(event) => {
          setOpen(event.newState === "open");
          setCategoryQuery("");
          setAudience(filters.audience);
          if (event.newState === "closed") {
            event.currentTarget.querySelector("form")?.reset();
            event.currentTarget
              .querySelector<HTMLInputElement>('input[name="to"]')
              ?.setCustomValidity("");
          }
        }}
      >
        <form
          key={JSON.stringify([
            filters.audience,
            filters.from,
            filters.to,
            filters.topics,
            filters.exclude,
            filters.sort,
          ])}
          onSubmit={(event) => {
            event.preventDefault();
            apply(event.currentTarget);
          }}
          onChange={(event) => {
            const end = event.currentTarget.elements.namedItem("to");
            if (end instanceof HTMLInputElement) end.setCustomValidity("");
          }}
        >
          {(choices.length > 0 || filters.audience) && (
            <>
              <input type="hidden" name="for" value={audience} />
              <Picker
                label={`Show ${kind === "forms" ? "forms" : "posts"} for`}
                nodes={[{ value: "all", label: "All audiences" }, ...choices]}
                selected={[audience || "all"]}
                onChange={([value]) =>
                  setAudience(value === "all" ? "" : value)
                }
              />
            </>
          )}
          {listsByDay(kind) && (
            <label className="field phone-only">
              Sort by
              <select name="sort" defaultValue={filters.sort}>
                {sortOptions.map(({ value, label }) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          )}
          <fieldset className="update-filter-fields">
            <legend>
              {listsByDay(kind) ? "Posted date" : "Effective date"}
            </legend>
            <div className="update-filter-dates">
              <label className="field">
                From
                <input type="date" name="from" defaultValue={filters.from} />
              </label>
              <label className="field">
                To
                <input type="date" name="to" defaultValue={filters.to} />
              </label>
            </div>
          </fieldset>
          {topics.length > 0 && (
            <fieldset className="update-filter-fields">
              <legend>Categories</legend>
              <div className="category-filter-mode">
                <label>
                  <input
                    type="radio"
                    name="tag-mode"
                    value="include"
                    defaultChecked={!filters.exclude}
                  />
                  Include
                </label>
                <label>
                  <input
                    type="radio"
                    name="tag-mode"
                    value="exclude"
                    defaultChecked={filters.exclude}
                  />
                  Exclude
                </label>
              </div>
              <input
                type="search"
                aria-label="Search categories"
                placeholder="Search categories…"
                value={categoryQuery}
                onChange={(event) => setCategoryQuery(event.target.value)}
              />
              <div className="update-filter-topics">
                {topics.map((topic) => (
                  <label key={topic.id} hidden={!matchingTopics.has(topic.id)}>
                    <input
                      type="checkbox"
                      name="topic"
                      value={topic.id}
                      defaultChecked={filters.topics.includes(topic.id)}
                    />
                    <span className={`badge ${kind}`}>{topic.label}</span>
                  </label>
                ))}
                {!matchingTopics.size && (
                  <p className="muted small">No matching categories.</p>
                )}
              </div>
            </fieldset>
          )}
          <div className="update-filter-actions">
            <button
              type="button"
              className="text-button"
              onClick={() => {
                const url = new URL(window.location.href);
                for (const key of filterKeys) url.searchParams.delete(key);
                panel.current?.querySelector("form")?.reset();
                updatePortalLocation(url);
                panel.current?.hidePopover();
                trigger.current?.focus();
              }}
            >
              Clear filters
            </button>
            <button type="submit" className="button primary">
              Apply filters
            </button>
          </div>
        </form>
      </div>
      <label className="updates-sort">
        <ArrowDownUp size={16} aria-hidden="true" />
        <select
          aria-label={`Sort ${things}`}
          value={filters.sort}
          onChange={(event) =>
            updatePortalParams({
              sort: event.target.value === "newest" ? null : event.target.value,
            })
          }
        >
          {sortOptions.map(({ value, label }) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}
