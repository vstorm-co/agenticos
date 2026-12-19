"use client";

import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from "react";

import { SettingsSaveBar } from "./settings-save-bar";

interface DraftActions {
  /** Saves the draft; true when it was saved. */
  save: () => Promise<boolean>;
  discard: () => void;
}

interface Draft {
  dirty: boolean;
  saving: boolean;
  problem: string | null;
  actions: RefObject<DraftActions>;
}

interface Registry {
  set: (id: string, draft: Draft | null) => void;
}

const DraftsContext = createContext<Registry | null>(null);

/**
 * One save bar for a settings view whose parts keep separate drafts - the
 * organization's AI services, each saved through its own request. The bar saves
 * whichever are changed, in turn; the first that is refused stops the rest and
 * keeps the person where they are, as leaving the page does.
 */
export function SettingsDrafts({ children }: { children: ReactNode }) {
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [running, setRunning] = useState(false);
  const [failed, setFailed] = useState(false);
  const registry = useMemo<Registry>(
    () => ({
      set: (id, draft) =>
        setDrafts((current) => {
          if (draft !== null) return { ...current, [id]: draft };
          const { [id]: _gone, ...rest } = current;
          return rest;
        }),
    }),
    [],
  );
  const changed = Object.values(drafts).filter((draft) => draft.dirty);
  const save = async () => {
    setRunning(true);
    setFailed(false);
    try {
      for (const draft of changed) {
        if (!(await draft.actions.current.save())) {
          setFailed(true);
          return;
        }
      }
    } finally {
      setRunning(false);
    }
  };
  return (
    <DraftsContext value={registry}>
      {children}
      <SettingsSaveBar
        dirty={changed.length > 0}
        saving={running || changed.some((draft) => draft.saving)}
        problem={changed.find((draft) => draft.problem !== null)?.problem ?? null}
        failed={failed}
        onSave={() => void save()}
        onDiscard={() => {
          setFailed(false);
          for (const draft of changed) draft.actions.current.discard();
        }}
      />
    </DraftsContext>
  );
}

/**
 * Hands a draft to the save bar of the settings view it is rendered in. Answers
 * false where there is no bar - the same form inside an onboarding step - so the
 * form keeps its own Save there.
 */
export function useSettingsDraft(
  id: string,
  {
    dirty,
    saving,
    problem = null,
    save,
    discard,
  }: {
    dirty: boolean;
    saving: boolean;
    problem?: string | null;
    save: () => Promise<boolean>;
    discard: () => void;
  },
): boolean {
  const registry = useContext(DraftsContext);
  const actions = useRef<DraftActions>({ save, discard });
  useEffect(() => {
    actions.current = { save, discard };
  });
  useEffect(() => {
    registry?.set(id, { dirty, saving, problem, actions });
  }, [registry, id, dirty, saving, problem]);
  useEffect(() => () => registry?.set(id, null), [registry, id]);
  return registry !== null;
}
