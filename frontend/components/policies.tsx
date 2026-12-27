import { useRef, useState, type CSSProperties, type MouseEvent } from "react";
import { flushSync } from "react-dom";
import { ArrowLeft, ChevronRight, Search } from "lucide-react";
import { dateLabel, type Post, type Session } from "../lib/api";
import type { ReadingNode } from "../lib/audiences";
import { portalPaths } from "../lib/content-navigation";
import {
  plainClick,
  updatePortalLocation,
  updatePortalParams,
} from "../lib/portal-location";
import { opening } from "../lib/post-text";
import { Due, NeedsResponse, nextStep } from "./announcements";
import { PageHeading } from "./interaction";
import {
  CategoryArt,
  categoryColours,
  categoryName,
  inCategory,
  NO_CATEGORY,
  PolicyArt,
  policyColours,
} from "./policy-categories";
import { plural } from "../lib/reports";
import { filterUpdates } from "./update-filters";

const TOPIC_DESCRIPTIONS = new Map([
  ["academic-integrity", "Citations, AI tools and group work"],
  ["attendance", "Classes, labs and approved leave"],
  ["exams-assessment", "Extensions, resits and missed exams"],
  ["clubs", "Student events and room bookings"],
]);
const TOPIC_ORDER = [...TOPIC_DESCRIPTIONS.keys()];
const OTHER_POLICIES = "other-policies:";
const topicOrder = (id: string) => {
  const position = TOPIC_ORDER.indexOf(id);
  return position < 0 ? TOPIC_ORDER.length : position;
};

/** The first thing this reader still has to do on a policy, if anything. */
function nextRequest(post: Post) {
  if (!post.eligible || post.excused) return undefined;
  return post.requests.find((r) => !r.done && !r.closed);
}

function PolicyList({
  policies,
  openPost,
}: {
  policies: Post[];
  openPost: (id: number) => void;
}) {
  return (
    <ul className="policy-list policy-library-list">
      {policies.map((post) => {
        const next = nextRequest(post);
        return (
          <li key={post.id}>
            <a
              href={`${portalPaths.policy}?post=${post.id}`}
              onClick={(event) => plainClick(event, () => openPost(post.id))}
            >
              <span className="policy-title">{post.title}</span>
              {next ? (
                <span className="policy-due">
                  {next.kind === "confirm"
                    ? "Please confirm"
                    : "Please respond"}
                  {next.due && ` by ${dateLabel(next.due)}`}
                </span>
              ) : (
                <time dateTime={post.effective_at}>
                  {dateLabel(post.effective_at)}
                </time>
              )}
              <span className="policy-about">
                {!post.audience_keys.includes("college") && (
                  <strong>{post.audience}. </strong>
                )}
                {post.description || opening(post.body)}
              </span>
              <ChevronRight
                className="policy-row-arrow"
                size={16}
                aria-hidden="true"
              />
            </a>
          </li>
        );
      })}
    </ul>
  );
}

/** The square and name of a policy's category, as on its heading. */
export function PolicyCategory({
  post,
  categories,
}: {
  post: Post;
  categories: Session["announcement_topics"];
}) {
  return (
    <span className="policy-category">
      <span
        className="policy-mark"
        style={{ background: policyColours(post, categories).mark }}
      />
      {categoryName(post, categories)}
    </span>
  );
}

/** Every policy that still needs this student, behind "See all". */
export function WaitingPolicies({
  policies,
  categories,
  openPost,
}: {
  policies: Post[];
  categories: Session["announcement_topics"];
  openPost: (id: number) => void;
}) {
  if (!policies.length) return null;
  return (
    <ul className="policy-list" aria-label="Needs your response">
      {policies.map((post) => (
        <li key={post.id}>
          <a
            href={`${portalPaths.policy}?post=${post.id}`}
            onClick={(event) => plainClick(event, () => openPost(post.id))}
          >
            <span className="policy-title">{post.title}</span>
            {post.due ? (
              <Due at={post.due} />
            ) : (
              <span className="policy-step">{nextStep(post)}</span>
            )}
            <PolicyCategory post={post} categories={categories} />
          </a>
        </li>
      ))}
    </ul>
  );
}

