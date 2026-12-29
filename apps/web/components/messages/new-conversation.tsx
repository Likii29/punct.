"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { PeoplePicker } from "@/components/people-picker";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Field, FormError, Input, Select } from "@/components/ui/field";
import { api, message } from "@/lib/api";
import { useAction, useDepartments, useProjects } from "@/lib/queries";
import type { Conversation, Project } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";

type Kind = Conversation["kind"];

export function NewConversation({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  return <Dialog open={open} onOpenChange={onOpenChange}>{open && <Form done={() => onOpenChange(false)} />}</Dialog>;
}

function Form({ done }: { done: () => void }) {
  const { company, can } = useWorkspace();
  const router = useRouter();
  const departments = useDepartments();
  const projects = useProjects();
  const [kind, setKind] = useState<Kind>("direct");
  const [people, setPeople] = useState<string[]>([]);
  const [title, setTitle] = useState("");
  const [department, setDepartment] = useState("");
  const [project, setProject] = useState("");
  const [newProject, setNewProject] = useState("");
  const create = useAction(async (base) => {
    let project_id = project || null;
    if (kind === "project" && project === "new") project_id = (await api<Project>("POST", `${base}/projects`, { name: newProject })).id;
    return api<Conversation>("POST", `${base}/conversations`, {
      kind, member_ids: kind === "department" ? [] : people, title: title || null, department_id: kind === "department" ? department || null : null, project_id: kind === "project" ? project_id : null,
    });
  }, { quietError: true, onSuccess: (c) => { done(); router.push(`/w/${company.slug}/messages/${c.id}`); } });
  const ready = kind === "direct" ? people.length === 1 : kind === "department" ? !!department : title.trim().length > 1 && (kind === "group" || (project && (project !== "new" || newProject.trim().length > 1)));
  return (
    <DialogContent title="New conversation">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); create.mutate(undefined); }}>
        <Field label="Type">
          {(p) => (
            <Select {...p} value={kind} onChange={(e) => { setKind(e.target.value as Kind); setPeople([]); }}>
              <option value="direct">Message one person</option>
              <option value="group">Group</option>
              {can("conversations.create_channels") && <><option value="department">Department channel</option><option value="project">Project channel</option></>}
            </Select>
          )}
        </Field>
        {kind === "department" && (
          <Field label="Department" hint="Everyone in the department joins, and stays in step as people move.">
            {(p) => <Select {...p} value={department} onChange={(e) => setDepartment(e.target.value)}><option value="">Choose one</option>{departments.data?.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</Select>}
          </Field>
        )}
        {kind === "project" && (
          <Field label="Project">
            {(p) => <Select {...p} value={project} onChange={(e) => setProject(e.target.value)}><option value="">Choose one</option>{projects.data?.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}<option value="new">New project…</option></Select>}
          </Field>
        )}
        {kind === "project" && project === "new" && <Field label="Project name">{(p) => <Input {...p} maxLength={100} value={newProject} onChange={(e) => setNewProject(e.target.value)} />}</Field>}
        {(kind === "group" || kind === "project") && <Field label={kind === "group" ? "Group name" : "Channel name"}>{(p) => <Input {...p} maxLength={100} value={title} onChange={(e) => setTitle(e.target.value)} />}</Field>}
        {kind !== "department" && <PeoplePicker label={kind === "direct" ? "Who" : "People"} single={kind === "direct"} value={people} onChange={setPeople} />}
        <FormError>{create.error && message(create.error)}</FormError>
        <div className="flex justify-end gap-2">
          <DialogClose asChild><Button variant="ghost">Cancel</Button></DialogClose>
          <Button type="submit" disabled={!ready} loading={create.isPending}>{kind === "direct" ? "Open conversation" : "Create"}</Button>
        </div>
      </form>
    </DialogContent>
  );
}
