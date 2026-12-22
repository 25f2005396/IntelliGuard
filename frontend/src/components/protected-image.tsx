"use client";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { fetchFile } from "@/lib/api";
import { cn } from "@/lib/cn";

/** A picture that only people with permission receive. A plain address would not carry the access token. */
export function ProtectedImage({ path, alt, className }: { path: string; alt: string; className?: string }) {
  const image = useRef<HTMLImageElement>(null);
  const file = useQuery({ queryKey: ["file", path], queryFn: () => fetchFile(path), staleTime: Infinity, retry: false });
  const blob = file.data?.blob;
  useEffect(() => {
    if (!blob || !image.current) return;
    const url = URL.createObjectURL(blob);
    image.current.src = url;
    return () => URL.revokeObjectURL(url);
  }, [blob]);
  if (file.error) return <div role="alert" className={cn("grid place-items-center bg-raised p-2 text-center text-[13px] text-muted", className)}>No picture</div>;
  if (!blob) return <div role="status" aria-label="Loading" className={cn("animate-pulse bg-raised", className)} />;
  // A blob URL, which next/image cannot improve.
  // eslint-disable-next-line @next/next/no-img-element
  return <img ref={image} alt={alt} className={cn("object-contain", className)} />;
}
