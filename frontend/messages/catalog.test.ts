import { describe, expect, it } from "vitest";
import { createTranslator } from "next-intl";
import { parse, TYPE, type MessageFormatElement } from "@formatjs/icu-messageformat-parser";

import { CHAT_NOTIFICATION_CHANNELS } from "../src/lib/notification-preferences-api";

import en from "./en.json";
import { loadCatalog, translator } from "../src/test-utils/catalogs";

const de = await loadCatalog("de");
const pl = await loadCatalog("pl");
const tr = await loadCatalog("tr");
const fr = await loadCatalog("fr");
const nl = await loadCatalog("nl");
const pt = await loadCatalog("pt");
const uk = await loadCatalog("uk");
const bg = await loadCatalog("bg");
const vi = await loadCatalog("vi");
const zhHans = await loadCatalog("zh-hans");
const zhHant = await loadCatalog("zh-hant");
const itCatalog = await loadCatalog("it");
const ro = await loadCatalog("ro");

/**
 * That the catalog holds copy, and only copy.
 *
 * A translator opening `pl.json` translates whatever is in `en.json`, and until
 * this test existed 166 of those values were not sentences: 18 Tailwind class
 * lists read back through `cn(t("flexItemsStartGap"))`, and 148 fragments of
 * JavaScript source that nothing read at all - `"; case \"stats\": return"`,
 * `"(null); const [error, setError] = useState"`. Both arrived the same way: the
 * migration that moved copy into the catalog answered a false positive from the
 * guard - `scripts/check_i18n.py` then, `frontend/scripts/check-i18n.ts` since #395 -
 * by minting a key instead of marking the line `i18n-exempt`.
 *
 * The guard cannot see either, and the parser did not change that. Its offence sweep
 * skips a `className` attribute and a `cn()` argument, and a class list reaching `cn()`
 * through `t()` is neither; its `missingKeys` sweep only asks whether a key a component
 * reads exists, which it did. So the check has to run over the catalog rather than over the source,
 * and it is cheap: a value is copy, or it is one of two shapes nobody reads.
 */

/** Utilities that stand alone: `flex`, `border`, `group`. */
const BARE = new Set(
  (
    "group peer flex grid hidden block inline absolute relative fixed sticky contents isolate " +
    "truncate italic underline uppercase lowercase capitalize antialiased visible invisible " +
    "collapse static border rounded shadow ring outline transition filter grow shrink table"
  ).split(" "),
);

/** What a utility's first segment can be: `items-start`, `text-[10px]`, `sm:inline`. */
const PREFIX = new Set(
  (
    "items justify self content place gap space p px py pt pb pl pr m mx my mt mb ml mr " +
    "w h min max size text bg border rounded shadow overflow font leading tracking " +
    "transition ring outline opacity z top left right bottom inset shrink grow basis order " +
    "whitespace cursor select pointer backdrop animate duration ease delay translate scale " +
    "rotate skew origin object aspect columns col row divide list align table resize scroll " +
    "touch will filter blur brightness contrast grayscale invert saturate sepia from via to " +
    "fill stroke caret accent appearance sr line indent break hyphens float clear flex grid " +
    "inline place backface mix isolation snap sm md lg xl"
  ).split(" "),
);

const VARIANT = /^(?:[a-z0-9-]+|\[[^\]]+\]|data-\[[^\]]+\]):/;

function isUtility(token: string): boolean {
  let rest = token.replace(/^!/, "");
  while (VARIANT.test(rest)) rest = rest.slice(rest.indexOf(":") + 1);
  rest = rest.replace(/^-/, "");
  if (BARE.has(rest)) return true;
  const dash = rest.indexOf("-");
  return dash > 0 && PREFIX.has(rest.slice(0, dash));
}

/** Two or more tokens, every one of them a Tailwind utility. */
function isClassList(value: string): boolean {
  const tokens = value.split(/\s+/);
  return tokens.length > 1 && tokens.every(isUtility);
}

/**
 * Punctuation and keywords a sentence never holds, in any language this ships in.
 *
 * ICU is what makes the list this careful: `{count, plural, =1 {…} other {#…}}`
 * puts braces, `=` and `#` inside perfectly good copy, so none of those can be a
 * signal. Square brackets and a backslash can - and a backtick cannot, because
 * `mcp.authTokenHint` quotes a header name in one.
 *
 * The shape rules on the last line are for the fragments with no keyword in them
 * at all. A ternary between two JSX branches leaves `") : isUser ? ("`, and a
 * line the extractor cut mid-statement leaves `"; return"` and
 * `"; onChange: (value: Record"`: nothing a keyword catches, but no sentence
 * begins with a closing bracket, ends with an opening one, or ends on `return`.
 * Twenty-four values only these reach.
 */
const SOURCE = new RegExp(
  [
    "=>|===|!==|\\?\\?|\\?\\.|&&|\\|\\|",
    "\\buse(?:State|Effect|Memo|Ref|Callback)\\b",
    "\\bconst\\s+[[{\\w]|\\blet\\s+[[{\\w]+\\s*=|\\breturn\\s*[(;]",
    '\\breturn\\s+(?:null|true|false)\\b|\\bclassName\\b|\\bcase\\s+"|\\btypeof\\b',
    "[[\\]\\\\^~]",
    "\\bnull\\b|\\bundefined\\b|\\.(?:map|filter|join|push)\\(|\\.length\\b",
    "\\bset[A-Z]\\w*\\(",
    // `Custom (minutes):` is a label, so `):` at the end of a value is not a
    // signal - `) :` with something after it is.
    "^[;)\\]}]|[({]\\s*$|\\breturn\\s*$|\\)\\s*:\\s*\\S|\\bif\\s*\\(|:\\s*[A-Z]\\w*\\.",
  ].join("|"),
);

