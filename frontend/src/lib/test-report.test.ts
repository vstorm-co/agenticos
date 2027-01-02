import { describe, expect, it } from "vitest";
import { testReport } from "./test-report";

describe("testReport", () => {
  it("reads pytest's summary and the test that failed", () => {
    expect(
      testReport(
        "..F.\nFAILED tests/test_quote.py::test_net - assert 1 == 2\n==== 1 failed, 27 passed in 2.31s ====",
      ),
    ).toEqual({ passed: 27, failed: 1, failures: ["tests/test_quote.py::test_net"] });
  });

  it("reads vitest's and jest's, colours and all", () => {
    expect(
      testReport(
        " FAIL  src/a.test.ts > adds up\n FAIL  src/a.test.ts > adds up\n\u001b[2m      Tests \u001b[22m 1 failed | 2 passed (3)",
      ),
    ).toEqual({ passed: 2, failed: 1, failures: ["src/a.test.ts > adds up"] });
    expect(testReport("Tests:       3 passed, 3 total")).toEqual({
      passed: 3,
      failed: 0,
      failures: [],
    });
  });

  it("leaves everything else alone", () => {
    expect(testReport("27 passed the exam")).toBeNull();
    expect(testReport("3 passed, 1 error in 0.20s")).toBeNull();
  });
});
