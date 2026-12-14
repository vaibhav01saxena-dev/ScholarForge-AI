"use client";

import * as React from "react";
import { fetchAuthenticatedBlobUrl } from "@/lib/api";

export function useAuthenticatedBlobUrl(path: string | null) {
  const [attempt, setAttempt] = React.useState(0);
  const [state, setState] = React.useState<{
    path: string;
    attempt: number;
    url: string | null;
    error: boolean;
  } | null>(null);

  React.useEffect(() => {
    if (!path) return;
    let active = true;
    let createdUrl: string | null = null;

    fetchAuthenticatedBlobUrl(path)
      .then((url) => {
        if (!active) {
          URL.revokeObjectURL(url);
          return;
        }
        createdUrl = url;
        setState({ path, attempt, url, error: false });
      })
      .catch(() => {
        if (active) setState({ path, attempt, url: null, error: true });
      });

    return () => {
      active = false;
      if (createdUrl) {
        URL.revokeObjectURL(createdUrl);
      }
    };
  }, [path, attempt]);

  const settled = Boolean(path && state?.path === path && state?.attempt === attempt);
  const blobUrl = settled ? state?.url ?? null : null;
  const error = settled ? Boolean(state?.error) : false;
  const loading = Boolean(path && !settled);
  const retry = React.useCallback(() => setAttempt((n) => n + 1), []);
  return { blobUrl, loading, error, retry };
}

export function AuthenticatedImage({
  path,
  alt,
  className,
}: {
  path: string;
  alt: string;
  className?: string;
}) {
  const { blobUrl, error, retry } = useAuthenticatedBlobUrl(path);
  if (error) {
    return (
      <div
        role="alert"
        aria-label={alt}
        className={`flex flex-col items-center justify-center gap-2 bg-muted/40 p-3 text-center text-[11px] text-muted-foreground ${className ?? ""}`}
      >
        <span>Preview unavailable.</span>
        <button type="button" className="btn btn-sm btn-outline" onClick={retry}>
          Retry
        </button>
      </div>
    );
  }
  if (!blobUrl) {
    return (
      <div
        aria-label={alt}
        className={`flex items-center justify-center bg-muted/40 text-[11px] text-muted-foreground ${className ?? ""}`}
      >
        Loading preview…
      </div>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={blobUrl} alt={alt} className={className} />
  );
}
