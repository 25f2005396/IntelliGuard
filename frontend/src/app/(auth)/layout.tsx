import type { ReactNode } from "react";
import { Wordmark } from "@/components/wordmark";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-sm flex-col justify-center px-5 py-10">
      <Wordmark className="mb-8 text-lg" />
      {children}
      <p className="mt-8 border-t border-line pt-4 text-[13px] text-muted">
        For authorized personnel. Sign-ins and changes are recorded.
      </p>
    </main>
  );
}
