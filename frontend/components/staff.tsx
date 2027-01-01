"use client";
/**
 * The pages that only staff open. Their code is no part of what every student downloads first, and
 * public/sw.js keeps none of it. Staff get it a moment after the portal opened, so that it is here
 * when they open such a page.
 */
import {
  Component,
  createElement,
  lazy,
  Suspense,
  useState,
  type ComponentType,
  type ReactNode,
} from "react";
import { UNREACHABLE } from "../lib/api";
import { isOffline } from "../lib/saved";
import { LoadError } from "./interaction";

const reads: (() => Promise<unknown>)[] = [];

function staffPage<P extends object>(get: () => Promise<ComponentType<P>>) {
  let here: ComponentType<P> | null = null;
  const read = async () => (here = await get());
  reads.push(read);
  const Later = lazy(async () => ({ default: await read() }));
  return function StaffPage(props: P) {
    // A page whose code is here already is drawn at once.
    const [Page] = useState(() => here ?? (Later as ComponentType<P>));
    return (
      <Arrives>
        <Suspense fallback={<p role="status">Loading…</p>}>
          {createElement(Page, props)}
        </Suspense>
      </Arrives>
    );
  };
}

/** After an update the files of the version that is open are gone. Opening the portal again gets the new ones. */
class Arrives extends Component<{ children: ReactNode }, { error: unknown }> {
  state = { error: null };
  static getDerivedStateFromError(error: unknown) {
    return { error };
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <LoadError
        message={
          isOffline()
            ? UNREACHABLE
            : "This page could not be opened. Campus may have been updated."
        }
        retry={() => window.location.reload()}
      />
    );
  }
}

export const Workspace = staffPage(
  async () => (await import("./manage")).Workspace,
);
export const FormStudio = staffPage(
  async () => (await import("./form-builder")).FormStudio,
);
export const RolesManager = staffPage(
  async () => (await import("./roles")).RolesManager,
);
export const AcademicAdmin = staffPage(
  async () => (await import("./academic")).AcademicAdmin,
);
export const Reports = staffPage(
  async () => (await import("./reporting")).Reports,
);
export const StaffClassCards = staffPage(
  async () => (await import("./class-cards")).StaffClassCards,
);

/** Gets all of them, one after another. One that does not arrive is asked for again when it is opened. */
export async function readStaffPages() {
  for (const read of reads) await read().catch(() => {});
}
