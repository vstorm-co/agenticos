import { expect, test } from "./fixtures";
import { AUTH_STATE, SEEDED_AGENT_NAME } from "./helpers";

test.use({ storageState: AUTH_STATE });

for (const { preference, system, moving } of [
  { preference: "full", system: "reduce", moving: true },
  { preference: "reduce", system: "no-preference", moving: false },
] as const) {
  test(`dashboard scope motion resolves ${preference} with OS ${system} in actual frames`, async ({
    page,
  }) => {
    await page.emulateMedia({ reducedMotion: system });
    await page.addInitScript((motion) => {
      localStorage.setItem("motion-storage", JSON.stringify({ state: { motion }, version: 0 }));
    }, preference);
    const response = await page.request.get("/api/agents");
    expect(response.ok()).toBe(true);
    const agents: unknown = await response.json();
    if (
      !agents ||
      typeof agents !== "object" ||
      !("items" in agents) ||
      !Array.isArray(agents.items)
    )
      throw new Error("Expected the seeded agent registry");
    expect(
      agents.items.some(
        (entry: unknown) =>
          entry && typeof entry === "object" && "name" in entry && entry.name === SEEDED_AGENT_NAME,
      ),
    ).toBe(true);
    await page.goto("/dashboard?view=me");
    const strip = page.getByRole("group", { name: "Dashboard view", exact: true });
    await expect(strip).toHaveAttribute("data-indicator-ready");
    await expect(strip.getByRole("button", { name: "Me", exact: true })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    // The view's own panel follows its saved arrangement and whether anything ran.
    await expect(page.locator('[data-dashboard-view="me"]')).toBeVisible();
    const frames = await strip.evaluate(async (element) => {
      const target = element.querySelector<HTMLButtonElement>('button[aria-pressed="false"]');
      if (!target) throw new Error("Expected another permitted dashboard scope");
      const x = () => {
        const transform = getComputedStyle(element, "::before").transform;
        return transform === "none" ? 0 : new DOMMatrix(transform).m41;
      };
      const initial = x();
      const destination = target.offsetLeft;
      const samples: number[] = [];
      let glided = false;
      await new Promise<void>((resolve, reject) => {
        const started = performance.now();
        const sample = (now: number) => {
          samples.push(x());
          const changing = document.querySelector("[data-changing]") !== null;
          glided ||= changing;
          const settled =
            target.getAttribute("aria-pressed") === "true" &&
            Math.abs(x() - destination) < 0.01 &&
            !changing &&
            document.querySelector("[data-dashboard-view]:not([data-dashboard-view='me'])") !==
              null;
          // React may commit after the click's first frame on a busy runner.
          // Capture through completion rather than cutting an active transition short.
          if (settled) resolve();
          else if (now - started < 5000) requestAnimationFrame(sample);
          else reject(new Error("Dashboard scope transition did not settle"));
        };
        target.click();
        requestAnimationFrame(sample);
      });
      return {
        initial,
        destination,
        samples,
        glided,
        final: x(),
        pages: document.querySelectorAll("[data-dashboard-view]").length,
      };
    });
    expect(frames.destination).toBeGreaterThan(frames.initial + 1);
    expect(frames.final).toBeCloseTo(frames.destination, 0);
    // A declared transition is insufficient: prove that the marker actually
    // passes through positions between its old and new tab, or jumps in Reduce.
    const interpolated = frames.samples.some(
      (x) => x > frames.initial + 0.5 && x < frames.destination - 0.5,
    );
    expect(interpolated).toBe(moving);
    // A moving marker can hide a missing change of the page: Full glides the cards'
    // frames, Reduce only fades, and neither leaves the old page behind.
    expect(frames.glided).toBe(moving);
    expect(frames.pages).toBe(1);
  });
}
