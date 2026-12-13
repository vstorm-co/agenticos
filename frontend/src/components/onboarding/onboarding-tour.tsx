"use client";

import { isRendered } from "@/lib/rendered";

import "driver.js/dist/driver.css";

import { useCallback, useEffect, useMemo, useRef } from "react";
import { usePathname, useSearchParams } from "next/navigation";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";
import type { AllowedButtons, DriveStep, Driver } from "driver.js";

import { FETCHED_DETAIL_PAGES, useDetailTargets } from "@/components/onboarding/detail-targets";
import {
  createTourDriver,
  isTypingTarget,
  keepClearOf,
  prefersReducedMotion,
  pulse,
  revealDisclosures,
  waitForElement,
} from "@/components/onboarding/spotlight";
import { createTourSpotlight, type TourSpotlight } from "@/components/onboarding/tour-spotlight";
import { useOnboardingTour } from "@/hooks";
import type { Locale } from "@/i18n";
import { useSaveAgentContext } from "@/hooks/use-account-profile";
import { useChooseLocale } from "@/hooks/use-choose-locale";
import { activateTab } from "@/lib/activate-tab";
import { stripLocale } from "@/lib/active-route";
import { ROUTES } from "@/lib/constants";
import { flowForPage } from "@/lib/onboarding/flows";
import { ARTIFACT_DETAIL, pageKey } from "@/lib/onboarding/tour";
import { useAuthStore, useOnboardingStore } from "@/stores";
import { appendLanguageChoice } from "./tour-language";
import { appendRoleChoice } from "./tour-role";

/** The roles the first card offers, by their key under `onboarding.roles`. */
const ROLES = [
  "leadership",
  "sales",
  "marketing",
  "support",
  "operations",
  "finance",
  "people",
  "engineering",
] as const;

/** How long the control that drives a transition is spotlighted before it fires. */
const REVEAL_MS = 650;

/** How long to wait for that control to be in the DOM before giving up on the flourish. */
const CONTROL_WAIT_MS = 400;

/**
 * How long an `optional` stop waits for its target before skipping. Far below the
 * 4s a required target gets, because an optional target that is going to mount is
 * there as soon as its page is: the long wait only bought a hung-looking pause on
 * an empty catalog, where three optional MCP stops in a row sat 4s each while the
 * pinned caption looked stuck.
 */
const OPTIONAL_WAIT_MS = 800;

/** How a selected Radix tab and an open popover trigger each say they are open. */
const OPEN_STATES = new Set(["active", "open"]);

/**
 * The guided tour: driver.js walks the reader across the product a page at a
 * time, spotlighting the useful controls on each with a caption.
 *
 * The caption and its Next/Back/close are driver.js's own popover, but pinned to
 * a fixed spot at the bottom of the screen (`popoverClass` + `globals.css`), so
 * the text and the Next button hold still for the whole walk and only the
 * spotlight cut-out moves. That is what makes a transition legible rather than
 * disorienting: the reader is never chasing the words around the screen.
 *
 * Every move to the next step is driven by Next, and every move shows what
 * causes it. A static or detail step that needs another page first spotlights
 * the control that leads there — the sidebar link, or the button that opens the
 * row (the "Roles" link, an agent's card) — pulses it like a press, then
 * navigates; a step with an `activate` target pulses its Radix tab, then
 * switches to it. Only then does the spotlight land on the step's target.
 * Because the caption is pinned, none of that moves the text: the pulse is for
 * the eye to follow the highlight, not a timer the reader races. Next and Back
 * stay live throughout: a press mid-transition aborts it before the tab switch
 * or the navigation fires, and the step it lands on makes its own way there. A
 * target that never shows - a tab that would not open, a section the reader
 * cannot see - leaves the caption in the middle of the screen rather than holding
 * the walk. A detail step with nothing to open (an empty list) describes the
 * section where the reader is rather than skip it. Which steps to show, in what
 * order, permission-filtered, and whether closing persists completion, all come
 * from `useOnboardingTour`. Ending the first-run tour returns the reader to the
 * dashboard rather than leaving them on its last page; the "?" replay leaves them
 * where they opened it. A "?" walk that runs to its end offers the interactive
 * flow that creates the section's resource (`flowForPage` → `CreationOffer`); an
 * early close does not. While a flow runs the passive overlay stays down so the
 * coach can own the screen. Mounted once in the dashboard layout.
 */
