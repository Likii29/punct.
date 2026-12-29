"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { zodResolver } from "@hookform/resolvers/zod";
import { AuthHeading, GoogleButton } from "@/components/auth-parts";
import { Button } from "@/components/ui/button";
import { Field, FormError, Input } from "@/components/ui/field";
import { authMessage, supabase } from "@/lib/supabase";
import { hardNavigate, safePath } from "@/lib/utils";

const schema = z.object({
  email: z.email("Enter your email address."),
  password: z.string().min(1, "Enter your password."),
});

export default function LoginPage() {
  const params = useSearchParams();
  const next = safePath(params.get("next"));
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(schema),
    defaultValues: { email: params.get("email") ?? "", password: "" },
  });

  const submit = handleSubmit(async (values) => {
    const { error } = await supabase().auth.signInWithPassword(values);
    if (error) return setError("root", { message: authMessage(error) });
    await hardNavigate(next);
  });

  return (
    <>
      <AuthHeading title="Sign in" />
      <GoogleButton next={next} />
      <form onSubmit={submit} noValidate className="mt-6 space-y-5">
        {params.get("error") === "link" && !errors.root && (
          <FormError>That link has expired or was opened in a different browser. Request a new one.</FormError>
        )}
        <Field label="Email" error={errors.email?.message}>
          {(p) => <Input {...p} type="email" autoComplete="email" {...register("email")} />}
        </Field>
        <Field label="Password" error={errors.password?.message}>
          {(p) => <Input {...p} type="password" autoComplete="current-password" {...register("password")} />}
        </Field>
        <FormError>{errors.root?.message}</FormError>
        <Button type="submit" size="lg" className="w-full" loading={isSubmitting}>Sign in</Button>
      </form>
      <div className="mt-6 flex justify-between text-sm">
        <Link className="text-primary hover:underline" href={`/signup?next=${encodeURIComponent(next)}`}>Create an account</Link>
        <Link className="text-primary hover:underline" href="/forgot-password">Forgot password?</Link>
      </div>
    </>
  );
}
