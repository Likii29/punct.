"use client";

import { useForm } from "react-hook-form";
import { z } from "zod";
import { zodResolver } from "@hookform/resolvers/zod";
import { AuthHeading } from "@/components/auth-parts";
import { Button } from "@/components/ui/button";
import { Field, FormError, Input } from "@/components/ui/field";
import { authMessage, supabase } from "@/lib/supabase";
import { hardNavigate } from "@/lib/utils";

const schema = z
  .object({ password: z.string().min(8, "Use at least 8 characters."), confirm: z.string() })
  .refine((v) => v.password === v.confirm, { path: ["confirm"], message: "The passwords don't match." });

export default function ResetPasswordPage() {
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(schema), defaultValues: { password: "", confirm: "" },
  });
  const submit = handleSubmit(async ({ password }) => {
    const { error } = await supabase().auth.updateUser({ password });
    if (error) {
      const expired = error.name === "AuthSessionMissingError";
      return setError("root", { message: expired ? "This reset link has expired. Request a new one." : authMessage(error) });
    }
    await hardNavigate("/");
  });
  return (
    <>
      <AuthHeading title="Choose a new password" />
      <form onSubmit={submit} noValidate className="mt-6 space-y-5">
        <Field label="New password" hint="At least 8 characters." error={errors.password?.message}>
          {(p) => <Input {...p} type="password" autoComplete="new-password" {...register("password")} />}
        </Field>
        <Field label="Repeat new password" error={errors.confirm?.message}>
          {(p) => <Input {...p} type="password" autoComplete="new-password" {...register("confirm")} />}
        </Field>
        <FormError>{errors.root?.message}</FormError>
        <Button type="submit" size="lg" className="w-full" loading={isSubmitting}>Save new password</Button>
      </form>
    </>
  );
}
