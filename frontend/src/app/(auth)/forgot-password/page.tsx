"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Field, FormError, Input } from "@/components/ui/form";
import { publicApi } from "@/lib/api";

const schema = z.object({ identifier: z.string().trim().min(1, "Enter your username or email") });

export default function ForgotPasswordPage() {
  const [error, setError] = useState<string>();
  const [done, setDone] = useState(false);
  const { register, handleSubmit, formState } = useForm({ resolver: zodResolver(schema) });

  const submit = handleSubmit(async (body) => {
    setError(undefined);
    try {
      await publicApi("/auth/forgot-password", { method: "POST", body });
      setDone(true);
    } catch (cause) {
      setError((cause as Error).message);
    }
  });

  return (
    <>
      <title>Forgotten password · IntelliGuard X</title>
      {done ? (
        <div role="status">
          <h1 className="text-xl font-semibold tracking-tight">Check your email</h1>
          <p className="mb-5 mt-1 text-muted">If there is such an account, a link was sent to its email address. It works for one hour. Nothing arrived? Ask an administrator.</p>
        </div>
      ) : (
        <>
          <h1 className="mb-5 text-xl font-semibold tracking-tight">Forgotten password</h1>
          <form method="post" onSubmit={submit} noValidate className="mb-5 space-y-4">
            <FormError>{error}</FormError>
            <Field label="Username or email" error={formState.errors.identifier?.message}>
              {(p) => <Input {...p} {...register("identifier")} autoComplete="username" autoCapitalize="none" autoFocus />}
            </Field>
            <Button type="submit" variant="primary" className="h-9 w-full" disabled={formState.isSubmitting}>Send link</Button>
          </form>
        </>
      )}
      <Link href="/login" className="text-info hover:underline">Back to sign in</Link>
    </>
  );
}
