"use client";

import * as React from "react";
import { fetchAuthenticatedBlobUrl } from "@/lib/api";

export function useAuthenticatedBlobUrl(path: string | null) {
  const [state, setState] = React.useState<{
    path: string;
    url: string | null;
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
        setState({ path, url });
      })
      .catch(() => {
        if (active) setState({ path, url: null });
      });

    return () => {
      active = false;
      if (createdUrl) {
        URL.revokeObjectURL(createdUrl);
      }
    };
  }, [path]);

  const blobUrl = path && state?.path === path ? state.url : null;
  const loading = Boolean(path && state?.path !== path);
  return { blobUrl, loading };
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
  const { blobUrl } = useAuthenticatedBlobUrl(path);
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
