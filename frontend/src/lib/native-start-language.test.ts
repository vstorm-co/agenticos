import { afterEach, expect, it, vi } from "vitest";
import { TRANSLATIONS } from "../../../desktop/ui/translations.js";
import { languageOf, startLanguage, translated } from "../../../desktop/ui/language.js";

afterEach(() => {
  localStorage.clear();
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});
it("recognizes supported languages without accepting a URL as a locale", () => {
  expect(languageOf("pl-PL")).toBe("pl");
  expect(languageOf("TR-tr")).toBe("tr");
  expect(languageOf("fr-FR")).toBe("fr");
  expect(languageOf("nl-BE")).toBe("nl");
  expect(languageOf("uk-UA")).toBe("uk");
  expect(languageOf("VI-vn")).toBe("vi");
  expect(languageOf("zh-CN")).toBe("zh-hans");
  expect(languageOf("zh-Hans-SG")).toBe("zh-hans");
  expect(languageOf("zh-Hans-HK")).toBe("zh-hans");
  expect(languageOf("zh-Hant-CN")).toBe("zh-hant");
  expect(languageOf("zh-HK")).toBe("zh-hant");
  expect(languageOf("zh")).toBe("zh-hans");
  expect(languageOf("zh-hans")).toBe("zh-hans");
  expect(languageOf("zh-TW")).toBe("zh-hant");
  expect(languageOf("zh-Hant-HK")).toBe("zh-hant");
  expect(languageOf("zh-MO")).toBe("zh-hant");
  expect(languageOf("it-IT")).toBe("it");
  expect(languageOf("ro-RO")).toBe("ro");
  expect(languageOf("https://example.com")).toBe("en");
  expect(translated("Get started", "pl")).toBe("Zacznij");
  expect(translated(" Get started ", "pl")).toBe(" Zacznij ");
  expect(translated("Preparing AgenticOS… 50%", "de")).toBe("AgenticOS wird vorbereitet… 50%");
  expect(translated("Welcome to AgenticOS", "nl")).toBe("Welkom bij AgenticOS");
  expect(translated("Welcome to AgenticOS", "uk")).toBe("Вітаємо в AgenticOS");
  expect(translated("Provider detail", "pl")).toBe("Provider detail");
});
it("localizes shell controls and passes the language to the native connection", async () => {
  localStorage.setItem("agenticos:start-language", "pl");
  document.body.innerHTML =
    '<select id="language"><option value="en">English</option><option value="pl">Polski</option></select><h1>Get started</h1><input placeholder="Add now or later"><div class="instance-list">Get started</div><p class="error">Get started</p>';
  const invoke = vi.fn().mockResolvedValue(undefined);
  await startLanguage(invoke);
  expect(document.documentElement.lang).toBe("pl");
  expect(document.querySelector("h1")?.textContent).toBe("Zacznij");
  expect(document.querySelector("input")?.placeholder).toBe("Dodaj teraz lub później");
  expect(document.querySelector(".instance-list")?.textContent).toBe("Get started");
  expect(document.querySelector(".error")?.textContent).toBe("Get started");
  expect(invoke).toHaveBeenCalledWith("set_onboarding_language", { language: "pl" });
});

it("uses Ukrainian system preferences in the native start", async () => {
  vi.spyOn(window.navigator, "language", "get").mockReturnValue("uk-UA");
  document.body.innerHTML =
    '<select id="language"><option value="en">English</option><option value="uk">Українська</option></select><h1>Get started</h1>';
  const invoke = vi.fn().mockResolvedValue(undefined);

  await startLanguage(invoke);

  expect(document.documentElement.lang).toBe("uk");
  expect(document.querySelector("h1")?.textContent).toBe("Почати");
  expect(invoke).toHaveBeenCalledWith("set_onboarding_language", { language: "uk" });
});

it.each([
  "pl",
  "de",
  "tr",
  "fr",
  "pt",
  "nl",
  "uk",
  "vi",
  "zh-hans",
  "zh-hant",
  "bg",
  "it",
  "ro",
] as const)("translates the complete native catalog in %s", (locale) => {
  for (const [source, translations] of Object.entries(TRANSLATIONS)) {
    expect(translations, source).toHaveProperty(locale);
    expect(translated(source, locale), source).toBeTruthy();
  }
});

