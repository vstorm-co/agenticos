import Decimal from "decimal.js";
import type { CurrencyContext, ReportingQuote } from "@/lib/currency-api";

// Keep financial arithmetic independent of graph/widget Decimal configuration.
const Money = Decimal.clone({ precision: 128, rounding: Decimal.ROUND_HALF_EVEN });
type Amount = string | number | null | undefined;
export interface CurrencyAmount {
  amount: string;
  currency: string;
}
export interface MonetaryTerm extends CurrencyAmount {
  units_per_usd: string;
  cost_usd: string;
}
export interface MonetaryWrite {
  usd: string;
  input: CurrencyAmount;
}
interface MoneyDisplay {
  currency: string | null;
  runCost(value: Amount, partial: boolean, locale: string): string;
  available: boolean;
  quote: string | null;
  amount(value: Amount): number | null;
  inputValue(value: Amount, locale?: string): string;
  plan(value: string, locale?: string): MonetaryWrite | null;
  /**
   * An amount, missing read as zero. Without `digits` it is the console's one
   * money reading (see `shown`); pass `digits` only where a layout needs a
   * fixed width, such as a rolling counter.
   */
  format(value: Amount, locale: string, digits?: number): string;
  /** The same reading, with a missing cost as "—" rather than zero. */
  cost(value: Amount, locale: string): string;
  formatAmount(value: number | null, locale: string, digits?: number): string;
  /**
   * US dollar amounts added up in this currency as they are shown: each converted and
   * rounded to the cent first, so the total equals the sum of the parts printed beside
   * it. Null without a rate.
   */
  total(values: readonly Amount[]): string | null;
  /** An amount already in this currency, such as a `total`, in the one money reading. */
  reported(value: Amount, locale: string): string;
}

function decimal(value: Amount): Decimal | null {
  const raw = String(value ?? 0).trim();
  if (!raw || raw.length > 128) return null;
  try {
    const parsed = new Money(raw);
    // Bound exponent before toFixed: arbitrary user exponents must not allocate
    // millions of digits. Owner schemas apply their narrower domain limits.
    return parsed.isFinite() && Math.abs(parsed.e) <= 80 ? parsed : null;
  } catch {
    return null;
  }
}

