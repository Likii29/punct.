"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, message } from "./api";
import { useWorkspace } from "./workspace";
import type {
  AuditPage, Commitment, Conversation, Dashboard, Department, Invitation, Me, Meeting, MeetingDetail, Member, NotificationList, Policies, Project,
  Proposal, RoleMatrix, ServerStatus,
} from "./types";

export const useMe = () => useQuery({ queryKey: ["me"], queryFn: () => api<Me>("GET", "/me") });

/** GET something inside the current workspace. */
export function useScoped<T>(name: string | (string | null)[], path: string, enabled = true, refetchInterval?: number) {
  const { company } = useWorkspace();
  return useQuery({
    queryKey: ["w", company.id, ...[name].flat()],
    queryFn: () => api<T>("GET", `/companies/${company.id}${path}`),
    enabled,
    refetchInterval,
  });
}
export const useDashboard = () => useScoped<Dashboard>("dashboard", "/dashboard");
export const useMembers = () => useScoped<Member[]>("members", "/members");
export const useDepartments = () => useScoped<Department[]>("departments", "/departments");
export const usePolicies = () => useScoped<Policies>("policies", "/policies");
export const useRoles = () => useScoped<RoleMatrix>("roles", "/roles");
export const useInvitations = (enabled: boolean) => useScoped<Invitation[]>("invitations", "/invitations", enabled);

export const useConversations = () => useScoped<Conversation[]>("conversations", "/conversations");
export const useNotifications = () => useScoped<NotificationList>("notifications", "/notifications", true, 60_000);
export const useProjects = () => useScoped<Project[]>("projects", "/projects");
export const useProposals = () => useScoped<Proposal[]>("proposals", "/proposals");
export const useServer = () => useScoped<ServerStatus>("integrations", "/integrations");
export const useMeetings = (when: "upcoming" | "past") => useScoped<Meeting[]>(["meetings", when], `/meetings?when=${when}`);
export const useMeeting = (id: string) => useScoped<MeetingDetail>(["meeting", id], `/meetings/${id}`);
export const useCommitments = (params: string) => useScoped<Commitment[]>(["commitments", params], `/commitments?${params}`);

export function useAuditLog() {
  const { company } = useWorkspace();
  return useInfiniteQuery({
    queryKey: ["w", company.id, "audit"],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      api<AuditPage>("GET", `/companies/${company.id}/audit-log${pageParam ? `?before=${pageParam}` : ""}`),
    getNextPageParam: (page) => page.next_before,
  });
}

/** Change something in the current workspace, then refresh everything that might show it. */
export function useAction<V, T = void>(
  run: (base: string, vars: V) => Promise<T>,
  options: { success?: string | ((data: T, vars: V) => string); quietError?: boolean; onSuccess?: (data: T, vars: V) => void } = {},
) {
  const { company } = useWorkspace();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: (vars: V) => run(`/companies/${company.id}`, vars),
    onSuccess: (data, vars) => {
      void queries.invalidateQueries({ queryKey: ["w", company.id] });
      void queries.invalidateQueries({ queryKey: ["me"] });
      if (options.success) toast.success(typeof options.success === "string" ? options.success : options.success(data, vars));
      options.onSuccess?.(data, vars);
    },
    onError: (e) => {
      if (!options.quietError) toast.error(message(e));
    },
  });
}
