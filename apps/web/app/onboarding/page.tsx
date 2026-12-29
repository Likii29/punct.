"use client";

import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { zodResolver } from "@hookform/resolvers/zod";
import { SinglePage } from "@/components/single-page";
import { Button } from "@/components/ui/button";
import { Field, FormError, Input, Select } from "@/components/ui/field";
import { LoadError, LoadingRows } from "@/components/ui/misc";
import { api, message } from "@/lib/api";
import { INDUSTRIES, SIZE_BANDS } from "@/lib/options";
import { useMe } from "@/lib/queries";
import type { Company, Me } from "@/lib/types";
import { browserTimezone, timezones } from "@/lib/utils";

const schema = z.object({
  full_name: z.string().trim().min(1, "Enter your name.").max(120),
  job_title: z.string().trim().max(80),
  name: z.string().trim().min(2, "Enter your company's name.").max(80),
  industry: z.string(),
  size_band: z.string(),
  timezone: z.string(),
});

export default function OnboardingPage() {
  const me = useMe();
  return (
    <SinglePage email={me.data?.email}>
      {me.error ? <LoadError error={me.error} retry={() => me.refetch()} /> : me.data ? <Setup me={me.data} /> : <LoadingRows />}
    </SinglePage>
  );
}

function Setup({ me }: { me: Me }) {
  const router = useRouter();
  const queries = useQueryClient();
  const zone = browserTimezone();
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(schema),
    defaultValues: { full_name: me.full_name, job_title: "", name: "", industry: "", size_band: "", timezone: zone },
  });
  const submit = handleSubmit(async (v) => {
    try {
      const company = await api<Company>("POST", "/companies", {
        ...v, industry: v.industry || null, size_band: v.size_band || null, job_title: v.job_title || null,
      });
      if (me.timezone === "UTC") await api("PATCH", "/me", { timezone: v.timezone }).catch(() => {});
      await queries.invalidateQueries({ queryKey: ["me"] });
      router.push(`/w/${company.slug}`);
    } catch (e) {
      setError("root", { message: message(e) });
    }
  });
  return (
    <>
      <h1 className="text-4xl font-extrabold">Set up your workspace</h1>
      <p className="mt-2 text-muted-foreground">
        One private place for your company. You&apos;ll be its owner, and you can invite people next.
      </p>
      <form onSubmit={submit} noValidate className="mt-9 space-y-6">
        <Field label="Company name" error={errors.name?.message}>
          {(p) => <Input {...p} autoFocus autoComplete="organization" {...register("name")} />}
        </Field>
        <div className="grid gap-6 sm:grid-cols-2">
          <Field label="What you do" optional>
            {(p) => (
              <Select {...p} {...register("industry")}>
                <option value="">Choose one</option>
                {INDUSTRIES.map((i) => <option key={i}>{i}</option>)}
              </Select>
            )}
          </Field>
          <Field label="Team size" optional>
            {(p) => (
              <Select {...p} {...register("size_band")}>
                <option value="">Choose one</option>
                {SIZE_BANDS.map((s) => <option key={s} value={s}>{s} people</option>)}
              </Select>
            )}
          </Field>
          <Field label="Your name" error={errors.full_name?.message}>
            {(p) => <Input {...p} autoComplete="name" {...register("full_name")} />}
          </Field>
          <Field label="Your job title" optional error={errors.job_title?.message}>
            {(p) => <Input {...p} autoComplete="organization-title" {...register("job_title")} />}
          </Field>
        </div>
        <Field label="Company time zone" hint="Used for working hours and company deadlines.">
          {(p) => (
            <Select {...p} {...register("timezone")}>
              {timezones(zone).map((z) => <option key={z} value={z}>{z.replaceAll("_", " ")}</option>)}
            </Select>
          )}
        </Field>
        <FormError>{errors.root?.message}</FormError>
        <Button type="submit" size="lg" loading={isSubmitting}>Create workspace</Button>
      </form>
    </>
  );
}
