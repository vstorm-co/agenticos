"use client";

import { Component, createRef, type ReactNode } from "react";

import { prefersReducedMotion } from "@/lib/motion";

const GLIDE_MS = 480;

interface GlideProps {
  /** Changes when the order does; nothing glides for any other render. */
  order: string;
  children: ReactNode;
}

/**
 * Rows that travel to a new place in their list instead of jumping there.
 *
 * Each row names itself with `data-glide`. A class, because the rows have to be
 * measured after React knows the new order and before it writes it, which only
 * `getSnapshotBeforeUpdate` sees - and a row is found by its name, so it glides
 * even from one group of the list to another, where React mounts it anew.
 */
export class Glide extends Component<GlideProps> {
  private readonly box = createRef<HTMLDivElement>();

  private rows(): HTMLElement[] {
    return [...(this.box.current?.querySelectorAll<HTMLElement>("[data-glide]") ?? [])];
  }

  override getSnapshotBeforeUpdate(before: GlideProps): Map<string, number> | null {
    if (before.order === this.props.order || prefersReducedMotion()) return null;
    return new Map(
      this.rows().map((row) => [row.dataset.glide as string, row.getBoundingClientRect().top]),
    );
  }

  override componentDidUpdate(
    _before: GlideProps,
    _state: unknown,
    tops: Map<string, number> | null,
  ) {
    if (tops === null) return;
    for (const row of this.rows()) {
      const from = tops.get(row.dataset.glide as string);
      if (from === undefined) continue;
      const moved = from - row.getBoundingClientRect().top;
      if (Math.abs(moved) < 1) continue;
      row.animate?.(
        [
          // The row going up passes over the ones making room for it.
          { transform: `translateY(${moved}px)`, zIndex: moved > 0 ? 1 : 0 },
          { transform: "none", zIndex: moved > 0 ? 1 : 0 },
        ],
        { duration: GLIDE_MS, easing: "cubic-bezier(0.22, 1, 0.36, 1)" },
      );
    }
  }

  override render() {
    return <div ref={this.box}>{this.props.children}</div>;
  }
}
