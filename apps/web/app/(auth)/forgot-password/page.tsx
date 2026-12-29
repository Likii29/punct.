"use client";

import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { zodResolver } from "@hookform/resolvers/zod";
import { AuthHeading, callbackUrl, CheckEmail } from "@/components/auth-parts";
import { Button } from "@/components/ui/button";
import { Field, FormError, Input } from "@/components/ui/field";
import { authMessage, supabase } from "@/lib/supabase";

const schema = z.object({ email: z.email("Enter your email address.") });

export default function ForgotPasswordPage() {
  const [sentTo, setSentTo] = useState("");
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(schema), defaultValues: { email: "" },
  });
  const submit = handleSubmit(async ({ email }) => {
    const { error } = await supabase().auth.resetPasswordForEmail(email, { redirectTo: callbackUrl("/reset-password") });
    if (error) return setError("root", { message: authMessage(error) });
    setSentTo(email);
  });
  if (sentTo) return <CheckEmail email={sentTo}>If there&apos;s an account, a reset link is on its way to</CheckEmail>;
  return (
    <>
      <AuthHeading title="Reset your password">We&apos;ll email you a link to choose a new one.</AuthHeading>
      <form onSubmit={submit} noValidate className="mt-6 space-y-5">
        <Field label="Email" error={errors.email?.message}>
          {(p) => <Input {...p} type="email" autoComplete="email" {...register("email")} />}
        </Field>
        <FormError>{errors.root?.message}</FormError>
        <Button type="submit" size="lg" className="w-full" loading={isSubmitting}>Send reset link</Button>
      </form>
      <Link className="mt-6 inline-block text-sm text-primary hover:underline" href="/login">Back to sign in</Link>
    </>
  );
}
