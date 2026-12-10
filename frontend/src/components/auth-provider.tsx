"use client";

import * as React from "react";
import type { Session, User } from "@supabase/supabase-js";
import {
  getSupabaseClient,
  setCachedAccessToken,
} from "@/lib/supabase/client";
import { validateInviteCode } from "@/lib/api";

interface AuthContextValue {
  user: User | null;
  session: Session | null;
  isSupabaseConfigured: boolean;
  loading: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (email: string, password: string, inviteCode: string) => Promise<void>;
  signOut: () => Promise<void>;
}

const AuthContext = React.createContext<AuthContextValue>({
  user: null,
  session: null,
  isSupabaseConfigured: false,
  loading: false,
  signIn: async () => {},
  signUp: async () => {},
  signOut: async () => {},
});

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const supabase = React.useMemo(() => getSupabaseClient(), []);
  const [session, setSession] = React.useState<Session | null>(null);
  const [loading, setLoading] = React.useState(Boolean(supabase));

  React.useEffect(() => {
    if (!supabase) {
      setCachedAccessToken(null);
      return;
    }

    let active = true;
    supabase.auth.getSession().then(({ data }) => {
      if (!active) return;
      setSession(data.session ?? null);
      setCachedAccessToken(data.session?.access_token ?? null);
      setLoading(false);
    });

    const { data: listener } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      setSession(nextSession ?? null);
      setCachedAccessToken(nextSession?.access_token ?? null);
    });

    return () => {
      active = false;
      listener.subscription.unsubscribe();
    };
  }, [supabase]);

  const signIn = React.useCallback(
    async (email: string, password: string) => {
      if (!supabase) throw new Error("Supabase is not configured.");
      const { error } = await supabase.auth.signInWithPassword({ email, password });
      if (error) throw new Error(error.message);
    },
    [supabase]
  );

  const signUp = React.useCallback(
    async (email: string, password: string, inviteCode: string) => {
      if (!supabase) throw new Error("Supabase is not configured.");
      await validateInviteCode(inviteCode, true);
      const { error } = await supabase.auth.signUp({ email, password });
      if (error) throw new Error(error.message);
    },
    [supabase]
  );

  const signOut = React.useCallback(async () => {
    if (!supabase) return;
    await supabase.auth.signOut();
    setCachedAccessToken(null);
  }, [supabase]);

  return (
    <AuthContext.Provider
      value={{
        user: session?.user ?? null,
        session,
        isSupabaseConfigured: Boolean(supabase),
        loading,
        signIn,
        signUp,
        signOut,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return React.useContext(AuthContext);
}
