"use client";

import { create } from "zustand";
import { createJSONStorage, persist, type StateStorage } from "zustand/middleware";
import { withAuthLock } from "@/lib/auth-lock";
import { accessTokenIdentity } from "@/lib/access-token-identity";
import type { User } from "@/types";
import { clearDropboxDraft } from "@/lib/dropbox-draft";
import { clearNativeAccount } from "@/lib/desktop/account-cleanup";
import { reportShellFailure } from "@/lib/desktop/shell";
import { useStepUpStore } from "./step-up-store";

function clearNativeIdentity(): void {
  void clearNativeAccount().catch((error: unknown) => reportShellFailure("session loss", error));
}

/**
 * `localStorage`, written only when what this tab keeps has changed.
 *
 * The store saves after every change, also one of a field it does not keep, such as
 * `isLoading`. Another tab may have signed in or out in the meantime. Saving this tab's
 * unchanged view over that is a change of session to every other tab, which then checks
 * its session and saves in turn.
 */
function savedOnChange(): StateStorage {
  const storage = window.localStorage;
  let kept: string | null = null;
  return {
    getItem: (name) => (kept = storage.getItem(name)),
    setItem: (name, value) => {
      if (value === kept) return;
      storage.setItem(name, value);
      kept = value;
    },
    removeItem: (name) => {
      storage.removeItem(name);
      kept = null;
    },
  };
}

interface AuthState {
  user: User | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  accessToken: string | null;
  avatarVersion: number;
  /**
   * The account the browser's cached and stored state belongs to.
   *
   * Separate from `user` because `user` goes null for reasons that are not a
   * change of account - a transient `/auth/me` failure nulls it, and treating
   * that as somebody new arriving would throw away the selections of the person
   * who is still signed in. Written only when an account is successfully
   * adopted, and cleared only by a deliberate sign-out.
   */
  sessionOwnerId: string | null;
  /** Invalidates work admitted before a sign-out, including same-account re-entry. Never persisted. */
  sessionGeneration: number;
  /**
   * A refresh was refused because the browser's cookie was an impersonation
   * that has ended. Set by the API client, which cannot end it itself; read by
   * `useImpersonation`, which takes the exit and clears it. Never persisted -
   * it is about this tab's cookies, right now.
   */
  impersonationRevoked: boolean;

  /** Hide an untrusted local view without revoking cookies or native credentials. */
  dropLocalSessionView: () => void;
  invalidateSessionWork: () => number;
  setUser: (user: User | null) => void;
  setSessionOwnerId: (id: string | null) => void;
  setImpersonationRevoked: (revoked: boolean) => void;
  setLoading: (loading: boolean) => void;
  setAccessToken: (token: string | null) => void;
  checkAuth: () => Promise<void>;
  logout: () => void;
  bumpAvatarVersion: () => void;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      user: null,
      isAuthenticated: false,
      isLoading: true,
      accessToken: null,
      avatarVersion: 0,
      sessionOwnerId: null,
      sessionGeneration: 0,
      impersonationRevoked: false,

      dropLocalSessionView: () => {
        useStepUpStore.getState().settle(false);
        set((state) => ({
          user: null,
          isAuthenticated: false,
          isLoading: false,
          accessToken: null,
          sessionOwnerId: null,
          impersonationRevoked: false,
          sessionGeneration: state.sessionGeneration + 1,
        }));
      },

      invalidateSessionWork: () => {
        useStepUpStore.getState().settle(false);
        const generation = get().sessionGeneration + 1;
        set({ sessionGeneration: generation });
        return generation;
      },

      setUser: (user) => {
        const previous = get().user;
        const hadView =
          previous !== null ||
          get().sessionOwnerId !== null ||
          get().accessToken !== null ||
          get().isAuthenticated;
        const identityChanged = user === null ? hadView : previous?.id !== user.id;
        if (identityChanged) useStepUpStore.getState().settle(false);
        // Profile writes return account fields, not session proof. Keep proof
        // only for the same identity and address; /auth/me supplies it explicitly.
        const next =
          user && previous?.id === user.id
            ? {
                ...user,
                email_verified:
                  user.email_verified ??
                  (previous.email === user.email && previous.email_verified === true),
                mfa_verified: user.mfa_verified ?? previous.mfa_verified,
                mfa_required: user.mfa_required ?? previous.mfa_required,
              }
            : user;
        set({
          sessionGeneration: identityChanged
            ? get().sessionGeneration + 1
            : get().sessionGeneration,
          user: next,
          isAuthenticated: user !== null,
          isLoading: false,
        });
        if (user === null && hadView) clearNativeIdentity();
      },

      setSessionOwnerId: (id) => {
        if (get().sessionOwnerId !== id) useStepUpStore.getState().settle(false);
        set((state) => ({
          sessionOwnerId: id,
          sessionGeneration: state.sessionGeneration + (state.sessionOwnerId === id ? 0 : 1),
        }));
      },

      setImpersonationRevoked: (revoked) => {
        if (revoked && !get().impersonationRevoked) useStepUpStore.getState().settle(false);
        set((state) => ({
          impersonationRevoked: revoked,
          sessionGeneration:
            state.sessionGeneration + (revoked && !state.impersonationRevoked ? 1 : 0),
        }));
      },

      setLoading: (loading) => set({ isLoading: loading }),

      setAccessToken: (token) =>
        set((state) => {
          const previous = accessTokenIdentity(state.accessToken);
          const next = accessTokenIdentity(token);
          const changed =
            (previous.sid !== null && previous.sid !== next.sid) ||
            (previous.sub !== null && previous.sub !== next.sub);
          if (changed) useStepUpStore.getState().settle(false);
          return {
            accessToken: token,
            sessionGeneration: state.sessionGeneration + (changed ? 1 : 0),
          };
        }),

      bumpAvatarVersion: () => set((s) => ({ avatarVersion: s.avatarVersion + 1 })),

      checkAuth: async () => {
        const generation = get().sessionGeneration;
        try {
          set({ isLoading: true });
          await withAuthLock(
            async (signal) => {
              if (generation !== get().sessionGeneration) return;
              const response = await fetch("/api/auth/me", { signal });
              if (generation !== get().sessionGeneration) return;
              if (response.ok) {
                const user = await response.json();
                if (generation === get().sessionGeneration) get().setUser(user);
              } else {
                get().setUser(null);
              }
            },
            undefined,
            { cancelOnTimeout: true },
          );
        } catch {
          if (generation === get().sessionGeneration) get().setUser(null);
        }
      },

      logout: () => {
        useStepUpStore.getState().settle(false);
        set({
          user: null,
          isAuthenticated: false,
          isLoading: false,
          accessToken: null,
          sessionOwnerId: null,
          sessionGeneration: get().sessionGeneration + 1,
          impersonationRevoked: false,
        });
        clearNativeIdentity();
        // What was typed before leaving for Dropbox belongs to this session too.
        void clearDropboxDraft();
      },
    }),
    {
      name: "auth-storage",
      storage: createJSONStorage(savedOnChange),
      partialize: (state) => ({
        user: state.user,
        isAuthenticated: state.isAuthenticated,
        sessionOwnerId: state.sessionOwnerId,
        // Note: accessToken is intentionally NOT persisted - kept in-memory only
      }),
    },
  ),
);
