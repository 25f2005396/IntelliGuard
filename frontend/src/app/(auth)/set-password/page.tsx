"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Field, FormError, Input } from "@/components/ui/form";
import { publicApi } from "@/lib/api";
import { newPassword } from "@/lib/password";

const schema = z
  .object({ password: newPassword, repeat: z.string() })
  .refine((v) => v.password === v.repeat, { path: ["repeat"], message: "The passwords do not match" });

export default function SetPasswordPage() {
  const [error, setError] = useState<string>();
  const [done, setDone] = useState(false);
  const { register, handleSubmit, formState } = useForm({ resolver: zodResolver(schema) });

  const submit = handleSubmit(async ({ password }) => {
    setError(undefined);
    // The token sits after "#", which browsers never send to a server or write to its logs.
    const token = new URLSearchParams(window.location.hash.slice(1)).get("token");
    if (!token) return setError("This link is incomplete. Open the full link you were given.");
    try {
      await publicApi("/auth/set-password", { method: "POST", body: { token, new_password: password } });
      window.history.replaceState(null, "", window.location.pathname);
      setDone(true);
    } catch (cause) {
      setError((cause as Error).message);
    }
  });

  if (done)
    return (
      <div role="status">
        <h1 className="text-xl font-semibold tracking-tight">Password set</h1>
        <p className="mb-5 mt-1 text-muted">You can now sign in with your new password.</p>
        <Link href="/login" className="inline-flex h-9 items-center rounded-md bg-ink px-4 font-medium text-ground hover:bg-white">
          Go to sign in
        </Link>
      </div>
    );

  return (
    <>
      <title>Set password · IntelliGuard X</title>
      <h1 className="mb-5 text-xl font-semibold tracking-tight">Set your password</h1>
      <form method="post" onSubmit={submit} noValidate className="space-y-4">
        <FormError>{error}</FormError>
        <Field label="New password" hint="At least 12 characters. A few unrelated words work well." error={formState.errors.password?.message}>
          {(p) => <Input {...p} {...register("password")} type="password" autoComplete="new-password" autoFocus />}
        </Field>
        <Field label="Repeat new password" error={formState.errors.repeat?.message}>
          {(p) => <Input {...p} {...register("repeat")} type="password" autoComplete="new-password" />}
        </Field>
        <Button type="submit" variant="primary" className="h-9 w-full" disabled={formState.isSubmitting}>
          Set password
        </Button>
      </form>
    </>
  );
}
