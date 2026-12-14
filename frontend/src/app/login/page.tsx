"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

// AuthProvider presents the same gate in place on deep links and /login.
export default function LoginPage() {
  const router = useRouter();
  useEffect(() => { router.replace("/"); }, [router]);
  return null;
}