/** A `{noun}` parameter, with or without an ICU format after it. */
const NOUN = /\{\s*noun\s*[},]/;

/**
 * A `KeyboardEvent.key` constant, whole. Fifteen of these were parked in the
 * catalog and read back as `e.key === t("enter2")`, which worked only while
 * `pl.json` omitted them - `i18n.ts` merges `en.json` under every locale, so
 * the first translator to render `enter3` as "Wejście" silently killed
 * Enter-to-submit under `pl`, with no error anywhere (#549). A key name is
 * what the browser puts on the event, not copy; components compare the DOM
 * literal, and no message may hold one as its whole value. The list stops at
 * the names that cannot also be a label: `Delete`, `Home` and `End` are real
 * copy (`pages.kb.delete` is a confirm button, "Usuń" under `pl`).
 */
const DOM_KEY = /^(?:Enter|Escape|Tab|Arrow(?:Up|Down|Left|Right))$/;

/**
 * The punctuation a sentence never opens on, and so the signature of half of one.
 *
 * The cheapest of the three rules and the only one that finds a split sentence
 * without reading any JSX, which is the part #141 shows is hard: a value starting
 * `.`, `,`, `:` or `;` is the tail of something whose head is somewhere else, and
 * the head is almost always still hardcoded. A `…` opener is fine - `… and 3 more`
 * is a whole message.
 */
const TAIL = /^[.,:;](?!\w)/;

/** Messages whose amounts arrive with their currency, so a sign in the text is a second one. */
const FORMATTED_AMOUNTS = new Set(["pages.runs.monthAgainstCap"]);

function entries(catalog: unknown, prefix = ""): [string, string][] {
  if (typeof catalog === "string") return [[prefix.replace(/\.$/, ""), catalog]];
  return Object.entries(catalog as Record<string, unknown>).flatMap(([key, value]) =>
    entries(value, `${prefix}${key}.`),
  );
}

/**
 * Both catalogues, and they are not equal evidence.
 *
 * **`en.json` is what proves the fix.** All 166 bad values were in it, and
 * reverting it alone fails these three with 18 class lists, 150 source fragments
 * and 8 `{noun}` messages named.
 *
 * **A translation is a forward guard and passes on `main` too.** Every value in
 * `pl.json` and `de.json` is a translation somebody wrote by hand, and neither
 * ever held any of the three shapes - so the same assertions over them assert
 * nothing about this change. They are here because a locale is added by copying
 * `en.json` and translating downwards, which is exactly how a class list would
 * arrive in a second file having been fixed in the first.
 */
/** Tags a message opens without closing - see the assertion that uses it. */
function unclosedTags(value: string): string[] {
  return [...value.matchAll(/<([a-zA-Z][a-zA-Z0-9]*)>/g)]
    .map(([, tag]) => tag!)
    .filter((tag) => !value.includes(`</${tag}>`));
}

describe.each([
  ["en.json", en],
  ["pl.json", pl],
  ["de.json", de],
  ["tr.json", tr],
  ["fr.json", fr],
  ["nl.json", nl],
  ["pt.json", pt],
  ["uk.json", uk],
  ["vi.json", vi],
  ["zh-hans.json", zhHans],
  ["zh-hant.json", zhHant],
  ["bg.json", bg],
  ["it.json", itCatalog],
  ["ro.json", ro],
])("%s", (_name, catalog) => {
  const all = entries(catalog);

  it("holds no Tailwind class list", () => {
    const offenders = all.filter(([, value]) => isClassList(value)).map(([key]) => key);

    // Translating one hands `cn()` an opaque string it cannot tell from a class
    // name, and the component loses its border, its padding and its layout.
    expect(offenders).toEqual([]);
  });

  it("holds no fragment of source", () => {
    const offenders = all.filter(([, value]) => SOURCE.test(value)).map(([key]) => key);

    expect(offenders).toEqual([]);
  });

  it("interpolates no noun", () => {
    const offenders = all.filter(([, value]) => NOUN.test(value)).map(([key]) => key);

    // A noun the sentence around it has to agree with cannot be a parameter.
    // `{matched} of {total} {noun}` and `Who reaches this {noun}` read as
    // translated and rendered `3 of 40 skills` and `ten agent` under `pl`,
    // because only English leaves a noun undeclined beside a number or after a
    // demonstrative. The noun belongs inside an ICU `plural` or `select`, where
    // each locale writes the form it needs (#362).
    expect(offenders).toEqual([]);
  });

  it("holds no DOM KeyboardEvent.key constant", () => {
    const offenders = all.filter(([, value]) => DOM_KEY.test(value)).map(([key]) => key);

    expect(offenders).toEqual([]);
  });

  it("opens no tag it does not close", () => {
    const offenders = all.filter(([, value]) => unclosedTags(value).length > 0).map(([key]) => key);

    // next-intl parses `<x>…</x>` as rich text, so an angle bracket around a
    // word is a *tag* and not prose. Unclosed, the message fails to parse and
    // `t()` renders the key path - `agents.surfacePageBody` in the middle of a
    // card, where "A link we serve, at /e/<key>" was meant to be. It is the one
    // failure that survives a green suite, because rendering a key throws
    // nothing.
    expect(offenders).toEqual([]);
  });

  it("words workflow steps in plain text: no argument, tag or plural to trip a parse", () => {
    // Written from the registry's English and translated as data, never by a component:
    // a brace or a `<` in it is a parse error (or a lost word) at render, not here.
    const offences = all
      .filter(([key]) => key.startsWith("workflowNodes."))
      .filter(([, value]) => {
        try {
          return parse(value).some((element) => element.type !== TYPE.literal);
        } catch {
          return true;
        }
      })
      .map(([key]) => key);
    expect(offences).toEqual([]);
  });

  it("adds no currency sign to an amount that brings its own", () => {
    const offenders = all
      .filter(([key, value]) => FORMATTED_AMOUNTS.has(key) && value.includes("$"))
      .map(([key]) => key);

    expect(offenders).toEqual([]);
  });

  it("holds no value that opens on punctuation", () => {
    const offenders = all.filter(([, value]) => TAIL.test(value)).map(([key]) => key);

    // No sentence begins with a full stop, so a value that does is the second
    // half of one - and the first half is still in the JSX, in English, under
    // every locale. Eleven were: `. Pick one it does, …` beside `This connection
    // no longer allows`, `, so the label carries the same classes.`,
    // `, error:`. The whole sentence is one message with a tag in it, read with
    // `t.rich` (#425).
    expect(offenders).toEqual([]);
  });
});

