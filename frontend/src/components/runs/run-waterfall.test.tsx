import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it } from "vitest";

import messages from "../../../messages/en.json";
import { RunWaterfall } from "./run-waterfall";
import type { ManifestRequest } from "@/types/runs";

/**
 * Where a slow run's time actually went.
 *
 * A run is one row with one duration, and forty seconds is either one slow
 * request or nine quick ones with tool calls between them - opposite problems
 * the run row cannot tell apart. The bars are scaled against each other rather
 * than against the run's wall clock, because the gaps between requests are tool
 * executions and a bar including them would blame the model for a slow database.
 */

function request(overrides: Partial<ManifestRequest> = {}): ManifestRequest {
  return {
    index: 0,
    started_at: "2026-08-19T09:00:00Z",
    duration_ms: 400,
    model: "claude-sonnet-4-5",
    message_count: 3,
    input_tokens: 1200,
    output_tokens: 90,
    cache_read_tokens: 0,
    tool_calls: [],
    finish_reason: "stop",
    failed: null,
    cache: null,
    cache_missed_tokens: 0,
    ...overrides,
  };
}

function renderWaterfall(requests: ManifestRequest[]) {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <RunWaterfall requests={requests} />
    </NextIntlClientProvider>,
  );
}

describe("the requests a run made", () => {
  it("marks a response whose stream was cut short, and one a later attempt replaced", () => {
    renderWaterfall([
      request({ step: 1, attempt: 1, replaced: true, state: "complete" }),
      request({ index: 1, step: 1, attempt: 2, state: "incomplete" }),
    ]);

    expect(screen.getByText("incomplete")).toHaveAttribute(
      "title",
      expect.stringContaining("may be cut short"),
    );
    expect(screen.getAllByText("replaced")).toHaveLength(1);
  });

  it("lists what a fallback tried before the response, by exception class only", () => {
    renderWaterfall([
      request({
        failed_attempts: [
          {
            model: "primary",
            provider: "openai",
            outcome: "error",
            error: "ModelHTTPError",
            duration_ms: 30,
          },
          { model: "second", provider: null, outcome: "rejected", error: null, duration_ms: 5 },
        ],
      }),
    ]);

    expect(screen.getByText("2 earlier attempts")).toHaveAttribute(
      "title",
      "primary: failed with ModelHTTPError\nsecond: response rejected",
    );
  });

  it("marks nothing on a recording made before attempts were recorded", () => {
    renderWaterfall([request()]);

    expect(screen.queryByText(/incomplete|replaced|earlier attempt/)).not.toBeInTheDocument();
  });

  it("marks the request whose prompt cache collapsed, and an expiry apart from a bust", () => {
    renderWaterfall([
      request(),
      request({ index: 1, cache: "bust", cache_missed_tokens: 41200 }),
      request({ index: 2, cache: "expired", cache_missed_tokens: 900 }),
    ]);

    expect(screen.getByText("cache bust")).toHaveAttribute(
      "title",
      expect.stringContaining("41,200 cached tokens not read back"),
    );
    expect(screen.getByText("cache expired")).toHaveAttribute(
      "title",
      expect.stringContaining("had expired"),
    );
  });

  it("marks nothing where the cache held", () => {
    renderWaterfall([request()]);
    expect(screen.queryByText(/cache (bust|expired)/)).toBeNull();
  });

  it("scales each bar against the slowest request, not the run", () => {
    const { container } = renderWaterfall([
      request({ index: 0, duration_ms: 200 }),
      request({ index: 1, duration_ms: 800 }),
    ]);

    const widths = [...container.querySelectorAll<HTMLElement>("[style*='width']")].map(
      (bar) => bar.style.width,
    );
    expect(widths).toEqual(["25%", "100%"]);
  });

  it("keeps a near-instant request visible rather than infinitely thin", () => {
    const { container } = renderWaterfall([
      request({ index: 0, duration_ms: 0 }),
      request({ index: 1, duration_ms: 5000 }),
    ]);

    expect(container.querySelector<HTMLElement>("[style*='width']")?.style.width).toBe("4%");
  });

  it("names what the model asked to call next", () => {
    renderWaterfall([request({ tool_calls: ["search_knowledge", "create_chart"] })]);

    expect(screen.getByText("search_knowledge, create_chart")).toBeVisible();
  });

  it("marks the request that raised, by class and never by message", () => {
    // The entry an operator is looking for: a run that died on its fourth
    // request and one that died on its first are the same red row otherwise.
    renderWaterfall([request({ index: 0 }), request({ index: 1, failed: "TimeoutError" })]);

    expect(screen.getByText("TimeoutError")).toBeVisible();
  });

  it("says a run made no request rather than drawing an empty list", () => {
    renderWaterfall([]);

    expect(screen.getByText("This run made no model request.")).toBeVisible();
  });
});
