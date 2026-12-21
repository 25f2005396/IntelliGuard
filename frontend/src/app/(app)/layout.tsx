"use client";
import { useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { AppShell } from "@/components/app-shell";
import { Button } from "@/components/ui/button";
import { Empty } from "@/components/ui/display";
import { useMeQuery } from "@/hooks/use-me";
import { ApiError } from "@/lib/api";
import { useSession } from "@/store/session";

/** A convenience, not a security boundary: the API authorizes every request itself. */
export default function SignedInLayout({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { data, error, refetch, isFetching } = useMeQuery();
  const accessToken = useSession((s) => s.accessToken);
  const refused = error instanceof ApiError && error.status === 401;
  // The token is dropped when the session ends on the server, whichever request noticed.
  const ended = refused || (!!data && !accessToken);

  useEffect(() => {
    if (ended) router.replace("/login");
  }, [ended, router]);

  if (data && !ended) return <AppShell>{children}</AppShell>;
  if (error && !refused)
    return (
      <main className="grid min-h-dvh place-items-center">
        <div role="alert">
          <Empty
            title="IntelliGuard is not responding"
            action={
              <Button onClick={() => refetch()} disabled={isFetching}>
                Try again
              </Button>
            }
          >
            {error.message} Check that the backend is running.
          </Empty>
        </div>
      </main>
    );
  return (
    <main role="status" className="grid min-h-dvh place-items-center text-muted">
      Loading…
    </main>
  );
}