export function Policies({
  posts,
  waiting,
  categories,
  params,
  tree,
  openPost,
}: {
  /** Every published post; the page keeps the policies. */
  posts: Post[];
  /** What this student still has to answer, soonest deadline first. */
  waiting: Post[];
  categories: Session["announcement_topics"];
  params: URLSearchParams;
  tree: ReadingNode[];
  openPost: (id: number) => void;
}) {
  const query = params.get("q") ?? "";
  const chosen = params.get("category");
  const [searching, setSearching] = useState(false);
  const search = useRef<HTMLInputElement>(null);
  const searchOpen = searching || !!query;
  // Newest first, after whatever still needs this reader.
  const find = (words: string) =>
    filterUpdates(
      posts.filter((post) => post.kind === "policy"),
      new URLSearchParams({ q: words }),
      "policy",
      tree,
    ).sort((a, b) => Number(!!nextRequest(b)) - Number(!!nextRequest(a)));
  const policies = find("");
  const results = query.trim() ? find(query) : null;
  const list = (rows: Post[]) => (
    <PolicyList policies={rows} openPost={openPost} />
  );

  const groups = [...categories]
    .sort((a, b) => topicOrder(a.id) - topicOrder(b.id))
    .map(({ id, label }) => ({
      id,
      label,
      rows: policies.filter((post) => inCategory(post, id)),
    }));
  const other = policies.filter(
    (post) => !categories.some(({ id }) => inCategory(post, id)),
  );
  if (other.length)
    groups.push({ id: OTHER_POLICIES, label: "Other policies", rows: other });

  const selected = chosen
    ? groups.find(({ id }) => id === chosen)
    : (groups.find(({ rows }) => rows.length) ?? groups[0]);
  const colours = categoryColours(categories);
  const selectedColour = (selected && colours[selected.id]) || {
    tile: "#e4e9f2",
    mark: NO_CATEGORY,
  };
  const description = selected && TOPIC_DESCRIPTIONS.get(selected.id);

  function openCategory(event: MouseEvent<HTMLAnchorElement>, focusId: string) {
    const { href } = event.currentTarget;
    plainClick(event, () => {
      flushSync(() => updatePortalLocation(href));
      if (window.matchMedia("(max-width: 600px)").matches) {
        document.getElementById(focusId)?.focus({ preventScroll: true });
        window.scrollTo(0, 0);
      }
    });
  }

  return (
    <div
      className={`policies${chosen && !results ? " policy-topic-open" : ""}`}
    >
      <PageHeading
        title="Policies"
        actions={
          <>
            <button
              type="button"
              className="icon-button search-toggle"
              aria-label="Search policies"
              aria-controls="policy-query"
              aria-expanded={searchOpen}
              onClick={() => {
                if (searchOpen) updatePortalParams({ q: null }, true);
                flushSync(() => setSearching(!searchOpen));
                if (!searchOpen) search.current?.focus();
              }}
            >
              <Search size={20} aria-hidden="true" />
            </button>
            <label
              className={`search-box policy-search${searchOpen ? " in-use" : ""}`}
            >
              <Search size={18} aria-hidden="true" />
              <input
                id="policy-query"
                ref={search}
                type="search"
                aria-label="Search policies"
                placeholder="Search policies"
                value={query}
                onChange={(event) =>
                  updatePortalParams({ q: event.target.value }, true)
                }
              />
            </label>
          </>
        }
      />
      {results ? (
        <section aria-labelledby="policy-results">
          <div className="policy-heading">
            <h2 id="policy-results">Results</h2>
            <span className="count-label" role="status">
              {results.length} {results.length === 1 ? "policy" : "policies"}
            </span>
          </div>
          {results.length ? (
            list(results)
          ) : (
            <p className="muted">No policy matches “{query.trim()}”.</p>
          )}
        </section>
      ) : (
        <>
          <div className="policy-waiting">
            <NeedsResponse
              posts={waiting}
              look={(post) => ({
                name: categoryName(post, categories),
                tile: policyColours(post, categories).tile,
                art: <PolicyArt post={post} categories={categories} />,
              })}
              open={(post) => openPost(post.id)}
            />
          </div>
          {groups.length || chosen ? (
            <div className="policy-browser">
              <nav
                className="policy-directory"
                aria-labelledby="policy-directory-heading"
              >
                <h2 id="policy-directory-heading" tabIndex={-1}>
                  Browse by topic
                </h2>
                <ul>
                  {groups.map(({ id, label, rows }) => {
                    const mark = colours[id]?.mark ?? NO_CATEGORY;
                    const summary = TOPIC_DESCRIPTIONS.get(id);
                    return (
                      <li key={id}>
                        <a
                          href={`${portalPaths.policy}?category=${encodeURIComponent(id)}`}
                          aria-current={
                            id === selected?.id ? "true" : undefined
                          }
                          onClick={(event) =>
                            openCategory(event, "policy-category")
                          }
                        >
                          <CategoryArt id={id} mark={mark} />
                          <span
                            className="policy-topic-dot"
                            style={{ background: mark }}
                          />
                          <strong>{label}</strong>
                          <span className="policy-topic-count">
                            {plural(rows.length, "policy", "policies")}
                          </span>
                          <ChevronRight size={16} aria-hidden="true" />
                          {summary && (
                            <span className="policy-topic-description">
                              {summary}
                            </span>
                          )}
                        </a>
                      </li>
                    );
                  })}
                </ul>
              </nav>
              <section
                className="policy-topic"
                aria-labelledby="policy-category"
              >
                <a
                  className={`text-button policy-topic-back${selected ? "" : " category-unavailable"}`}
                  href={portalPaths.policy}
                  onClick={(event) =>
                    openCategory(event, "policy-directory-heading")
                  }
                >
                  <ArrowLeft size={17} aria-hidden="true" /> All topics
                </a>
                <div
                  className="policy-topic-heading"
                  style={
                    {
                      "--policy-topic-colour": selectedColour.tile,
                    } as CSSProperties
                  }
                >
                  <div>
                    <h2 id="policy-category" tabIndex={-1}>
                      {selected?.label ?? "Category unavailable"}
                    </h2>
                    {description && (
                      <p className="policy-topic-description">{description}</p>
                    )}
                  </div>
                  {selected && (
                    <>
                      <CategoryArt
                        id={selected.id}
                        mark={selectedColour.mark}
                      />
                      <span className="policy-topic-count">
                        {plural(selected.rows.length, "policy", "policies")}
                      </span>
                    </>
                  )}
                </div>
                {selected &&
                  (selected.rows.length ? (
                    list(selected.rows)
                  ) : (
                    <p className="muted">
                      No policies in {selected.label} yet.
                    </p>
                  ))}
              </section>
            </div>
          ) : (
            <p className="muted">No policies yet.</p>
          )}
        </>
      )}
    </div>
  );
}
