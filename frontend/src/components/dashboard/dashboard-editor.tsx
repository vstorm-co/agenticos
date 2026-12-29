"use client";

import {
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Layers, Plus } from "lucide-react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import type { DashboardPreset } from "@/lib/dashboard-preset-api";
import {
  ARRANGED_GRID_CLASS,
  SPAN_CLASS,
  type LayoutItem,
  type WidgetOptions,
} from "@/lib/dashboard/layouts";
import type { Period } from "@/lib/dashboard/period";
import { newDivider, newPlacement, toStored, type StoredEntry } from "@/lib/dashboard/preference";
import type { CardWidth, WidgetDef, WidgetId } from "@/lib/dashboard/registry";
import { glideOrJump } from "@/lib/motion";
import { cn } from "@/lib/utils";
import { AddWidgetDialog } from "./add-widget-dialog";
import { DashboardPresetMenu } from "./dashboard-preset-menu";
import {
  addWidgetToSection,
  fromEditorSections,
  moveSection,
  moveSectionBy,
  moveWidget,
  moveWidgetBy,
  optionWidget,
  patchDivider,
  removeSection,
  removeWidget,
  resizeWidget,
  swapWidgets,
  toEditorSections,
  type EditorSection,
  type EditorWidget,
} from "./editor-model";
import { PageHeader } from "./page-header";
import { SaveActiveDialog } from "./save-active-dialog";
import { SavePresetDialog } from "./save-preset-dialog";
import { SectionDividerCard } from "./section-divider-card";
import { useFlip } from "./use-flip";
import { WidgetEditCard, WidgetEditRow } from "./widget-edit-card";

interface DashboardEditorProps {
  /** Whose dashboard is being arranged, said over the title. */
  view: string;
  initialEntries: LayoutItem[];
  defaultEntries: LayoutItem[];
  catalog: WidgetDef[];
  period: Period;
  presets: DashboardPreset[];
  /** A saved layout as this reader may arrange it. */
  draftOf: (entries: StoredEntry[]) => LayoutItem[];
  onSave: (entries: StoredEntry[]) => Promise<boolean>;
  /** Saving the default layout forgets the arrangement instead of storing a copy of it. */
  onReset: () => Promise<void>;
  onCancel: () => void;
  onSaveAsPreset: (name: string, entries: StoredEntry[]) => Promise<void>;
  onDeletePreset: (presetId: string) => Promise<void>;
}

const same = (first: StoredEntry[], second: StoredEntry[]) =>
  JSON.stringify(first) === JSON.stringify(second);

/** How far the pointer must travel before a press becomes a drag rather than a click. */
const DRAG_THRESHOLD = 4;

type Drag = { kind: "widget" | "section"; uid: string };

/**
 * Which section the pointer is over, where within it a dropped card lands, and
 * which card sits under the pointer (ringed as the drop target). The section is
 * chosen by the pointer's Y against each section block, nearest if it sits in a
 * gap; the local index counts the section's *other* cards that fall before the
 * pointer in reading order — the dragged one excluded — so the card settles into
 * the slot the pointer names. An 8px horizontal dead-band keeps a cursor near a
 * card's centre from flickering between two slots.
 */
function hitTestWidget(
  container: HTMLElement,
  x: number,
  y: number,
  draggedUid: string,
): { sectionUid: string; index: number; overUid: string | null } | null {
  // Only droppable sections: a collapsed one renders its `[data-sec-uid]` block
  // but no grid, so dropping over it (or a gap beside it) would land the card in
  // a folded section where it reads as vanished. Skipping them sends the card to
  // the nearest open section instead.
  const blocks = Array.from(container.querySelectorAll<HTMLElement>("[data-sec-uid]")).filter(
    (block) => block.querySelector("[data-sec-grid]"),
  );
  let best: HTMLElement | null = null;
  let bestDistance = Infinity;
  for (const block of blocks) {
    const rect = block.getBoundingClientRect();
    if (y >= rect.top && y <= rect.bottom) {
      best = block;
      break;
    }
    const distance = y < rect.top ? rect.top - y : y - rect.bottom;
    if (distance < bestDistance) {
      bestDistance = distance;
      best = block;
    }
  }
  if (!best?.dataset.secUid) return null;
  const grid = best.querySelector<HTMLElement>("[data-sec-grid]");
  let index = 0;
  let overUid: string | null = null;
  if (grid) {
    const cells = Array.from(grid.querySelectorAll<HTMLElement>("[data-widget-uid]")).filter(
      (cell) => cell.dataset.widgetUid !== draggedUid,
    );
    for (const cell of cells) {
      const rect = cell.getBoundingClientRect();
      if (rect.bottom <= y) index += 1;
      else if (rect.top <= y && rect.left + rect.width / 2 + 8 < x) index += 1;
      if (y >= rect.top && y <= rect.bottom && x >= rect.left && x <= rect.right) {
        overUid = cell.dataset.widgetUid ?? null;
      }
    }
  }
  return { sectionUid: best.dataset.secUid, index, overUid };
}

