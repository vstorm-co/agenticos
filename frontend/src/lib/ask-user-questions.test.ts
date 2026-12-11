import { describe, expect, it } from "vitest";

import { toAskUserQuestions } from "./ask-user-questions";

describe("toAskUserQuestions", () => {
  it("reads the server's questions into the card's shape", () => {
    expect(
      toAskUserQuestions([
        {
          question: "How formal?",
          header: "Tone",
          options: [{ label: "Formal", description: "For customers" }],
          multi_select: true,
          allow_custom: false,
        },
        { question: "Anything else?", allow_custom: true },
      ]),
    ).toEqual([
      {
        question: "How formal?",
        header: "Tone",
        options: [{ label: "Formal", description: "For customers" }],
        multiSelect: true,
        allowCustom: false,
      },
      {
        question: "Anything else?",
        header: undefined,
        options: [],
        multiSelect: false,
        allowCustom: true,
      },
    ]);
  });
});

describe("toAskUserQuestions, every setting carried", () => {
  it("keeps the request it answers, the answer's shape and each option's own label", () => {
    expect(
      toAskUserQuestions(
        [
          {
            question: "Which regions?",
            header: "Regions",
            options: [{ label: "EU", label_key: "runtimeYes" }],
            multi_select: true,
            multiline: true,
            initial_value: "EU",
            allow_empty: false,
            max_answer_length: 200,
            min_selections: 1,
            max_selections: 2,
            allow_custom: false,
          },
        ],
        "req-1",
      ),
    ).toEqual([
      {
        question: "Which regions?",
        requestId: "req-1",
        multiline: true,
        initialValue: "EU",
        allowEmpty: false,
        maxAnswerLength: 200,
        header: "Regions",
        options: [{ label: "EU", label_key: "runtimeYes", labelKey: "runtimeYes" }],
        multiSelect: true,
        minSelections: 1,
        maxSelections: 2,
        allowCustom: false,
      },
    ]);
  });
});
