export interface SupabaseConfigStatus {
  configured: boolean;
  urlPresent: boolean;
  anonKeyPresent: boolean;
}

export function getSupabaseConfigStatus(): SupabaseConfigStatus {
  const urlPresent = Boolean(process.env.NEXT_PUBLIC_SUPABASE_URL?.trim());
  const anonKeyPresent = Boolean(process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY?.trim());

  return {
    configured: urlPresent && anonKeyPresent,
    urlPresent,
    anonKeyPresent,
  };
}
