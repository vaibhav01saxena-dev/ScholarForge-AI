import { createClient, type SupabaseClient } from "@supabase/supabase-js";

let browserClient: SupabaseClient | null = null;
let cachedAccessToken: string | null = null;

export function getSupabaseClient(): SupabaseClient | null {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL?.trim();
  const anonKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY?.trim();
  if (!url || !anonKey) {
    return null;
  }
  if (!browserClient) {
    browserClient = createClient(url, anonKey);
  }
  return browserClient;
}

export function setCachedAccessToken(token: string | null): void {
  cachedAccessToken = token;
}

export function setDemoAccessToken(token: string | null): void {
  cachedAccessToken = token;
  if (typeof window !== "undefined") {
    try {
      if (token) {
        window.sessionStorage.setItem("sf-demo-token", token);
      } else {
        window.sessionStorage.removeItem("sf-demo-token");
      }
    } catch {
      // ignore
    }
  }
}

export function getCachedAccessToken(): string | null {
  if (cachedAccessToken) return cachedAccessToken;
  if (typeof window !== "undefined") {
    try {
      return window.sessionStorage.getItem("sf-demo-token");
    } catch {
      return null;
    }
  }
  return null;
}
