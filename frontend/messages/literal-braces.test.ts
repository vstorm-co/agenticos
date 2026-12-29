import {
  parse,
  TYPE,
  type MessageFormatElement,
  type PluralElement,
  type SelectElement,
} from "@formatjs/icu-messageformat-parser";
import { describe, expect, it } from "vitest";
import { createTranslator, type AbstractIntlMessages } from "next-intl";

import en from "./en.json";
import { loadCatalog } from "../src/test-utils/catalogs";

const bg = await loadCatalog("bg");
const de = await loadCatalog("de");
const fr = await loadCatalog("fr");
const nl = await loadCatalog("nl");
const pl = await loadCatalog("pl");
const pt = await loadCatalog("pt");
const tr = await loadCatalog("tr");
const uk = await loadCatalog("uk");

// These are executable names, wire identifiers or external UI/brand names,
// rather than English product nouns to translate. Keep each exception local.
const protectedUkrainianCopy: Record<string, readonly string[]> = {
  "agents.modelIdOtariHint": ["provider:model"],
  "chat.controls.workOn.skills.on": ["AGENTS.md"],
  "chat.controls.workOn.nativeClaude": ["Claude Agent"],
  "dashboard.widgets.top-people.disclosure": ["runs:view"],
  "mcp.googleOAuthClientHint": ["Use this client for an AI-powered agent"],
  "onboarding.steps.chat-local-skills.body": [".agents", "AGENTS.md"],
  "onboarding.steps.skills-import.body": ["SKILL.md"],
  "pages.workflows.exposureSocketNote": ["/api/v1/ws/workflow-runs"],
  "pages.channels.slackManifestWhy": ["/agent"],
  "pages.channels.mattermostCommandWhy": ["/agent", "agent"],
  "pages.channels.botTokenHintEmail": ["agent@mail.example.com"],
  "pages.vault.connectedAccounts.setup.slack": ["Agents MCP Server"],
  "pages.vault.connectedAccounts.setup.slackMcp": ["Agents → MCP Server"],
  "pages.runs.runsViewIsMissing": ["runs:view"],
  "skills.github.found": ["SKILL.md"],
  "skills.github.problem.invalid_skill": ["SKILL.md"],
  "skills.github.problem.skill_missing": ["SKILL.md"],
  "skills.github.problem.skill_renamed": ["SKILL.md"],
  "skills.package.description": ["SKILL.md"],
  "ui.resourceUnavailable.runsPermission": ["runs:view"],
  "desktop.settings.externalAgents.cursorHelp": ["agent login", "agent status", "agent"],
  "workflows.triggerHintApi": ["/api/v1/workflow-runs"],
  "apiKeys.personalMcpWhy": ["agents:run"],
  "capabilityConfig.sandbox.session_scope.description": ["run", "agent"],
  "remoteAgents.cardUrlHint": ["/.well-known/agent-card.json"],
  "datasets.scoring.answerHidden": ["runs:view"],
  "authoring.newSkill.permission": ["skills:edit"],
  "improvement.permissionRuns": ["runs:view"],
};

function literalText(nodes: readonly MessageFormatElement[]): string {
  return nodes
    .flatMap((node) => {
      if (node.type === TYPE.literal) return [node.value];
      if (node.type === TYPE.tag) return [literalText(node.children)];
      if (node.type === TYPE.plural || node.type === TYPE.select) {
        return Object.values(node.options).map((option) => literalText(option.value));
      }
      return [];
    })
    .join(" ");
}

describe("Ukrainian console rendering", () => {
  const t = createTranslator({ locale: "uk", messages: uk as AbstractIntlMessages });

  it("translates product nouns while preserving explicitly identified code and brands", () => {
    const source = new Map(entries(en));
    const untranslated = entries(uk).flatMap(([key, message]) => {
      let text = literalText(parse(message));
      for (const protectedText of protectedUkrainianCopy[key] ?? []) {
        expect(source.get(key), `${key}: protected identifier`).toContain(protectedText);
        expect(text, `${key}: protected identifier`).toContain(protectedText);
        text = text.replaceAll(protectedText, "");
      }
      return /\b(?:agents?|runs?|skills?|providers?|datasets?|budgets?|vault|routines?|evals?)\b/i.test(
        text,
      )
        ? [key]
        : [];
    });
    expect(untranslated).toEqual([]);
  });

  it("shows a literal template example without treating its name as an argument", () => {
    expect(t("agents.variablesHint")).toBe(
      "Укажіть {{name}} в інструкціях або натисніть змінну, щоб вставити її. Значення підставляються на початку кожної розмови.",
    );
  });

  it("quotes resource names without exposing escaped ICU braces or down arrows", () => {
    expect(t("kb.useSourceInCollection", { name: "GitHub" })).toBe(
      "Використовувати «GitHub» у базі знань",
    );
    expect(t("skills.page.changeVersion.fork", { name: "support-v2" })).toBe(
      "Відгалуження «support-v2», найновіша версія",
    );
  });

  it.each([
    [1, "1 навичка"],
    [2, "2 навички"],
    [5, "5 навичок"],
    [11, "11 навичок"],
    [21, "21 навичка"],
    [22, "22 навички"],
    [1.5, "1,5 навички"],
  ])("renders skill counts at Ukrainian plural boundaries (%s)", (count, expected) => {
    expect(t("agents.skillCount", { count })).toBe(expected);
  });
});

