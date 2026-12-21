import { useId, useRef, useState } from "react";
import { ArrowDownUp, Search, SlidersHorizontal } from "lucide-react";
import { areaLabel, type Post, type Session } from "../lib/api";
import {
  updatePortalLocation,
  updatePortalParams,
} from "../lib/portal-location";

const filterKeys = [
  "area",
  "audience",
  "type",
  "from",
  "to",
  "topic",
  "tag-mode",
];

const sortOptions = [
  { value: "newest", label: "Newest first" },
  { value: "oldest", label: "Oldest first" },
  { value: "title", label: "Title A–Z" },
] as const;

function readFilters(params: URLSearchParams) {
  return {
    query: params.get("q") ?? "",
    area: params.get("area") ?? "",
    audience: params.get("audience") ?? "",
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

function updateDate(post: Post, kind: string) {
  return kind === "general"
    ? (post.published_at ?? post.effective_at)
    : post.effective_at;
}

export function filterUpdates(
  posts: Post[],
  params: URLSearchParams,
  kind: string,
) {
  const { query, area, audience, type, from, to, topics, exclude, sort } =
    readFilters(params);
  const term = query.trim().toLowerCase();
  return posts
    .filter((post) => {
      const date =
        from || to ? localDate.format(new Date(updateDate(post, kind))) : "";
      const matchesTopic = post.topics.some(({ id }) => topics.includes(id));
      return (
        (!term ||
          `${post.title} ${post.summary} ${post.body}`
            .toLowerCase()
            .includes(term)) &&
        (!area || String(post.area_id) === area) &&
        (!audience || String(post.scope_id) === audience) &&
        (!type || post.kind === type) &&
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
  areas,
  params,
  kind,
}: {
  posts: Post[];
  areas: Session["areas"];
  params: URLSearchParams;
  kind: string;
}) {
  const id = useId();
  const panel = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [categoryQuery, setCategoryQuery] = useState("");
  const filters = readFilters(params);
  const groupedAudience = kind === "general";
  const audienceKey = groupedAudience ? "audience" : "area";
  const audienceOptions = groupedAudience
    ? Array.from(new Map(posts.map((post) => [post.scope_id, post.area_audience])))
    : areas
        .filter((area) => posts.some((post) => post.area_id === area.id))
        .map(
          (area) =>
            [area.id, kind === "inbox" ? areaLabel(area) : area.scope] as const,
        );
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
  const selected = filters[audienceKey];
  const selectedArea =
    audienceOptions.length === 1 && selected === String(audienceOptions[0][0])
      ? ""
      : selected;
  const count =
    Number(!!(selectedArea || (groupedAudience && filters.area))) +
    Number(!!(filters.from || filters.to)) +
    Number(!!filters.topics.length) +
    Number(!!filters.type);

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
    updatePortalLocation(url);
    panel.current?.hidePopover();
    trigger.current?.focus();
  }

  return (
    <div className="filter-bar updates-toolbar">
      <label className="search-box">
        <Search size={18} aria-hidden="true" />
        <input
          aria-label="Search updates"
          placeholder={
            kind === "policy" ? "Search policies…" : "Search updates…"
          }
          value={filters.query}
          onChange={(event) =>
            updatePortalParams({ q: event.target.value }, true)
          }
        />
      </label>
      <button
        className="button"
        type="button"
        ref={trigger}
        popoverTarget={id}
        aria-expanded={open}
      >
        <SlidersHorizontal size={16} aria-hidden="true" />
        Filters{count > 0 && ` (${count})`}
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
            selectedArea,
            filters.type,
            filters.from,
            filters.to,
            filters.topics,
            filters.exclude,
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
          {audienceOptions.length > 0 && (
            <label className="field">
              Audience
              <select name={audienceKey} defaultValue={selectedArea}>
                <option value="">All audiences</option>
                {audienceOptions.length > 1 &&
                  audienceOptions.map(([id, label]) => (
                    <option key={id} value={id}>
                      {label}
                    </option>
                  ))}
              </select>
            </label>
          )}
          {groupedAudience && (
            <label className="field update-filter-type">
              Notice type
              <select name="type" defaultValue={filters.type}>
                <option value="">All types</option>
                <option value="general">Staff announcements</option>
                <option value="policy">Policy notices</option>
                <option value="exam">Exam notices</option>
              </select>
            </label>
          )}
          <fieldset className="update-filter-fields">
            <legend>
              {groupedAudience ? "Posted date" : "Effective date"}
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
          aria-label="Sort updates"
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
