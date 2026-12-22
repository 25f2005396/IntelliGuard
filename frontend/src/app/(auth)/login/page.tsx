"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Field, FormError, Input } from "@/components/ui/form";
import { publicApi, signIn } from "@/lib/api";

const schema = z.object({
  identifier: z.string().trim().min(1, "Enter your username or email"),
  password: z.string().min(1, "Enter your password"),
});

export default function LoginPage() {
  const router = useRouter();
  const client = useQueryClient();
  const [error, setError] = useState<string>();
  const options = useQuery({ queryKey: ["sign-in-options"], queryFn: () => publicApi<{ password_reset: boolean }>("/auth/options") });
  const { register, handleSubmit, formState } = useForm({ resolver: zodResolver(schema) });

  const submit = handleSubmit(async ({ identifier, password }) => {
    setError(undefined);
    try {
      await signIn(identifier, password);
      client.clear(); // Nothing from an earlier user may remain.
      router.replace("/");
    } catch (cause) {
      setError((cause as Error).message);
    }
  });

  return (
    <>
      <title>Sign in · IntelliGuard X</title>
      <h1 className="mb-5 text-xl font-semibold tracking-tight">Sign in</h1>
      {/* POST keeps credentials out of the URL if this is submitted before scripts load. */}
      <form method="post" onSubmit={submit} noValidate className="space-y-4">
        <FormError>{error}</FormError>
        <Field label="Username or email" error={formState.errors.identifier?.message}>
          {(p) => <Input {...p} {...register("identifier")} autoComplete="username" autoCapitalize="none" autoFocus />}
        </Field>
        <Field label="Password" error={formState.errors.password?.message}>
          {(p) => <Input {...p} {...register("password")} type="password" autoComplete="current-password" />}
        </Field>
        <Button type="submit" variant="primary" className="h-9 w-full" disabled={formState.isSubmitting}>
          {formState.isSubmitting ? "Signing in…" : "Sign in"}
        </Button>
      </form>
      <p className="mt-4 text-muted">
        Forgotten your password? {options.data?.password_reset ? <Link href="/forgot-password" className="text-info hover:underline">Get a link by email</Link> : "Ask an administrator for a reset link."}
      </p>
    </>
  );
}