describe("the rules themselves", () => {
  it("reads a class list and a source fragment as what they are", () => {
    expect(isClassList("flex items-start gap-3 rounded-xl border p-4 transition-colors")).toBe(
      true,
    );
    expect(isClassList("group absolute top-0 left-0 z-20 h-full w-1.5 cursor-col-resize")).toBe(
      true,
    );
    expect(SOURCE.test('; case "stats": return')).toBe(true);
    expect(SOURCE.test("(null); const [error, setError] = useState")).toBe(true);
    expect(SOURCE.test(") : isUser ? (")).toBe(true);
    expect(SOURCE.test("; return")).toBe(true);
    expect(SOURCE.test("; onChange: (value: Record")).toBe(true);
  });

  it("reads copy as copy, ICU and markdown included", () => {
    expect(isClassList("Showing 1 of 57 documents")).toBe(false);
    expect(SOURCE.test("{count, plural, =1 {1 chunk} other {# chunks}}")).toBe(false);
    expect(SOURCE.test("A static credential, sent as `Authorization: Bearer`.")).toBe(false);
    expect(SOURCE.test("Files will be added to <strong>{name}</strong>")).toBe(false);
    expect(SOURCE.test("Custom (minutes):")).toBe(false);
    expect(SOURCE.test(". Pick one it does, or the agent fails on its first tool call.")).toBe(
      false,
    );
  });

  it("tells a key constant from copy that names a key", () => {
    expect(DOM_KEY.test("Enter")).toBe(true);
    expect(DOM_KEY.test("ArrowDown")).toBe(true);
    expect(DOM_KEY.test("Tab")).toBe(true);
    expect(DOM_KEY.test("Press Enter to send")).toBe(false);
    expect(DOM_KEY.test("Enter an amount in dollars, or leave it empty for no limit.")).toBe(false);
  });

  it("reads an unclosed tag as one, and a closed pair as rich text", () => {
    expect(unclosedTags("A link we serve, at /e/<key>.")).toEqual(["key"]);
    expect(unclosedTags("Files will be added to <strong>{name}</strong>")).toEqual([]);
    expect(unclosedTags("Use <code>--force</code> and read <em>this</em> first")).toEqual([]);
    expect(unclosedTags("a < b, and 3 > 2")).toEqual([]);
  });

  it("tells the tail of a sentence from a whole one", () => {
    expect(TAIL.test(". Pick one it does, or the agent fails on its first tool call.")).toBe(true);
    expect(TAIL.test(", so the label carries the same classes.")).toBe(true);
    expect(TAIL.test(", error:")).toBe(true);
    expect(TAIL.test("Custom (minutes):")).toBe(false);
    expect(TAIL.test("…and {count} more")).toBe(false);
    expect(TAIL.test(".env is never committed")).toBe(false);
  });
});

interface IcuContract {
  arguments: string[];
  tags: string[];
  selectors: string[];
  plurals: string[];
}

function icuContract(message: string): IcuContract {
  const args = new Set<string>();
  const tags = new Set<string>();
  const selectors = new Set<string>();
  const plurals = new Set<string>();
  function visit(nodes: MessageFormatElement[]): void {
    for (const node of nodes) {
      switch (node.type) {
        case TYPE.literal:
        case TYPE.pound:
          continue;
        case TYPE.tag:
          tags.add(node.value);
          visit(node.children);
          continue;
        default:
          args.add(node.value);
      }
      if (node.type === TYPE.select || node.type === TYPE.plural) {
        if (node.type === TYPE.select) {
          for (const key of Object.keys(node.options))
            selectors.add(JSON.stringify([node.value, key]));
        } else {
          plurals.add(
            JSON.stringify([
              node.value,
              node.pluralType,
              node.offset,
              Object.keys(node.options)
                .filter((key) => key.startsWith("="))
                .sort(),
            ]),
          );
        }
        for (const option of Object.values(node.options)) visit(option.value);
      }
    }
  }
  visit(parse(message));
  return {
    arguments: [...args].sort(),
    tags: [...tags].sort(),
    selectors: [...selectors].sort(),
    plurals: [...plurals].sort(),
  };
}

