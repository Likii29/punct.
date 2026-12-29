"use client";

import { useForm } from "react-hook-form";
import { Button } from "@/components/ui/button";
import { Field, FormError, Input, Select, Textarea } from "@/components/ui/field";
import { api, ApiError, message } from "@/lib/api";
import { INDUSTRIES, SIZE_BANDS } from "@/lib/options";
import { useAction } from "@/lib/queries";
import type { Company } from "@/lib/types";
import { timezones } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

const values = (c: Company) => ({
  name: c.name, industry: c.industry ?? "", size_band: c.size_band ?? "", website: c.website ?? "", about: c.about ?? "", timezone: c.timezone,
});

export function CompanyProfile() {
  const { company, can } = useWorkspace();
  const manage = can("workspace.manage");
  const { register, handleSubmit, reset, formState: { errors, isDirty } } = useForm({ defaultValues: values(company) });
  const save = useAction(
    (base, v: ReturnType<typeof values>) =>
      api<Company>("PATCH", base, {
        ...v, industry: v.industry || null, size_band: v.size_band || null, website: v.website || null, about: v.about || null,
      }),
    { success: "Changes saved", quietError: true, onSuccess: (c) => reset(values(c)) },
  );
  const fields = save.error instanceof ApiError ? save.error.fields : {};
  return (
    <form onSubmit={handleSubmit((v) => save.mutate(v))} noValidate className="max-w-xl">
      {!manage && <p className="mb-6 text-sm text-muted-foreground">Only people who manage the workspace can change this.</p>}
      <fieldset disabled={!manage} className="space-y-6">
        <Field label="Company name" error={errors.name?.message}>
          {(p) => <Input {...p} maxLength={80} {...register("name", { validate: (v) => v.trim().length > 1 || "Use at least 2 characters." })} />}
        </Field>
        <div className="grid gap-6 sm:grid-cols-2">
          <Field label="What you do">
            {(p) => (
              <Select {...p} {...register("industry")}>
                <option value="">Not set</option>
                {[...new Set([...INDUSTRIES, ...(company.industry ? [company.industry] : [])])].map((i) => <option key={i}>{i}</option>)}
              </Select>
            )}
          </Field>
          <Field label="Team size">
            {(p) => (
              <Select {...p} {...register("size_band")}>
                <option value="">Not set</option>
                {SIZE_BANDS.map((s) => <option key={s} value={s}>{s} people</option>)}
              </Select>
            )}
          </Field>
        </div>
        <Field label="Website" error={fields.website}>
          {(p) => <Input {...p} type="url" inputMode="url" placeholder="example.com" {...register("website")} />}
        </Field>
        <Field label="About" hint="A line or two for new people.">
          {(p) => <Textarea {...p} maxLength={500} {...register("about")} />}
        </Field>
        <Field label="Company time zone">
          {(p) => (
            <Select {...p} {...register("timezone")}>
              {timezones(company.timezone).map((z) => <option key={z} value={z}>{z.replaceAll("_", " ")}</option>)}
            </Select>
          )}
        </Field>
        <FormError>{save.error && message(save.error)}</FormError>
        {manage && <Button type="submit" disabled={!isDirty} loading={save.isPending}>Save changes</Button>}
      </fieldset>
    </form>
  );
}