function localized(value: Decimal, currency: string, locale: string, digits: number): string {
  const fixed = value.toFixed(digits);
  const [integer = "0", fraction = ""] = fixed.split(".");
  const whole = BigInt(integer);
  const number = new Intl.NumberFormat(locale, {
    ...(currency === "USD" ? {} : { style: "currency", currency, currencyDisplay: "code" }),
    useGrouping: "always",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  const parts = number.formatToParts(whole === BigInt(0) && value.isNegative() ? -0 : whole);
  const renderedFraction = new Intl.NumberFormat(locale, {
    useGrouping: false,
    minimumIntegerDigits: Math.max(1, digits),
  }).format(BigInt(fraction || "0"));
  const rendered = parts
    .map((part) => (part.type === "fraction" ? renderedFraction : part.value))
    .join("");
  return currency === "USD" ? `$${rendered}` : rendered;
}

/**
 * Amounts in one currency added up the way they are read: each rounded to the cent
 * first, so a total equals the sum of the parts shown beside it. A missing amount
 * counts as zero. Dollar amounts shown in another currency add up with `total`.
 */
export function sumOfCents(amounts: readonly Amount[]): string {
  return amounts
    .reduce<Decimal>(
      (total, value) => total.plus((decimal(value) ?? new Money(0)).toDecimalPlaces(2)),
      new Money(0),
    )
    .toFixed(2);
}

const CENT = new Money("0.01");
const SMALLEST_SHOWN = new Money("0.0001");

/**
 * The one money reading: cents (`$0.00`, `$12.50`), and four places only for a
 * non-zero amount under a cent (`$0.0042`), which two would print as free.
 * Below a hundredth of a cent it is `< $0.0001`, never `$0.0000`.
 */
function shown(value: Decimal, currency: string, locale: string): string {
  const absolute = value.abs();
  if (absolute.isZero()) return localized(absolute, currency, locale, 2);
  if (absolute.lt(SMALLEST_SHOWN)) {
    return `${value.isNegative() ? "> -" : "< "}${localized(SMALLEST_SHOWN, currency, locale, 4)}`;
  }
  return localized(value, currency, locale, absolute.lt(CENT) ? 4 : 2);
}

/** The persisted reporting quote is shared by displays and limit entry.
 * Current pricing rates intentionally do not revalue historical reporting.
 */
export function moneyFor(context: CurrencyContext | null): MoneyDisplay {
  const currency = context?.currency ?? null;
  const parsedRate =
    context?.reporting_units_per_usd == null ? null : decimal(context.reporting_units_per_usd);
  const rate = parsedRate?.gt(0) ? parsedRate : null;
  const available = currency !== null && rate !== null;
  const converted = (value: Amount): Decimal | null => {
    const usd = decimal(value);
    return rate !== null && usd !== null ? usd.mul(rate) : null;
  };
  const amount = (value: Amount): number | null => {
    const result = converted(value)?.toNumber();
    return result !== undefined && Number.isFinite(result) ? result : null;
  };
  const inputValue = (value: Amount, locale?: string): string => {
    const text = value == null ? "" : (converted(value)?.toFixed() ?? "");
    const separator = locale
      ? new Intl.NumberFormat(locale).formatToParts(1.1).find((part) => part.type === "decimal")
          ?.value
      : ".";
    return separator && separator !== "." ? text.replace(".", separator) : text;
  };
  const plan = (value: string, locale?: string): MonetaryWrite | null => {
    const separator = locale
      ? new Intl.NumberFormat(locale).formatToParts(1.1).find((part) => part.type === "decimal")
          ?.value
      : ".";
    const normalized = separator && separator !== "." ? value.replaceAll(separator, ".") : value;
    const original = decimal(normalized);
    if (
      !available ||
      currency === null ||
      rate === null ||
      original === null ||
      original.isNegative()
    )
      return null;
    const usd = currency === "USD" ? original : original.div(rate).toDecimalPlaces(6);
    if (original.gt(0) && usd.isZero()) return null;
    return { usd: usd.toFixed(), input: { amount: original.toFixed(), currency } };
  };
  const formatAmount = (value: number | null, locale: string, digits = 2): string => {
    const parsed = value === null ? null : decimal(value);
    return parsed === null || currency === null || !available
      ? "—"
      : localized(parsed, currency, locale, digits);
  };
  const format = (value: Amount, locale: string, digits?: number): string => {
    const result = converted(value);
    if (result === null || currency === null) return "—";
    return digits === undefined
      ? shown(result, currency, locale)
      : localized(result, currency, locale, digits);
  };
  const total = (values: readonly Amount[]): string | null =>
    rate === null
      ? null
      : values
          .reduce<Decimal>(
            (sum, value) => sum.plus((converted(value) ?? new Money(0)).toDecimalPlaces(2)),
            new Money(0),
          )
          .toFixed(2);
  const reported = (value: Amount, locale: string): string => {
    const parsed = value == null ? null : decimal(value);
    return parsed === null || currency === null || !available
      ? "—"
      : shown(parsed, currency, locale);
  };
  const cost = (value: Amount, locale: string): string => {
    const result = value == null ? null : converted(value);
    return result === null || currency === null ? "—" : shown(result, currency, locale);
  };
  return {
    currency,
    available,
    quote: rate?.toFixed() ?? null,
    amount,
    inputValue,
    plan,
    format,
    formatAmount,
    total,
    reported,
    cost,
    runCost(value, partial, locale) {
      const shown = cost(value, locale);
      if (!partial || shown === "—") return shown;
      return shown.startsWith("<") || shown.startsWith(">")
        ? `> ${format("0", locale)}`
        : `${shown}+`;
    },
  };
}

/** Compare canonical USD without a binary-float round trip. */
export function compareUsd(left: string, right: string | number): number | null {
  const a = decimal(left),
    b = decimal(right);
  return a === null || b === null ? null : a.comparedTo(b);
}

/** Normalize a validated API amount for a draft without converting its unit. */
export function canonicalUsd(value: Amount): string {
  if (value == null || value === "") return "";
  const parsed = decimal(value);
  // i18n-exempt: an invalid typed API amount is a contract failure, not form copy.
  if (parsed === null) throw new TypeError("Invalid accounting USD amount");
  return parsed.toFixed();
}

/** An average in accounting units; rounding belongs only to its final display. */
export function averageUsd(total: string, count: number): string | null {
  const amount = decimal(total);
  return amount !== null && Number.isSafeInteger(count) && count >= 0
    ? amount.div(Math.max(1, count)).toFixed()
    : null;
}

/** Sign changes retain the API decimal string instead of a binary-number conversion. */
export function negateUsd(value: string): string | null {
  return decimal(value)?.negated().toFixed() ?? null;
}

/** Sum available canonical receipts without changing their accounting unit. */
export function sumUsd(...values: string[]): string | null {
  let sum = new Money(0);
  for (const value of values) {
    const parsed = decimal(value);
    if (parsed === null) return null;
    sum = sum.plus(parsed);
  }
  return sum.toFixed();
}

/** Notifications retain their own quote; old rows explicitly remain USD. */
export function moneyForQuote(quote: ReportingQuote | null): MoneyDisplay {
  return moneyFor({
    currency: quote?.currency ?? "USD",
    default_currency: quote?.currency ?? "USD",
    inherited: false,
    reporting_units_per_usd: quote ? quote.units_per_usd : "1",
    rates: {},
  });
}