it("French covers the visual workspace, preview tool and onboarding messages", () => {
  const translated = new Map(entries(fr));
  const prefixes = [
    "chat.workspace.",
    "chat.visuals.",
    "capabilityConfig.visuals.",
    "onboarding.steps.chat-workspace-tabs.",
    "onboarding.steps.chat-visual-workspace.",
  ];
  const missing = entries(en)
    .map(([key]) => key)
    .filter(
      (key) =>
        prefixes.some((prefix) => key.startsWith(prefix)) ||
        key === "chat.tools.previewVisual" ||
        key === "chat.tools.previewingVisual",
    )
    .filter((key) => !translated.has(key));
  expect(missing).toEqual([]);
});

it("French leaves the currency symbol to the formatted chat cost", () => {
  expect(fr.chat.usage.threadTotal).toBe("{cost}");
  expect(fr.chat.usage.threadTotalPartial).toBe("≥ {cost}");
});

it("French preserves the arguments, rich-text links and selector values supplied by callers", () => {
  const translated = new Map(entries(fr));
  const mismatches = entries(en).flatMap(([key, message]) => {
    const value = translated.get(key);
    if (value === undefined) return [];
    return JSON.stringify(icuContract(message)) === JSON.stringify(icuContract(value)) ? [] : [key];
  });
  expect(mismatches).toEqual([]);
});

it.each([
  ["Dutch", nl],
  ["Portuguese", pt],
  ["Ukrainian", uk],
])(
  "%s preserves the arguments, rich-text links and selector values supplied by callers",
  (_language, catalog) => {
    const translated = new Map(entries(catalog));
    const mismatches = entries(en).flatMap(([key, message]) => {
      const value = translated.get(key);
      if (value === undefined) return [];
      return JSON.stringify(icuContract(message)) === JSON.stringify(icuContract(value))
        ? []
        : [key];
    });
    expect(mismatches).toEqual([]);
  },
);

describe.each([
  ["Dutch", nl],
  ["Portuguese", pt],
])("%s catalog completeness", (_language, catalog) => {
  it("covers every current console message without obsolete keys", () => {
    const expected = entries(en)
      .map(([key]) => key)
      .filter((key) => !key.startsWith("legal.pl."))
      .sort();
    expect(
      entries(catalog)
        .map(([key]) => key)
        .sort(),
    ).toEqual(expected);
  });
});

it("covers the Ukrainian console and consent controls", () => {
  const sourceKeys = new Set(entries(en).map(([key]) => key));
  const translatedKeys = new Set(entries(uk).map(([key]) => key));
  expect([...translatedKeys].filter((key) => !sourceKeys.has(key))).toEqual([]);
  expect(
    [...sourceKeys].filter((key) => !key.startsWith("legal.") && !translatedKeys.has(key)),
  ).toEqual([]);

  const t = createTranslator({ locale: "uk", messages: uk.legal });
  expect(t("acceptAll")).toBe("Прийняти всі");
  expect(t("rejectOptional")).toBe("Відхилити необов’язкові");
  expect(t("savePreferences")).toBe("Зберегти налаштування");
});

it("keeps technical identifiers and all choices in the Ukrainian onboarding example", () => {
  expect(uk.eventSources.auth.hmac).toContain("SHA-256");
  expect(uk.start.examples.compare.prompt.match(/€\d+/g)).toEqual(
    en.start.examples.compare.prompt.match(/€\d+/g),
  );
});

it("formats Ukrainian plural branches with the actual count", () => {
  const t = createTranslator({ locale: "uk", messages: { inboxCount: uk.nav.inboxCount } });

  expect(t("inboxCount", { count: 1 })).toBe("1 очікує");
  expect(t("inboxCount", { count: 21 })).toBe("21 очікує");
  expect(t("inboxCount", { count: 22 })).toBe("22 очікують");
  expect(t("inboxCount", { count: 25 })).toBe("25 очікують");
  expect(t("inboxCount", { count: 1.5 })).toBe("1,5 очікує");
});

describe.each([
  ["French", fr],
  ["Turkish", tr],
])("%s catalog for Improve, the assistant and evals", (_language, catalog) => {
  it("covers every message of those screens without obsolete keys", () => {
    const screens = ["improvement.", "skillImprovement.", "authoring.", "evals."];
    const ofScreens = (messages: unknown) =>
      entries(messages)
        .map(([key]) => key)
        .filter((key) => screens.some((prefix) => key.startsWith(prefix)))
        .sort();
    expect(ofScreens(catalog)).toEqual(ofScreens(en));
  });
  it("preserves the current screen arguments and selector branches", () => {
    const translated = new Map(entries(catalog));
    const prefixes = ["improvement.", "skillImprovement.", "authoring.", "evals."];
    const mismatches = entries(en).flatMap(([key, message]) => {
      if (!prefixes.some((prefix) => key.startsWith(prefix))) return [];
      const value = translated.get(key);
      return value !== undefined &&
        JSON.stringify(icuContract(message)) === JSON.stringify(icuContract(value))
        ? []
        : [key];
    });
    expect(mismatches).toEqual([]);
  });
});