function entries(value: unknown, prefix = ""): [string, string][] {
  if (typeof value === "string") return [[prefix, value]];
  if (value === null || typeof value !== "object") throw new Error("Invalid message catalog");
  return Object.entries(value).flatMap(([key, child]) =>
    entries(child, prefix ? `${prefix}.${key}` : key),
  );
}

function choiceKey(node: PluralElement | SelectElement): string {
  return JSON.stringify(
    node.type === TYPE.plural
      ? [node.type, node.value, node.pluralType, node.offset]
      : [node.type, node.value],
  );
}

/** Compare rendered literal braces, never the braces that belong to ICU syntax. */
function sameLiteralBraces(source: string, translation: string): boolean {
  const original = parse(source);
  const translated = parse(translation);
  const choices = new Map<string, Set<string>>();
  let hasBraces = false;

  function collect(nodes: readonly MessageFormatElement[]): void {
    for (const node of nodes) {
      if (node.type === TYPE.literal) hasBraces ||= /[{}]/.test(node.value);
      else if (node.type === TYPE.tag) collect(node.children);
      else if (node.type === TYPE.plural || node.type === TYPE.select) {
        const key = choiceKey(node);
        const options = choices.get(key) ?? new Set<string>();
        choices.set(key, options);
        for (const [name, option] of Object.entries(node.options)) {
          options.add(name);
          collect(option.value);
        }
      }
    }
  }
  collect(original);
  collect(translated);
  if (!hasBraces) return true;

  const selected = new Map<string, string>();
  function signature(nodes: readonly MessageFormatElement[]): string {
    return nodes
      .map((node) => {
        if (node.type === TYPE.literal) return node.value.replace(/[^{}]/g, "");
        if (node.type === TYPE.tag) return signature(node.children);
        if (node.type === TYPE.plural || node.type === TYPE.select) {
          const option = selected.get(choiceKey(node)) ?? "other";
          // A locale may add few/many/zero branches. Compare each with the
          // English other branch when English does not name that category.
          const branch = node.options[option] ?? node.options.other;
          if (branch === undefined) throw new Error("An ICU choice must have an other branch");
          return signature(branch.value);
        }
        return "";
      })
      .join("");
  }

  const variants = [...choices];
  function compare(index: number): boolean {
    const choice = variants[index];
    if (choice === undefined) return signature(original) === signature(translated);
    for (const option of choice[1]) {
      selected.set(choice[0], option);
      if (!compare(index + 1)) return false;
    }
    return true;
  }
  return compare(0);
}

describe("literal brace contract", () => {
  it("ignores ICU arguments, select keys and rich-text tags", () => {
    expect(
      sameLiteralBraces(
        "<strong>{kind, select, agent {{name}} other {None}}</strong>",
        "<strong>{kind, select, agent {{name}} other {Немає}}</strong>",
      ),
    ).toBe(true);
  });

  it("preserves escaped template examples inside rich text", () => {
    expect(
      sameLiteralBraces("Use <code>'{{name}}'</code>", "Використовуйте <code>'{{name}}'</code>"),
    ).toBe(true);
    expect(sameLiteralBraces("Write '{{name}}'", "Запишіть '{''{' name'}'")).toBe(false);
  });

  it("uses the English other branch for additional locale plural categories", () => {
    const source = "{count, plural, one {'{row}'} other {'{rows}'}}";
    expect(
      sameLiteralBraces(
        source,
        "{count, plural, one {'{рядок}'} few {'{рядки}'} many {'{рядків}'} other {'{рядка}'}}",
      ),
    ).toBe(true);
    expect(
      sameLiteralBraces(
        source,
        "{count, plural, one {'{рядок}'} few {'{рядки}'} many {'}'рядків'}'} other {'{рядка}'}}",
      ),
    ).toBe(false);
  });

  it("checks select branches separately so one lost brace cannot cancel another", () => {
    expect(
      sameLiteralBraces(
        "{kind, select, first {'{first}'} other {'{other}'}}",
        "{kind, select, first {'{first'} other {'}{other}'}}",
      ),
    ).toBe(false);
  });

  it("rejects braces substituted for typographic quotation marks", () => {
    expect(sameLiteralBraces("Use “{name}”", "Використовуйте '}'{name}'}'")).toBe(false);
  });
});

describe.each([
  ["bg", bg],
  ["de", de],
  ["fr", fr],
  ["nl", nl],
  ["pl", pl],
  ["pt", pt],
  ["tr", tr],
  ["uk", uk],
])("%s literal copy", (_locale, catalog) => {
  const original = new Map(entries(en));

  it("preserves literal braces in every ICU choice", () => {
    const mismatches = entries(catalog).flatMap(([key, translated]) => {
      const source = original.get(key);
      return source !== undefined && !sameLiteralBraces(source, translated) ? [key] : [];
    });
    expect(mismatches).toEqual([]);
  });

  it("does not substitute down arrows for quotation marks or dashes", () => {
    const mismatches = entries(catalog)
      .filter(([key, translated]) => translated.includes("⇩") && !original.get(key)?.includes("⇩"))
      .map(([key]) => key);
    expect(mismatches).toEqual([]);
  });
});
