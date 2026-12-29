import type { components } from "./api-schema";

type S = components["schemas"];
export type Me = S["Me"];
export type Company = S["Company"];
export type WorkspaceView = S["WorkspaceView"];
export type Policies = S["Policies"];
export type Member = S["Member"];
export type Department = S["Department"];
export type Invitation = S["Invitation"];
export type InviteResult = S["InviteResult"];
export type InvitationPreview = S["InvitationPreview"];
export type RoleMatrix = S["RoleMatrix"];
export type AuditPage = S["AuditPage"];
export type Dashboard = S["Dashboard"];
export type CommitmentItem = S["CommitmentItem"];
export type Role = Member["role"];
export type EditableRole = Exclude<Role, "owner">;

export const ROLE_LABEL: Record<Role, string> = {
  owner: "Owner",
  admin: "Administrator",
  manager: "Manager",
  employee: "Employee",
};
export const RANK: Record<Role, number> = { owner: 4, admin: 3, manager: 2, employee: 1 };
export const rolesBelow = (role: Role) =>
  (["admin", "manager", "employee"] as const).filter((r) => RANK[r] < RANK[role]);

export type Conversation = S["Conversation"];
export type Message = S["Message"];
export type MessagePage = S["MessagePage"];
export type Attachment = S["Message"]["attachments"][number];
export type Project = S["Project"];
export type SearchHit = S["SearchHit"];
export type Commitment = S["Commitment"];
export type CommitmentDetail = S["CommitmentDetail"];
export type Stats = S["Stats"];
export type NotificationList = S["NotificationList"];
export type Reminder = S["Reminder"];
export type Preferences = S["Preferences"];
export type Proposal = S["Proposal"];
export type Calendar = S["Calendar"];
export type CalendarEvent = S["CalendarEvent"];
export type Appointment = S["Appointment"];
export type AppointmentCreated = S["AppointmentCreated"];
export type Rsvp = S["Rsvp"];
export type Meeting = S["Meeting"];
export type MeetingDetail = S["MeetingDetail"];
export type AssistantThread = S["Thread"];
export type AssistantMessage = S["AssistantMessage"];
export type ServerStatus = S["ServerStatus"];