it.each([
  ["en", en],
  ["pl", pl],
  ["de", de],
  ["fr", fr],
  ["nl", nl],
  ["pt", pt],
  ["uk", uk],
  ["vi", vi],
  ["zh-hans", zhHans],
  ["zh-hant", zhHant],
  ["bg", bg],
  ["it", itCatalog],
  ["ro", ro],
])("%s names a choice Activity has when a knowledge-gap check starts", (_locale, catalog) => {
  expect(catalog.knowledgeGaps.checkStarted).toContain(catalog.pages.runs.sourceSystem);
});

describe("Turkish ICU contracts", () => {
  it("preserves the arguments, rich-text links and selector values supplied by callers", () => {
    const translated = new Map(entries(tr));
    const mismatches = entries(en).flatMap(([key, message]) => {
      const value = translated.get(key);
      if (value === undefined) return [];
      return JSON.stringify(icuContract(message)) === JSON.stringify(icuContract(value))
        ? []
        : [key];
    });
    expect(mismatches).toEqual([]);
  });

  it("detects changed argument and link names or selector values", () => {
    expect(icuContract("<terms>{name}</terms>")).not.toEqual(
      icuContract("<privacy>{name}</privacy>"),
    );
    expect(icuContract("{count}")).not.toEqual(icuContract("{sayi}"));
    expect(icuContract("{role, select, owner {Owner} other {Other}}")).not.toEqual(
      icuContract("{role, select, admin {Admin} other {Other}}"),
    );
  });

  it("allows locale-specific plural categories while preserving exact counts and offsets", () => {
    expect(icuContract("{count, plural, =0 {None} one {# item} other {# items}}")).toEqual(
      icuContract("{count, plural, =0 {Yok} other {# öğe}}"),
    );
    expect(icuContract("{count, plural, =0 {None} other {# items}}")).not.toEqual(
      icuContract("{count, plural, other {# öğe}}"),
    );
  });
});

it.each([en, pl, de])("names every selectable private notification platform", (catalog) => {
  const messages = new Map(entries(catalog));
  for (const channel of CHAT_NOTIFICATION_CHANNELS) {
    expect(messages.get(`notificationRoutes.${channel}`), channel).toBeTruthy();
  }
});

it.each([en, pl, de, tr])(
  "translates the new composer and builder summaries without fallback",
  (catalog) => {
    const messages = new Map(entries(catalog));
    for (const key of [
      "chat.homeInbox.position",
      "agents.buildSummary.variables",
      "agents.buildSummary.voice",
      "agents.buildSummary.starters",
    ]) {
      expect(messages.get(key), key).toBeTruthy();
    }
  },
);

describe.each([
  ["en", en],
  ["pl", pl],
  ["de", de],
  ["fr", fr],
  ["nl", nl],
  ["pt", pt],
  ["tr", tr],
])("%s protected-source copy", (_locale, catalog) => {
  it("provides localized masked labels for both case lists and answer review", () => {
    const messages = new Map(entries(catalog));
    for (const key of ["datasets.maskedConversation", "datasets.scoring.maskedConversation"]) {
      expect(messages.get(key), key).toBeTruthy();
    }
  });
});

describe.each([
  ["en", en],
  ["pl", pl],
  ["de", de],
  ["tr", tr],
])("%s native Odoo node descriptions", (_locale, catalog) => {
  it("renders payload field names as literal copy without ICU arguments", () => {
    const descriptions = Object.entries(catalog.workflowNodes.node)
      .filter(([key]) => key.startsWith("integration_odoo_"))
      .map(([, entry]) => entry.description);
    expect(descriptions.length).toBeGreaterThan(0);
    for (const description of descriptions) {
      expect(icuContract(description).arguments).toEqual([]);
    }
  });
});

it.each([
  ["en", en],
  ["pl", pl],
  ["de", de],
  ["tr", tr],
  ["fr", fr],
  ["nl", nl],
  ["pt", pt],
  ["uk", uk],
  ["vi", vi],
  ["zh-hans", zhHans],
  ["zh-hant", zhHant],
  ["bg", bg],
  ["it", itCatalog],
  ["ro", ro],
])("%s reads out a conversation's cost in the currency it arrives in", (locale, catalog) => {
  const t = createTranslator({ locale, messages: catalog.chat.usage });

  expect(t("threadTotal", { cost: "€0.42" })).toBe("€0.42");
  expect(t("threadTotalPartial", { cost: "€0.42" })).toBe("≥ €0.42");
});

it("names Ukrainian breadcrumb navigation accessibly", () => {
  const t = translator("uk", uk);
  expect(t("dashboard.breadcrumb")).toBe("Навігаційний шлях");
  expect(t("layout.breadcrumb")).toBe("Навігаційний шлях");
  expect(t("workflows.scopeBreadcrumbLabel")).toBe("Область робочого процесу");
});

it("describes Ukrainian agent edits without changing their meaning", () => {
  const t = createTranslator({ locale: "uk", messages: uk.agents });
  expect(t("editedWhen", { when: "30 листопада" })).toBe("Змінено 30 листопада");
});

