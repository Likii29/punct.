"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { zodResolver } from "@hookform/resolvers/zod";
import { AuthHeading, callbackUrl, CheckEmail, GoogleButton } from "@/components/auth-parts";
import { Button } from "@/components/ui/button";
import { Field, FormError, Input } from "@/components/ui/field";
import { authMessage, supabase } from "@/lib/supabase";
import { hardNavigate, safePath } from "@/lib/utils";

const schema = z.object({
  full_name: z.string().trim().min(1, "Enter your name.").max(120),
  email: z.email("Enter your email address."),
  password: z.string().min(8, "Use at least 8 characters."),
});

export default function SignupPage() {
  const params = useSearchParams();
  const next = safePath(params.get("next"));
  const invited = next.startsWith("/invite/");
  const [sentTo, setSentTo] = useState("");
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(schema),
    defaultValues: { full_name: "", email: params.get("email") ?? "", password: "" },
  });

  const submit = handleSubmit(async ({ email, password, full_name }) => {
    const { data, error } = await supabase().auth.signUp({
      email, password, options: { data: { full_name }, emailRedirectTo: callbackUrl(next) },
    });
    if (error) return setError("root", { message: authMessage(error) });
    if (!data.session) return setSentTo(email);
    await hardNavigate(next);
  });

  if (sentTo) return <CheckEmail email={sentTo}>We sent a confirmation link to</CheckEmail>;

  return (
    <>
      <AuthHeading title="Create your account">
        {invited ? "Then you can accept your invitation." : "Next, you'll set up a workspace for your company."}
      </AuthHeading>
      <GoogleButton next={next} />
      <form onSubmit={submit} noValidate className="mt-6 space-y-5">
        <Field label="Full name" error={errors.full_name?.message}>
          {(p) => <Input {...p} autoComplete="name" {...register("full_name")} />}
        </Field>
        <Field label="Work email" error={errors.email?.message}>
          {(p) => <Input {...p} type="email" autoComplete="email" {...register("email")} />}
        </Field>
        <Field label="Password" hint="At least 8 characters." error={errors.password?.message}>
          {(p) => <Input {...p} type="password" autoComplete="new-password" {...register("password")} />}
        </Field>
        <FormError>{errors.root?.message}</FormError>
        <Button type="submit" size="lg" className="w-full" loading={isSubmitting}>Create account</Button>
      </form>
      <p className="mt-6 text-sm text-muted-foreground">
        Already have an account?{" "}
        <Link className="text-primary hover:underline" href={`/login?next=${encodeURIComponent(next)}`}>Sign in</Link>
      </p>
    </>
  );
}