it("keeps French native copy and connection language together", async () => {
  vi.spyOn(window.navigator, "language", "get").mockReturnValue("fr-FR");
  document.body.innerHTML =
    '<select id="language"><option value="en">English</option><option value="fr">Français</option></select><h1>Get started</h1>';
  const invoke = vi.fn().mockResolvedValue(undefined);
  await startLanguage(invoke);
  expect(document.documentElement.lang).toBe("fr");
  expect(document.querySelector("h1")?.textContent).toBe("Commencer");
  expect(invoke).toHaveBeenCalledWith("set_onboarding_language", { language: "fr" });
  expect(translated("Preparing AgenticOS… 50%", "fr")).toBe("Préparation d’AgenticOS… 50%");
});

it("keeps Vietnamese native copy and connection language together", async () => {
  vi.spyOn(window.navigator, "language", "get").mockReturnValue("vi-VN");
  document.body.innerHTML =
    '<select id="language"><option value="en">English</option><option value="vi">Tiếng Việt</option></select><h1>Get started</h1>';
  const invoke = vi.fn().mockResolvedValue(undefined);
  await startLanguage(invoke);
  expect(document.documentElement.lang).toBe("vi");
  expect(document.querySelector("h1")?.textContent).toBe("Bắt đầu");
  expect(invoke).toHaveBeenCalledWith("set_onboarding_language", { language: "vi" });
  expect(translated("Continue setup", "vi")).toBe("Tiếp tục thiết lập");
  expect(translated("Your workspace could not start", "vi")).toBe("Không khởi động được workspace");
});

it("keeps Simplified Chinese native copy and connection language together", async () => {
  vi.spyOn(window.navigator, "language", "get").mockReturnValue("zh-CN");
  document.body.innerHTML =
    '<select id="language"><option value="en">English</option><option value="zh-hans">简体中文</option></select><h1>Get started</h1>';
  const invoke = vi.fn().mockResolvedValue(undefined);
  await startLanguage(invoke);
  expect(document.documentElement.lang).toBe("zh-hans");
  expect(document.querySelector("h1")?.textContent).toBe("开始使用");
  expect(invoke).toHaveBeenCalledWith("set_onboarding_language", { language: "zh-hans" });
  expect(translated("Continue setup", "zh-hans")).toBe("继续设置");
  expect(translated("Preparing AgenticOS… 50%", "zh-hans")).toBe("正在准备 AgenticOS… 50%");
});

it("keeps Traditional Chinese native copy and connection language together", async () => {
  vi.spyOn(window.navigator, "language", "get").mockReturnValue("zh-TW");
  document.body.innerHTML =
    '<select id="language"><option value="en">English</option><option value="zh-hant">繁體中文</option></select><h1>Get started</h1>';
  const invoke = vi.fn().mockResolvedValue(undefined);
  await startLanguage(invoke);
  expect(document.documentElement.lang).toBe("zh-hant");
  expect(document.querySelector("h1")?.textContent).toBe("開始使用");
  expect(invoke).toHaveBeenCalledWith("set_onboarding_language", { language: "zh-hant" });
  expect(translated("Continue setup", "zh-hant")).toBe("繼續設定");
});

it("keeps Italian native copy and connection language together", async () => {
  vi.spyOn(window.navigator, "language", "get").mockReturnValue("it-IT");
  document.body.innerHTML =
    '<select id="language"><option value="en">English</option><option value="it">Italiano</option></select><h1>Get started</h1>';
  const invoke = vi.fn().mockResolvedValue(undefined);
  await startLanguage(invoke);
  expect(document.documentElement.lang).toBe("it");
  expect(document.querySelector("h1")?.textContent).toBe("Inizia");
  expect(invoke).toHaveBeenCalledWith("set_onboarding_language", { language: "it" });
  expect(translated("Continue setup", "it")).toBe("Continua configurazione");
  expect(translated("Preparing AgenticOS… 50%", "it")).toBe("Preparazione di AgenticOS… 50%");
});

it("keeps Romanian native copy and connection language together", async () => {
  vi.spyOn(window.navigator, "language", "get").mockReturnValue("ro-RO");
  document.body.innerHTML =
    '<select id="language"><option value="en">English</option><option value="ro">Română</option></select><h1>Get started</h1>';
  const invoke = vi.fn().mockResolvedValue(undefined);
  await startLanguage(invoke);
  expect(document.documentElement.lang).toBe("ro");
  expect(document.querySelector("h1")?.textContent).toBe("Începe");
  expect(invoke).toHaveBeenCalledWith("set_onboarding_language", { language: "ro" });
  expect(translated("Continue setup", "ro")).toBe("Continuă configurarea");
  expect(translated("Preparing AgenticOS… 50%", "ro")).toBe("Se pregătește AgenticOS… 50%");
});