it("keeps Ukrainian setup reminder copy meaningful at one and twenty-one days", () => {
  const t = createTranslator({ locale: "uk", messages: uk.start.sidebarReminder });
  expect(t("manualTitle")).toBe("Покрокове налаштування");
  expect(t("snoozeDays", { days: 1 })).toBe("Нагадати через 1 день");
  expect(t("snoozeDays", { days: 21 })).toBe("Нагадати через 21 день");
  expect(t("snoozeDays", { days: 22 })).toBe("Нагадати через 22 дні");
  expect(t("snoozeDays", { days: 25 })).toBe("Нагадати через 25 днів");
});

it.each([
  ["pl", pl],
  ["de", de],
  ["tr", tr],
  ["fr", fr],
  ["nl", nl],
  ["pt", pt],
  ["uk", uk],
  ["vi", vi],
  ["zh-hans", zhHans],
  ["zh-hant", zhHant],
  ["bg", bg],
  ["it", itCatalog],
  ["ro", ro],
])("%s names a row's part of the spend, not the act of sharing", (_locale, catalog) => {
  expect([catalog.chat.share, catalog.artifacts.share]).not.toContain(catalog.pages.runs.share);
});

describe("Bulgarian catalogue", () => {
  it("covers the current English catalogue without missing or removed keys", () => {
    expect(
      entries(bg)
        .map(([key]) => key)
        .sort(),
    ).toEqual(
      entries(en)
        .map(([key]) => key)
        .sort(),
    );
  });

  it("preserves every caller argument, rich-text tag and selector", () => {
    const translated = new Map(entries(bg));
    const mismatches = entries(en).flatMap(([key, message]) => {
      const value = translated.get(key);
      return value !== undefined &&
        JSON.stringify(icuContract(message)) === JSON.stringify(icuContract(value))
        ? []
        : [key];
    });
    expect(mismatches).toEqual([]);
  });

  it("formats counts with the two Bulgarian plural forms", () => {
    const t = createTranslator({ locale: "bg", messages: { inboxCount: bg.nav.inboxCount } });

    expect(t("inboxCount", { count: 1 })).toBe("1 чака");
    expect(t("inboxCount", { count: 2 })).toBe("2 чакат");
  });
});

describe("Vietnamese catalogue", () => {
  it("covers the current English catalogue without fallback or removed keys", () => {
    expect(
      entries(vi)
        .map(([key]) => key)
        .sort(),
    ).toEqual(
      entries(en)
        .map(([key]) => key)
        .sort(),
    );
  });

  it("preserves every caller argument, rich-text tag and selector", () => {
    const translated = new Map(entries(vi));
    const mismatches = entries(en).flatMap(([key, message]) => {
      const value = translated.get(key);
      return value !== undefined &&
        JSON.stringify(icuContract(message)) === JSON.stringify(icuContract(value))
        ? []
        : [key];
    });
    expect(mismatches).toEqual([]);
  });

  it("translates readable labels while keeping product names and identifiers", () => {
    expect(vi.agents.signingSecret).toBe("Bí mật ký");
    expect(vi.pages.runs.systemPrompt).toBe("Prompt hệ thống");
    expect(vi.tables.cells.true).toBe("Đúng");
    expect(vi.tables.cells.false).toBe("Sai");
    expect(vi.desktop.blobby.lines.byte["1"]).toBe("Mã thoát 0.");
    expect(vi.artifacts.embedSnippet).toContain("embed");
    expect(vi.notifications.kind.routineBudgetPaused).toContain("budget");
  });
});

