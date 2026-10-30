import { createContext, useCallback, useContext, useEffect, useMemo, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, setCsrfToken, setUnauthenticatedHandler } from "../api/client";
import type { Me, User } from "../api/types";

interface AuthValue {
  status: "loading" | "signed_out" | "signed_in" | "error";
  user: User | null;
  isAdmin: boolean;
  error: unknown;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  setMe: (me: Me) => void;
}

const AuthContext = createContext<AuthValue | null>(null);
const ME_KEY = ["auth", "me"];

/** Holds the signed-in user. The session itself lives in an HttpOnly cookie the browser sends for us. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const me = useQuery({
    queryKey: ME_KEY,
    queryFn: async () => {
      try {
        return await api.me();
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;  // not signed in: a normal state
        throw e;
      }
    },
    retry: false,
    staleTime: Infinity,
  });

  useEffect(() => {
    setCsrfToken(me.data?.csrf_token ?? null);
  }, [me.data]);

  // Any request that finds the session gone (expired, revoked) drops back to the sign-in page,
  // and cached data from the previous session is discarded.
  useEffect(() => {
    setUnauthenticatedHandler(() => {
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
      queryClient.setQueryData(ME_KEY, null);
    });
    return () => setUnauthenticatedHandler(null);
  }, [queryClient]);

  const setMe = useCallback((value: Me) => {
    setCsrfToken(value.csrf_token);
    queryClient.setQueryData(ME_KEY, value);
  }, [queryClient]);

  const signIn = useCallback(async (email: string, password: string) => {
    queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
    setMe(await api.login(email, password));
  }, [queryClient, setMe]);

  const signOut = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      // Signed out locally either way; a session the server could not revoke still expires.
    } finally {
      setCsrfToken(null);
      // Update the "me" query in place, so the mounted observer re-renders to the sign-in page.
      // (queryClient.clear() would remove that query from under its observer, leaving the UI
      // showing the signed-in layout until something else re-rendered it.)
      queryClient.setQueryData(ME_KEY, null);
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
    }
  }, [queryClient]);

  const value = useMemo<AuthValue>(() => {
    const user = me.data?.user ?? null;
    const status = me.isPending ? "loading" : me.isError ? "error" : user ? "signed_in" : "signed_out";
    return { status, user, isAdmin: user?.role === "admin", error: me.error, signIn, signOut, setMe };
  }, [me.data, me.isPending, me.isError, me.error, signIn, signOut, setMe]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside <AuthProvider>");
  return value;
}

/** A readable random temporary password, e.g. "k7qp-x3ma-9tzv-hr2w" (no look-alike characters). */
export function generatePassword(): string {
  const alphabet = "abcdefghjkmnpqrstuvwxyz23456789";
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  const chars = Array.from(bytes, (b) => alphabet[b % alphabet.length]);
  return [0, 4, 8, 12].map((i) => chars.slice(i, i + 4).join("")).join("-");
}
