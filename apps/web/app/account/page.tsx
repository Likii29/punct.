"use client";

import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { SinglePage } from "@/components/single-page";
import { Button } from "@/components/ui/button";
import { Field, FormError, Input, Select } from "@/components/ui/field";
import { LoadError, LoadingRows } from "@/components/ui/misc";
import { api, message } from "@/lib/api";
import { useMe } from "@/lib/queries";
import type { Me } from "@/lib/types";
import { timezones } from "@/lib/utils";

export default function AccountPage() {
  const me = useMe();
  return (
    <SinglePage email={me.data?.email}>
      <h1 className="text-4xl font-extrabold">Your account</h1>
      <div className="mt-8">
        {me.error ? <LoadError error={me.error} retry={() => me.refetch()} /> : me.data ? <Profile me={me.data} /> : <LoadingRows />}
      </div>
    </SinglePage>
  );
}

function Profile({ me }: { me: Me }) {
  const queries = useQueryClient();
  const { register, handleSubmit, reset, formState: { errors, isDirty } } = useForm({
    defaultValues: { full_name: me.full_name, timezone: me.timezone },
  });
  const save = useMutation({
    mutationFn: (v: { full_name: string; timezone: string }) => api<Me>("PATCH", "/me", v),
    onSuccess: (data) => {
      reset({ full_name: data.full_name, timezone: data.timezone });
      queries.setQueryData(["me"], data);
      void queries.invalidateQueries({ queryKey: ["w"] });
      toast.success("Changes saved");
    },
  });
  return (
    <form onSubmit={handleSubmit((v) => save.mutate(v))} noValidate className="space-y-6">
      <Field label="Full name" error={errors.full_name?.message}>
        {(p) => <Input {...p} autoComplete="name" maxLength={120}
          {...register("full_name", { validate: (v) => !!v.trim() || "Enter your name." })} />}
      </Field>
      <Field label="Your time zone" hint="Times and “today” follow this setting.">
        {(p) => (
          <Select {...p} {...register("timezone")}>
            {timezones(me.timezone).map((z) => <option key={z} value={z}>{z.replaceAll("_", " ")}</option>)}
          </Select>
        )}
      </Field>
      <Field label="Email" hint="Invitations and sign-in use this address.">
        {(p) => <Input {...p} value={me.email} disabled readOnly />}
      </Field>
      <FormError>{save.error && message(save.error)}</FormError>
      <div className="flex gap-3">
        <Button type="submit" disabled={!isDirty} loading={save.isPending}>Save changes</Button>
        <Button asChild variant="ghost"><Link href="/">Back to workspace</Link></Button>
      </div>
    </form>
  );
}
