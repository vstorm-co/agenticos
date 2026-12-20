"use client";

import { useId, useRef } from "react";

import { cn } from "@/lib/utils";
import { redistribute, type ChoiceSpec } from "./answer-choice-model";

interface Controls<T extends ChoiceSpec["type"]> {
  spec: Extract<ChoiceSpec, { type: T }>;
  values: number[];
  change: (next: number[]) => void;
}

const colors = [
  "bg-indigo-400",
  "bg-teal-400",
  "bg-amber-400",
  "bg-sky-400",
  "bg-rose-400",
  "bg-violet-400",
  "bg-lime-400",
  "bg-orange-400",
];

export function Allocation({ spec, values, change }: Controls<"allocation">) {
  const drag = useRef<{ index: number; initial: number[] } | null>(null);
  const pair = spec.items.length === 2;
  return (
    <fieldset className="min-w-0 text-sm tabular-nums">
      {!pair && (
        <>
          <legend className="flex w-full flex-wrap items-center justify-between gap-1 font-medium">
            <span className="min-w-0 break-words">{spec.title}</span>
            <span className="text-muted-foreground text-xs">
              {spec.total} {spec.unit}
            </span>
          </legend>
          <div aria-hidden className="mt-3 mb-4 flex h-2 overflow-hidden rounded-full">
            {values.map((amount, i) => (
              <span
                key={i}
                style={{ width: `${(amount / spec.total) * 100}%` }}
                className={colors[i]}
              />
            ))}
          </div>
        </>
      )}
      {spec.items.map((item, index) => {
        const remainder = pair && index === 1;
        const amount = values[index];
        return (
          <div key={index} className={cn("min-w-0", remainder && "text-muted-foreground")}>
            <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5">
              <span className="min-w-0 break-words">
                {!pair && (
                  <span
                    aria-hidden
                    className={cn(
                      "me-2 inline-block size-2 rounded-full align-middle",
                      colors[index],
                    )}
                  />
                )}
                {item.label}
              </span>
              <span className={cn(!remainder && "font-semibold")}>
                {amount} {spec.unit}
              </span>
            </div>
            {!remainder && (
              <input
                type="range"
                min={0}
                max={spec.total}
                value={amount}
                aria-label={item.label}
                aria-valuetext={`${amount} ${spec.unit}`}
                className="accent-foreground block h-10 w-full cursor-pointer"
                onChange={(event) => {
                  // Anchor one gesture to its original weights to avoid rounding
                  // drift when the thumb goes to the end and back.
                  if (drag.current?.index !== index) drag.current = { index, initial: values };
                  change(
                    redistribute(drag.current.initial, index, event.currentTarget.valueAsNumber),
                  );
                }}
              />
            )}
          </div>
        );
      })}
    </fieldset>
  );
}

export function Offers({ spec, values, change }: Controls<"offers">) {
  const name = useId();
  return (
    <fieldset className="@container min-w-0">
      <legend className="mb-3 text-sm font-medium break-words">{spec.title}</legend>
      <div className="grid gap-2 @min-[26rem]:grid-cols-2 @min-[42rem]:grid-cols-3">
        {spec.options.map((offer, i) => (
          <label
            key={offer.label}
            className="hover:bg-foreground/4 has-checked:border-foreground/45 has-checked:bg-foreground/5 focus-within:ring-ring flex min-h-14 cursor-pointer items-start gap-2.5 rounded-xl border p-3 text-sm break-words focus-within:ring-2 motion-safe:transition-colors"
          >
            <input
              type="radio"
              className="accent-foreground mt-0.5 size-4 shrink-0"
              name={name}
              checked={values[0] === i}
              onChange={() => change([i])}
            />
            <span className="min-w-0">
              <span className="block font-medium">{offer.label}</span>
              {offer.price && <strong className="mt-1 block tabular-nums">{offer.price}</strong>}
              {offer.detail && (
                <span className="text-muted-foreground mt-1 block text-[13px] leading-5">
                  {offer.detail}
                </span>
              )}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
