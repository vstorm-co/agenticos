"use client";

import { useEffect, useState, type ComponentProps } from "react";

import type { ChatModelPicker } from "./chat-model-picker";
import { ChatModelLibrarySkeleton } from "./chat-model-library-skeleton";

let loaded: typeof ChatModelPicker | undefined;

/** The picker's code, fetched apart from the chat and kept once it is here. */
export async function loadModelPicker() {
  loaded = (await import("./chat-model-picker")).ChatModelPicker;
  return loaded;
}

/**
 * The model picker, drawn at once when its code is already here.
 *
 * Not `next/dynamic`: that suspends even for code that has arrived, and React then
 * holds the loading picture for a third of a second over a panel that is ready.
 */
export function ModelPickerPanel(props: ComponentProps<typeof ChatModelPicker>) {
  const [Picker, setPicker] = useState(() => loaded);
  useEffect(() => {
    if (Picker) return;
    let shown = true;
    loadModelPicker().then(
      (picker) => shown && setPicker(() => picker),
      (error: unknown) =>
        shown &&
        setPicker(() => {
          throw error;
        }),
    );
    return () => {
      shown = false;
    };
  }, [Picker]);
  return Picker ? <Picker {...props} /> : <ChatModelLibrarySkeleton />;
}