describe.each([
  ["Simplified", zhHans],
  ["Traditional", zhHant],
] as const)("%s Chinese catalogue", (_script, chinese) => {
  it("covers the current English catalogue, except the legal documents, without removed keys", () => {
    const sourceKeys = new Set(entries(en).map(([key]) => key));
    const translatedKeys = new Set(entries(chinese).map(([key]) => key));
    expect([...translatedKeys].filter((key) => !sourceKeys.has(key))).toEqual([]);
    // The legal documents stay in English, as in Ukrainian: only the cookie banner is
    // translated, because a contract translated without a lawyer is worse than none.
    expect(
      [...sourceKeys].filter((key) => !key.startsWith("legal.") && !translatedKeys.has(key)),
    ).toEqual([]);
    expect([...translatedKeys].filter((key) => key.startsWith("legal.")).sort()).toEqual(
      entries(uk)
        .map(([key]) => key)
        .filter((key) => key.startsWith("legal."))
        .sort(),
    );
  });

  it("preserves every caller argument, rich-text tag, selector and exact count", () => {
    const translated = new Map(entries(chinese));
    const mismatches = entries(en).flatMap(([key, message]) => {
      const value = translated.get(key);
      if (value === undefined) return [];
      return JSON.stringify(icuContract(message)) === JSON.stringify(icuContract(value))
        ? []
        : [key];
    });
    expect(mismatches).toEqual([]);
  });

  it("writes Chinese without the plural categories Chinese does not have", () => {
    // CLDR gives Chinese the single category `other`; `=N` branches stay for exact counts.
    const foreignCategories = (nodes: MessageFormatElement[]): string[] =>
      nodes.flatMap((node) => {
        if (node.type === TYPE.tag) return foreignCategories(node.children);
        if (node.type !== TYPE.plural && node.type !== TYPE.select) return [];
        const own =
          node.type === TYPE.plural
            ? Object.keys(node.options).filter((key) => !key.startsWith("=") && key !== "other")
            : [];
        return [...own, ...Object.values(node.options).flatMap((o) => foreignCategories(o.value))];
      });
    const offenders = entries(chinese)
      .filter(([, value]) => foreignCategories(parse(value)).length > 0)
      .map(([key]) => key);
    expect(offenders).toEqual([]);
  });

  it("separates Latin words and numbers from Chinese in message text", () => {
    const missingSpace = (nodes: MessageFormatElement[]): boolean =>
      nodes.some((node) => {
        if (node.type === TYPE.tag) return missingSpace(node.children);
        if (node.type === TYPE.select || node.type === TYPE.plural) {
          return Object.values(node.options).some((option) => missingSpace(option.value));
        }
        if (node.type !== TYPE.literal) return false;
        return node.value
          .split(/`[^`]*`/)
          .some((text) => /[\u4e00-\u9fff][A-Za-z0-9]|[A-Za-z0-9][\u4e00-\u9fff]/.test(text));
      });
    const offenders = entries(chinese)
      .filter(([key]) => !key.startsWith("legal."))
      .filter(([, value]) => missingSpace(parse(value)))
      .map(([key]) => key);
    expect(offenders).toEqual([]);
  });
});

describe("Simplified Chinese catalogue", () => {
  it("translates readable labels while keeping the product's own nouns in English", () => {
    expect(zhHans.agents.signingSecret).toBe("签名密钥");
    expect(zhHans.pages.runs.systemPrompt).toBe("系统 prompt");
    expect(zhHans.tables.cells.true).toBe("是");
    expect(zhHans.tables.cells.false).toBe("否");
    expect(zhHans.desktop.blobby.lines.byte["1"]).toBe("退出码 0。");
    expect(zhHans.artifacts.embedSnippet).toBe("embed 代码");
  });

  it("formats counts with the actual number", () => {
    const t = createTranslator({
      locale: "zh-hans",
      messages: { inboxCount: zhHans.nav.inboxCount },
    });
    expect(t("inboxCount", { count: 1 })).toBe("1 项待处理");
    expect(t("inboxCount", { count: 12 })).toBe("12 项待处理");
  });

  it("holds the legal consent controls in Chinese", () => {
    const t = createTranslator({ locale: "zh-hans", messages: zhHans.legal });
    expect(t("acceptAll")).toBe("全部接受");
    expect(t("savePreferences")).toBeTruthy();
  });
});

describe("Traditional Chinese catalogue", () => {
  it("uses Taiwan wording and traditional characters, not converted Simplified wording", () => {
    expect(zhHant.agents.signingSecret).toBe("簽名金鑰");
    expect(zhHant.pages.runs.systemPrompt).toBe("系統 prompt");
    expect(zhHant.tables.cells.true).toBe("是");
    expect(zhHant.tables.cells.false).toBe("否");
    expect(zhHant.artifacts.embedSnippet).toBe("embed 程式碼");
    expect(zhHant.nav.inboxCount).toContain("項待處理");
    expect(createTranslator({ locale: "zh-hant", messages: zhHant.legal })("acceptAll")).toBe(
      "全部接受",
    );
  });

  it("holds no Simplified-only character or mainland term", () => {
    // Characters that exist only in Simplified, and the mainland words OpenCC leaves behind.
    const simplified =
      /[这个为们来时间书门东车见长风马鸟鱼龙网页]|賬|許可權|默認|訪問|構建|計算機|控制檯|信息/;
    const offenders = entries(zhHant)
      .filter(([, value]) => simplified.test(value))
      .map(([key]) => key);
    expect(offenders).toEqual([]);
  });

  it("agrees with the Simplified catalogue on which messages exist", () => {
    expect(entries(zhHant).map(([key]) => key)).toEqual(entries(zhHans).map(([key]) => key));
  });
});

describe("Italian catalogue", () => {
  it("covers the current English catalogue, except the legal documents, without removed keys", () => {
    const sourceKeys = new Set(entries(en).map(([key]) => key));
    const translatedKeys = new Set(entries(itCatalog).map(([key]) => key));
    expect([...translatedKeys].filter((key) => !sourceKeys.has(key))).toEqual([]);
    expect(
      [...sourceKeys].filter((key) => !key.startsWith("legal.") && !translatedKeys.has(key)),
    ).toEqual([]);
    expect([...translatedKeys].filter((key) => key.startsWith("legal.")).sort()).toEqual(
      entries(uk)
        .map(([key]) => key)
        .filter((key) => key.startsWith("legal."))
        .sort(),
    );
  });

  it("preserves every caller argument, rich-text tag, selector and exact count", () => {
    const translated = new Map(entries(itCatalog));
    const mismatches = entries(en).flatMap(([key, message]) => {
      const value = translated.get(key);
      if (value === undefined) return [];
      return JSON.stringify(icuContract(message)) === JSON.stringify(icuContract(value))
        ? []
        : [key];
    });
    expect(mismatches).toEqual([]);
  });

  it("translates readable labels while keeping the product's own nouns in English", () => {
    expect(itCatalog.agents.signingSecret).toBe("Segreto di firma");
    expect(itCatalog.pages.runs.systemPrompt).toBe("Prompt di sistema");
    expect(itCatalog.tables.cells.true).toBe("Vero");
    expect(itCatalog.tables.cells.false).toBe("Falso"); // codespell:ignore falso
    expect(itCatalog.desktop.blobby.lines.byte["1"]).toBe("Codice di uscita 0.");
    expect(itCatalog.artifacts.embedSnippet).toBe("Codice embed");
    expect(itCatalog.notifications.kind.routineBudgetPaused).toContain("budget");
  });

  it("formats counts with the actual number", () => {
    const t = createTranslator({
      locale: "it",
      messages: { inboxCount: itCatalog.nav.inboxCount },
    });
    expect(t("inboxCount", { count: 1 })).toBe("1 in attesa");
    expect(t("inboxCount", { count: 12 })).toBe("12 in attesa");
  });

  it("holds the legal consent controls in Italian", () => {
    const t = createTranslator({ locale: "it", messages: itCatalog.legal });
    expect(t("acceptAll")).toBe("Accetta tutto");
    expect(t("savePreferences")).toBeTruthy();
  });
});

describe("Romanian catalogue", () => {
  it("covers the current English catalogue, except the legal documents, without removed keys", () => {
    const sourceKeys = new Set(entries(en).map(([key]) => key));
    const translatedKeys = new Set(entries(ro).map(([key]) => key));
    expect([...translatedKeys].filter((key) => !sourceKeys.has(key))).toEqual([]);
    expect(
      [...sourceKeys].filter((key) => !key.startsWith("legal.") && !translatedKeys.has(key)),
    ).toEqual([]);
    expect([...translatedKeys].filter((key) => key.startsWith("legal.")).sort()).toEqual(
      entries(uk)
        .map(([key]) => key)
        .filter((key) => key.startsWith("legal."))
        .sort(),
    );
  });

  it("preserves every caller argument, rich-text tag, selector and exact count", () => {
    const translated = new Map(entries(ro));
    const mismatches = entries(en).flatMap(([key, message]) => {
      const value = translated.get(key);
      if (value === undefined) return [];
      return JSON.stringify(icuContract(message)) === JSON.stringify(icuContract(value))
        ? []
        : [key];
    });
    expect(mismatches).toEqual([]);
  });

  it("uses standard comma-below Romanian diacritics and no foreign plural categories", () => {
    const cedillas = entries(ro)
      .filter(([, value]) => /[şŞţŢ]/.test(value))
      .map(([key]) => key);
    expect(cedillas).toEqual([]);

    const foreignCategories = (nodes: MessageFormatElement[]): string[] =>
      nodes.flatMap((node) => {
        if (node.type === TYPE.tag) return foreignCategories(node.children);
        if (node.type !== TYPE.plural && node.type !== TYPE.select) return [];
        const own =
          node.type === TYPE.plural
            ? Object.keys(node.options).filter(
                (key) => !key.startsWith("=") && key !== "one" && key !== "few" && key !== "other",
              )
            : [];
        return [...own, ...Object.values(node.options).flatMap((o) => foreignCategories(o.value))];
      });
    const offenders = entries(ro)
      .filter(([, value]) => foreignCategories(parse(value)).length > 0)
      .map(([key]) => key);
    expect(offenders).toEqual([]);
  });

  it("translates readable labels while keeping the product's own nouns in English", () => {
    expect(ro.agents.signingSecret).toBe("Secret de semnare");
    expect(ro.pages.runs.systemPrompt).toBe("Prompt de sistem"); // codespell:ignore sistem
    expect(ro.tables.cells.true).toBe("Adevărat");
    expect(ro.tables.cells.false).toBe("Fals"); // codespell:ignore fals
    expect(ro.desktop.blobby.lines.byte["1"]).toBe("Cod de ieșire 0.");
    expect(ro.artifacts.embedSnippet).toBe("Cod embed");
    expect(ro.notifications.kind.routineBudgetPaused.toLowerCase()).toContain("budget");
  });

  it("renders Romanian counts across one, few and de-plural boundaries", () => {
    const t = createTranslator({
      locale: "ro",
      messages: {
        inboxCount: ro.nav.inboxCount,
        skillCount: ro.agents.skillCount,
        snoozeDays: ro.start.sidebarReminder.snoozeDays,
      },
    });
    expect(t("inboxCount", { count: 1 })).toBe("1 în așteptare");
    expect(t("inboxCount", { count: 12 })).toBe("12 în așteptare");
    expect(t("skillCount", { count: 1 })).toBe("1 skill");
    expect(t("skillCount", { count: 2 })).toBe("2 skill-uri");
    expect(t("skillCount", { count: 19 })).toBe("19 skill-uri");
    expect(t("skillCount", { count: 20 })).toBe("20 de skill-uri");
    expect(t("skillCount", { count: 102 })).toBe("102 skill-uri");
    expect(t("snoozeDays", { days: 2 })).toBe("Amintește-mi peste 2 zile");
    expect(t("snoozeDays", { days: 25 })).toBe("Amintește-mi peste 25 de zile");
  });

  it("holds the legal consent controls in Romanian", () => {
    const t = createTranslator({ locale: "ro", messages: ro.legal });
    expect(t("acceptAll")).toBe("Acceptă tot");
    expect(t("savePreferences")).toBeTruthy();
  });
});