export function OnboardingTour() {
  const t = useTranslations("onboarding");
  const router = useRouter();
  const pathname = usePathname();
  const improve = useSearchParams().get("improve");
  const tourPath = pathname + (improve === null ? "" : `?improve=${encodeURIComponent(improve)}`);
  const locale = useLocale() as Locale;
  const chooseLocale = useChooseLocale();
  const saveContext = useSaveAgentContext();
  const {
    isOpen,
    steps,
    step,
    index,
    isFirst,
    isLast,
    next: stepNext,
    back: stepBack,
    dismiss,
  } = useOnboardingTour();
  const mode = useOnboardingStore((state) => state.mode);
  const openOffer = useOnboardingStore((state) => state.openOffer);
  const systemAgentPage = useOnboardingStore((state) => state.systemAgentPage);
  const needsDetail = useMemo(
    () => steps.some((s) => s.page !== undefined && FETCHED_DETAIL_PAGES.has(s.page)),
    [steps],
  );
  const detailTargets = useDetailTargets(isOpen && needsDetail);
  const driverRef = useRef<Driver | null>(null);
  // What the reader sees of the light (`tour-spotlight.ts`). Made on the first
  // step and taken down with the overlay, so a closed tour leaves no layer behind.
  const spotlightRef = useRef<TourSpotlight | null>(null);
  // When the walk arrived on the page it is on, so an optional stop absent from a
  // page that has long finished loading is skipped at once rather than after a wait.
  const arrivedRef = useRef({ path: "", at: 0 });
  // Which way the reader last moved, so an absent stop is passed in that direction:
  // Back onto one skips on back, rather than forward to where the reader just was.
  const backwardsRef = useRef(false);
  const absentRef = useRef(new Set<string>());
  const next = useCallback(() => {
    backwardsRef.current = false;
    stepNext();
  }, [stepNext]);
  const back = useCallback(() => {
    backwardsRef.current = true;
    stepBack();
  }, [stepBack]);

  const closeWalk = useCallback(() => {
    dismiss();
    if (mode === "tour") {
      toast.info(t("helpReminder"));
      router.push(ROUTES.DASHBOARD);
    }
  }, [dismiss, mode, router, t]);

  const completeWalk = useCallback(() => {
    closeWalk();
    if (mode === "tour") {
      openOffer("create-agent");
    } else if (mode === "page") {
      const path = stripLocale(tourPath);
      const page = path === ROUTES.SETTINGS_MEMORY ? path : pageKey(path);
      const flow = flowForPage(page, systemAgentPage);
      if (flow) openOffer(flow);
    }
  }, [closeWalk, mode, openOffer, tourPath, systemAgentPage]);

  // The arrows walk the tour, which is what a reader who has already read the
  // caption reaches for rather than moving a mouse to a pinned button. Capture
  // phase, and only where the page is not taking the key for itself
  // (`isTypingTarget`). Left on the first step is deliberately nothing rather than
  // a close: the tour is a sequence, and backing out of one is what the X is for.
  useEffect(() => {
    if (!isOpen || !step || mode === "flow") return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
      // A held arrow repeats faster than a page can follow, so only a fresh press steps.
      if (event.repeat || isTypingTarget(event.target)) return;
      event.preventDefault();
      if (event.key === "ArrowLeft") {
        if (!isFirst) back();
        return;
      }
      if (isLast) completeWalk();
      else next();
    };
    document.addEventListener("keydown", onKeyDown, true);
    return () => document.removeEventListener("keydown", onKeyDown, true);
  }, [isOpen, step, mode, isFirst, isLast, back, next, completeWalk]);

  useEffect(() => {
    driverRef.current ??= createTourDriver();
    const tour = driverRef.current;

    // While an interactive flow runs, the coach owns the screen — the passive
    // driver.js overlay must stay down so it does not sit over the create dialog.
    if (!isOpen || !step || mode === "flow") {
      if (!isOpen) {
        absentRef.current.clear();
        backwardsRef.current = false;
      }
      tour.destroy();
      spotlightRef.current?.destroy();
      spotlightRef.current = null;
      return;
    }
    spotlightRef.current ??= createTourSpotlight(prefersReducedMotion());
    const light = spotlightRef.current;

    const here = stripLocale(tourPath);
    if (arrivedRef.current.path !== here)
      arrivedRef.current = { path: here, at: performance.now() };
    const detail = step.page ? detailTargets[step.page] : undefined;

    const isAbsent = (other: { id: string }) => absentRef.current.has(other.id);
    const buttons: AllowedButtons[] = isFirst ? ["next", "close"] : ["previous", "next", "close"];
    // Resolves once the light has arrived on `element`, so whatever follows — the
    // pulse of a control about to fire — plays where the reader is looking rather
    // than under a light still on its way.
    const show = (element: Element | undefined): Promise<void> => {
      const inPlacePage = mode === "page" && pageKey(here) === ARTIFACT_DETAIL;
      if (inPlacePage && index === 0) {
        // All app tips point into this already loaded viewer. Count unavailable
        // optional controls before showing the first caption, not as Next finds them.
        for (const candidate of steps) {
          if (
            candidate.optional &&
            candidate.target &&
            ![...document.querySelectorAll(`[data-tour="${candidate.target}"]`)].some(isRendered)
          )
            absentRef.current.add(candidate.id);
        }
      }
      const finalVisible = inPlacePage
        ? !steps.slice(index + 1).some((candidate) => !isAbsent(candidate))
        : isLast;
      const driveStep: DriveStep = {
        element,
        popover: {
          // Pinned to the top on chat, where the composer the step points at is
          // itself at the bottom — a bottom-pinned caption sits over the prompt
          // box (#624). Everywhere else the default bottom pin holds.
          popoverClass: step.page === ROUTES.CHAT ? "tour-popover tour-popover-top" : undefined,
          title: t(`steps.${step.id}.title`),
          description: t(`steps.${step.id}.body`),
          showButtons: buttons,
          showProgress: true,
          progressText: t("progress", {
            current: index + 1 - steps.slice(0, index).filter(isAbsent).length,
            total: steps.length - steps.filter(isAbsent).length,
          }),
          nextBtnText: finalVisible ? t("finish") : t("next"),
          prevBtnText: t("back"),
          onNextClick: () => (finalVisible ? completeWalk() : next()),
          onPrevClick: () => back(),
          onCloseClick: () => closeWalk(),
          // The first card offers the console's languages, before the walk
          // says anything else in one the reader may not read.
          onPopoverRender:
            step.id === "welcome"
              ? (popover) => {
                  appendLanguageChoice(popover.description, locale, t("chooseLanguage"), (next) =>
                    chooseLocale(next),
                  );
                  // What every agent is told about the reader, asked once (#2301).
                  appendRoleChoice(
                    popover.description,
                    // Read as the card renders, not subscribed to: a pick re-rendering
                    // the walk would redraw the card under the click.
                    useAuthStore.getState().user?.job_title ?? null,
                    t("chooseRole"),
                    ROLES.map((role) => t(`roles.${role}`)),
                    (role) => void saveContext({ job_title: role }).catch(() => undefined),
                  );
                }
              : undefined,
        },
      };
      tour.highlight(driveStep);
      return light.focus(element ?? null);
    };

    const controller = new AbortController();
    const { signal } = controller;

    // Spotlight the control that drives a transition and pulse it like a press,
    // so the reader sees which one before it fires. Next stays greyed for the
    // hold so the walk cannot be advanced mid-transition. A control that never
    // shows (a permission hid it, a slow page) just means the transition happens
    // without the flourish rather than stalling the walk.
    const reveal = async (selector: string) => {
      const control = await waitForElement(selector, signal, CONTROL_WAIT_MS);
      if (signal.aborted || !(control instanceof HTMLElement)) return;
      await show(control);
      if (signal.aborted) return;
      await pulse(control, signal, REVEAL_MS);
    };

    void (async () => {
      // Get to the right page first, showing the control that leads there. The
      // overlay is not torn down across the navigation, so the pinned caption
      // stays on screen the whole way rather than blinking out mid-move.
      if (detail) {
        if (pageKey(here) !== step.page) {
          if (detail.href) {
            await reveal(`a[href$="${detail.href}"]`);
            if (signal.aborted) return;
            router.push(detail.href);
            return;
          }
          if (detail.pending) return; // wait for the list; this effect re-runs when it settles
          // Nothing to open — an empty list. Describe the section where we are
          // rather than skip it, so the walk still says what a detail view holds.
          void show(undefined);
          return;
        }
      } else if (step.page && pageKey(here) !== step.page) {
        // A detail page with no example to resolve - an eval run, an Improve
        // session - names no route, so there is nowhere to go but where we are.
        if (!step.page.startsWith("/")) {
          void show(undefined);
          return;
        }
        await reveal(`a[href$="${step.page}"]`);
        if (signal.aborted) return;
        router.push(step.page);
        return;
      }

      // On the right page. Reveal the tab that opens the section, switch to it,
      // then land the spotlight on the target — the caption never having moved.
      let pressed = false;
      const targetIsVisible = step.target
        ? [...document.querySelectorAll(`[data-tour="${step.target}"]`)].some(isRendered)
        : false;
      const activations =
        typeof step.activate === "string" ? [step.activate] : (step.activate ?? []);
      for (const activation of activations) {
        // A mounted target does not establish which tab is selected.
        if (targetIsVisible && !document.querySelector(`[data-tour="${activation}"][role="tab"]`))
          continue;
        // An optional step's tab can itself be conditional (the Memory tab renders only
        // when the capability is bound), so the activate wait takes the short timeout too.
        const trigger = await waitForElement(
          `[data-tour="${activation}"]`,
          signal,
          step.optional ? OPTIONAL_WAIT_MS : undefined,
          { allowResponsiveTab: true },
        );
        if (signal.aborted) return;
        // Only a tab, popover or wizard step that is not already open. Consecutive
        // stops in one tab (the builder's Build, its Toolbox) each named it, so the
        // light climbed to the tab bar, pressed a tab that was already selected and
        // dropped back down - and a popover's trigger, pressed again, closes it.
        if (
          trigger instanceof HTMLElement &&
          !OPEN_STATES.has(trigger.getAttribute("data-state") ?? "") &&
          !trigger.closest('[aria-current="step"]') &&
          trigger.getAttribute("aria-current") !== "page" &&
          (trigger.matches('[role="tab"], a[href]') ||
            trigger.getAttribute("aria-expanded") !== "true")
        ) {
          if (isRendered(trigger)) {
            await show(trigger);
            if (signal.aborted) return;
            await pulse(trigger, signal, REVEAL_MS);
            if (signal.aborted) return;
            activateTab(trigger);
          } else {
            activateTab(trigger, { moveFocus: false });
          }
          pressed = true;
        }
      }
      // Waiting in turn on each absent stop - the settings stops that live on its
      // other pages - would leave the previous caption standing for all of them.
      const optionalWait = pressed
        ? OPTIONAL_WAIT_MS
        : Math.max(0, OPTIONAL_WAIT_MS - (performance.now() - arrivedRef.current.at));
      const element = step.target
        ? await waitForElement(
            `[data-tour="${step.target}"]`,
            signal,
            step.optional ? optionalWait : undefined,
          )
        : undefined;
      if (signal.aborted) return;
      // An optional stop whose target never mounted — the MCP catalog's filter,
      // add and connect controls when the catalog is empty — is skipped rather
      // than pinned to the middle of the screen with nothing highlighted.
      if (step.optional && step.target && !element) {
        absentRef.current.add(step.id);
        if (backwardsRef.current && !isFirst) back();
        else if (isLast) completeWalk();
        else next();
        return;
      }
      // A `<details>` keeps its content in the document while hiding it, so the
      // wait above returns a control the reader cannot see and driver.js
      // spotlights a zero-height box.
      if (element) {
        absentRef.current.delete(step.id);
        revealDisclosures(element);
      }
      void show(element ?? undefined);
      // After the highlight, because the caption it is kept clear of is the one
      // driver.js has just built for this step.
      if (element) keepClearOf(element, document.querySelector(".driver-popover"));
    })();
    return () => controller.abort();
  }, [
    isOpen,
    step,
    index,
    steps.length,
    isFirst,
    isLast,
    tourPath,
    router,
    next,
    back,
    mode,
    t,
    detailTargets,
    closeWalk,
    completeWalk,
    locale,
    chooseLocale,
    saveContext,
  ]);

  useEffect(
    () => () => {
      driverRef.current?.destroy();
      // Cleared as well as destroyed: StrictMode and Fast Refresh re-run the effects
      // with the refs kept, and unlike driver.js a destroyed light cannot be revived.
      spotlightRef.current?.destroy();
      spotlightRef.current = null;
    },
    [],
  );

  return null;
}