/** The section index the pointer's Y names, counting the other section blocks above it. */
function hitTestSection(container: HTMLElement, y: number, draggedUid: string): number {
  let index = 0;
  for (const block of container.querySelectorAll<HTMLElement>("[data-sec-uid]")) {
    if (block.dataset.secUid === draggedUid) continue;
    const rect = block.getBoundingClientRect();
    if (rect.top + rect.height / 2 < y) index += 1;
  }
  return index;
}

/**
 * Arranging a dashboard, on the cards themselves: they stay live and only stop
 * answering. A card moves by its grip (or anywhere, with a mouse) and widens by
 * its corner; everything else is in its menu, which also moves it from the
 * keyboard. Reordering applies on release only - nothing shuffles under the
 * pointer, the drop target is ringed, and every moved card then glides to its
 * place at once (`useFlip`). A phone arranges the same layout as a list.
 *
 * Nothing is stored until Save, a layout picked from the menu included.
 */
export function DashboardEditor({
  view,
  initialEntries,
  defaultEntries,
  catalog,
  period,
  presets,
  draftOf,
  onSave,
  onReset,
  onCancel,
  onSaveAsPreset,
  onDeletePreset,
}: DashboardEditorProps) {
  const t = useTranslations("dashboard");
  // Two uid spaces that never collide: the seed items minted once here with a
  // local counter (no ref read during render), and everything added later with
  // `mint`, touched only in handlers.
  const [sections, setSections] = useState<EditorSection[]>(() => {
    let seed = 0;
    return toEditorSections(initialEntries, () => `seed-${seed++}`);
  });
  const phone = usePhoneLayout();
  const nextUid = useRef(0);
  const mint = useCallback(() => `u${nextUid.current++}`, []);
  // Teardown for an in-flight drag, so an unmount mid-drag does not leave the
  // window listeners (and `document.body.style.userSelect`) behind.
  const dragTeardown = useRef<(() => void) | null>(null);
  useEffect(() => () => dragTeardown.current?.(), []);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [presetOpen, setPresetOpen] = useState(false);
  // The blank-start save warning, and whether naming a template from it should
  // also apply the layout and leave the editor (so "save as template" there is
  // one terminal act, not a preset the person must then apply by hand).
  const [confirmSaveOpen, setConfirmSaveOpen] = useState(false);
  const [presetThenApply, setPresetThenApply] = useState(false);
  // A page composed from nothing is easily lost, so saving it asks first.
  const [startedEmpty, setStartedEmpty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [drag, setDrag] = useState<Drag | null>(null);
  // The card the pointer is over while dragging — ringed as the drop target.
  // Nothing reorders until the drop, so the ring is the only live feedback.
  const [overUid, setOverUid] = useState<string | null>(null);
  // The section a picked card lands in; and the card just added, for the pop.
  const [addTarget, setAddTarget] = useState<string | null>(null);
  const [poppedUid, setPoppedUid] = useState<string | null>(null);

  const runBusy = async (action: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await action();
    } finally {
      setBusy(false);
    }
  };

  const setOptions = (uid: string, options: WidgetOptions | undefined) =>
    setSections((current) => optionWidget(current, uid, options));
  const setLabel = (uid: string, label: string) =>
    setSections((current) => patchDivider(current, uid, { label }));
  const toggleCollapse = (uid: string) =>
    setSections((current) =>
      current.map((section) =>
        section.uid === uid && section.divider
          ? { ...section, divider: { ...section.divider, collapsed: !section.divider.collapsed } }
          : section,
      ),
    );
  const addSection = () =>
    setSections((current) => [...current, { uid: mint(), divider: newDivider(), widgets: [] }]);

  const openAdd = (target: string | null) => {
    setAddTarget(target);
    setDialogOpen(true);
  };
  // The catalog adds with one press and takes back with the next, so a card that
  // is on the page already is removed: the last one, if an older layout has two.
  const toggleWidget = (widget: WidgetId) => {
    const existing = sections
      .flatMap((section) => section.widgets)
      .findLast((entry) => entry.widget === widget);
    if (existing) {
      setSections((current) => removeWidget(current, existing.uid));
      return;
    }
    const card: EditorWidget = { ...newPlacement(widget), uid: mint() };
    const target =
      sections.find((section) => section.uid === addTarget)?.uid ?? sections.at(-1)?.uid ?? null;
    if (target === null) {
      setSections([{ uid: mint(), divider: null, widgets: [card] }]);
    } else {
      setSections((current) =>
        patchDivider(addWidgetToSection(current, target, card), target, { collapsed: false }),
      );
    }
    setPoppedUid(card.uid);
  };

  const placed = useMemo(
    () => new Set(sections.flatMap((section) => section.widgets.map((entry) => entry.widget))),
    [sections],
  );

  const draft = toStored(fromEditorSections(sections));
  const isDefault = same(draft, toStored(defaultEntries));
  const applied = presets.find((preset) => same(draft, toStored(draftOf(preset.entries))));
  const load = (entries: LayoutItem[], empty = false) => {
    setSections(toEditorSections(entries, mint));
    setStartedEmpty(empty);
  };
  const store = () => runBusy(() => (isDefault ? onReset() : onSave(draft)));

  // FLIP re-runs whenever the rendered order, any card's size, or a section's
  // collapse changes — the things that move or hide cards. A divider's label or
  // colour is left out: it moves nothing.
  const signature = sections
    .map(
      (section) =>
        `${section.uid}:${section.divider ? (section.divider.collapsed ? "c" : "o") : "-"}:` +
        section.widgets.map((widget) => `${widget.uid}.${widget.span}`).join(","),
    )
    .join("|");
  const gridRef = useFlip<HTMLDivElement>(signature);

  // The whole grid owns the drag, delegated from one pointerdown: a press on a
  // resize grip or a control (`data-resize`/`data-no-drag`) is not a drag; a
  // press on a section grip drags the band, and anywhere else on a card drags
  // the card. It arms on pointerdown and activates only past a small threshold,
  // so a plain click never nudges the order. Nothing reorders while the pointer
  // moves — the target is only tracked (and ringed) — and the move is applied
  // once on drop, so the cards glide to their new places then rather than
  // shuffling live under the cursor. Releasing over another card swaps the two;
  // releasing in a gap or an empty section inserts, which is what carries a card
  // across a divider.
  const onGridPointerDown = (event: ReactPointerEvent) => {
    if (event.button !== 0) return;
    const target = event.target as HTMLElement;
    if (target.closest("[data-resize]") || target.closest("[data-no-drag]")) return;
    // A finger scrolls the page wherever it lands, except on a grip.
    if (event.pointerType !== "mouse" && !target.closest("[data-grip]")) return;
    const grip = target.closest<HTMLElement>("[data-section-grip]");
    const block = target.closest<HTMLElement>("[data-sec-uid]");
    const cell = target.closest<HTMLElement>("[data-widget-uid]");
    const armed: Drag | null = grip
      ? block?.dataset.secUid
        ? { kind: "section", uid: block.dataset.secUid }
        : null
      : cell?.dataset.widgetUid
        ? { kind: "widget", uid: cell.dataset.widgetUid }
        : null;
    if (!armed) return;

    const startX = event.clientX;
    const startY = event.clientY;
    let active = false;
    let widgetDrop: { sectionUid: string; index: number } | null = null;
    // The card the pointer is over, if any. A drop straight onto another card
    // swaps the two; a drop in a gap or an empty section falls back to inserting
    // at `widgetDrop`, which is what still carries a card into another section.
    let overDrop: string | null = null;
    let sectionDrop: number | null = null;
    const move = (moveEvent: PointerEvent) => {
      if (!active) {
        if (Math.hypot(moveEvent.clientX - startX, moveEvent.clientY - startY) < DRAG_THRESHOLD) {
          return;
        }
        active = true;
        setDrag(armed);
        document.body.style.userSelect = "none";
      }
      const container = gridRef.current;
      if (!container) return;
      if (armed.kind === "widget") {
        const hit = hitTestWidget(container, moveEvent.clientX, moveEvent.clientY, armed.uid);
        if (!hit) return;
        widgetDrop = { sectionUid: hit.sectionUid, index: hit.index };
        overDrop = hit.overUid;
        setOverUid((current) => (current === hit.overUid ? current : hit.overUid));
      } else {
        sectionDrop = hitTestSection(container, moveEvent.clientY, armed.uid);
      }
    };
    const finish = (endEvent: PointerEvent) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", finish);
      window.removeEventListener("pointercancel", finish);
      dragTeardown.current = null;
      document.body.style.userSelect = "";
      // A cancelled gesture (a touch scroll taking over the grip, which has no
      // `touch-action: none`) tears down without applying the drop, so a leaked
      // pointerup can no longer fire the stale move on the next click.
      const apply = endEvent.type !== "pointercancel" && active;
      if (apply && armed.kind === "widget" && overDrop) {
        const target = overDrop;
        setSections((current) => swapWidgets(current, armed.uid, target));
      } else if (apply && armed.kind === "widget" && widgetDrop) {
        const drop = widgetDrop;
        setSections((current) => moveWidget(current, armed.uid, drop.sectionUid, drop.index));
      } else if (apply && armed.kind === "section" && sectionDrop !== null) {
        const index = sectionDrop;
        setSections((current) => moveSection(current, armed.uid, index));
      }
      setDrag(null);
      setOverUid(null);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", finish);
    window.addEventListener("pointercancel", finish);
    dragTeardown.current = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", finish);
      window.removeEventListener("pointercancel", finish);
      document.body.style.userSelect = "";
    };
  };

  // A just-added card scrolls into view and pops; the flag clears once the
  // one-shot animation has run.
  useEffect(() => {
    if (!poppedUid) return;
    const card = gridRef.current?.querySelector<HTMLElement>(`[data-widget-uid="${poppedUid}"]`);
    card?.scrollIntoView({ behavior: glideOrJump(), block: "center" });
    const timer = window.setTimeout(() => setPoppedUid(null), 320);
    return () => window.clearTimeout(timer);
  }, [poppedUid, gridRef]);

  const settingsOf = (widget: EditorWidget) => ({
    entry: widget,
    onWidth: (span: CardWidth) => setSections((current) => resizeWidget(current, widget.uid, span)),
    onMove: (direction: -1 | 1) =>
      setSections((current) => moveWidgetBy(current, widget.uid, direction)),
    onRemove: () => setSections((current) => removeWidget(current, widget.uid)),
    onOptions: (options: WidgetOptions | undefined) => setOptions(widget.uid, options),
  });

  const layouts = (
    <DashboardPresetMenu
      presets={presets}
      isDefault={isDefault}
      appliedId={applied?.id ?? null}
      canSave={sections.length > 0}
      onUseDefault={() => load(defaultEntries)}
      onApply={(preset) => load(draftOf(preset.entries))}
      onSaveCurrent={() => {
        setPresetThenApply(false);
        setPresetOpen(true);
      }}
      onStartEmpty={() => load([], true)}
      onDelete={onDeletePreset}
    />
  );
  const cancel = (
    <Button variant={phone ? "secondary" : "ghost"} size="sm" disabled={busy} onClick={onCancel}>
      {t("edit.cancel")}
    </Button>
  );
  const save = (
    <Button
      size="sm"
      disabled={busy}
      onClick={() => (startedEmpty && !isDefault ? setConfirmSaveOpen(true) : void store())}
    >
      {t("edit.save")}
    </Button>
  );

  return (
    <div className="flex flex-col">
      <PageHeader
        className="mb-5"
        compactTitle={t("edit.title")}
        title={
          <span className="flex min-w-0 flex-col">
            <span className="text-muted-foreground text-sm font-normal tracking-normal">
              {view}
            </span>
            <span className="truncate">{t("edit.title")}</span>
          </span>
        }
        actions={
          phone ? (
            layouts
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              {layouts}
              <Button variant="secondary" size="sm" disabled={busy} onClick={() => openAdd(null)}>
                <Plus aria-hidden />
                {t("edit.addWidget")}
              </Button>
              <span className="bg-border mx-1 h-5 w-px" aria-hidden />
              {cancel}
              {save}
            </div>
          )
        }
      />

      <div
        ref={gridRef}
        className="space-y-4 [overflow-anchor:none]"
        onPointerDown={onGridPointerDown}
      >
        {sections.map((section) => (
          <div key={section.uid} data-sec-uid={section.uid} className="space-y-2">
            {section.divider ? (
              <div data-flip-id={section.uid}>
                <SectionDividerCard
                  entry={section.divider}
                  dragging={drag?.kind === "section" && drag.uid === section.uid}
                  onLabelChange={(label) => setLabel(section.uid, label)}
                  onMove={(direction) =>
                    setSections((current) => moveSectionBy(current, section.uid, direction))
                  }
                  onToggleCollapse={() => toggleCollapse(section.uid)}
                  onRemove={() => setSections((current) => removeSection(current, section.uid))}
                />
              </div>
            ) : null}
            {section.divider?.collapsed ? null : (
              <div
                data-sec-grid
                className={
                  phone
                    ? "bg-card divide-border divide-y overflow-hidden rounded-2xl border empty:hidden"
                    : ARRANGED_GRID_CLASS
                }
              >
                {section.widgets.map((widget) => {
                  const state = {
                    ...settingsOf(widget),
                    dragging: drag?.kind === "widget" && drag.uid === widget.uid,
                    dropTarget:
                      drag?.kind === "widget" && drag.uid !== widget.uid && overUid === widget.uid,
                  };
                  return (
                    <div
                      key={widget.uid}
                      data-flip-id={widget.uid}
                      data-widget-uid={widget.uid}
                      className={cn(
                        "min-w-0",
                        !phone && SPAN_CLASS[widget.span],
                        poppedUid === widget.uid && "dash-pop",
                      )}
                    >
                      {phone ? (
                        <WidgetEditRow {...state} />
                      ) : (
                        <WidgetEditCard {...state} period={period} />
                      )}
                    </div>
                  );
                })}
                {section.widgets.length === 0 ? (
                  <Placeholder
                    className="max-md:rounded-none max-md:border-0 lg:col-span-12"
                    onClick={() => openAdd(section.uid)}
                  >
                    <Plus aria-hidden />
                    {t("edit.addHere")}
                  </Placeholder>
                ) : null}
              </div>
            )}
          </div>
        ))}
      </div>

      <div className="mt-4 grid grid-cols-2 gap-4 max-md:gap-3">
        <Placeholder onClick={() => openAdd(null)}>
          <Plus aria-hidden />
          {t("edit.addWidget")}
        </Placeholder>
        <Placeholder onClick={addSection}>
          <Layers aria-hidden />
          {t("edit.addSection")}
        </Placeholder>
      </div>
      {phone ? (
        <div className="mt-4 grid grid-cols-2 gap-3 [&>button]:h-12 [&>button]:rounded-full">
          {cancel}
          {save}
        </div>
      ) : null}

      <AddWidgetDialog
        catalog={catalog}
        period={period}
        placed={placed}
        open={dialogOpen}
        onOpenChange={(open) => {
          setDialogOpen(open);
          if (!open) setAddTarget(null);
        }}
        onToggle={toggleWidget}
      />
      <SavePresetDialog
        open={presetOpen}
        onOpenChange={setPresetOpen}
        onSave={async (name) => {
          await onSaveAsPreset(name, draft);
          return presetThenApply ? onSave(draft) : true;
        }}
      />
      <SaveActiveDialog
        open={confirmSaveOpen}
        onOpenChange={setConfirmSaveOpen}
        busy={busy}
        onSaveActive={() => {
          setConfirmSaveOpen(false);
          void store();
        }}
        onSaveAsTemplate={() => {
          setConfirmSaveOpen(false);
          setPresetThenApply(true);
          setPresetOpen(true);
        }}
      />
    </div>
  );
}

/** A dashed place to add something, the size of what goes there. */
function Placeholder({
  onClick,
  className,
  children,
}: {
  onClick: () => void;
  className?: string;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "text-muted-foreground hover:text-foreground hover:bg-foreground/[0.03] focus-visible:ring-ring flex min-h-14 items-center justify-center gap-2 rounded-2xl border border-dashed px-4 text-sm font-medium transition-colors outline-none focus-visible:ring-2 [&_svg]:size-4",
        className,
      )}
    >
      {children}
    </button>
  );
}
