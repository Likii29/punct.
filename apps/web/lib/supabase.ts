import { createBrowserClient } from "@supabase/ssr";
import { env } from "./env";

/** Browser client. createBrowserClient returns the same instance on every call. */
export const supabase = () => createBrowserClient(env.supabaseUrl, env.supabaseKey);

const MESSAGES: Record<string, string> = {
  invalid_credentials: "That email and password don't match an account.",
  user_already_exists: "There's already an account with that email. Sign in instead.",
  email_exists: "There's already an account with that email. Sign in instead.",
  email_not_confirmed: "Confirm your email first. We sent you a link when you signed up.",
  weak_password: "Choose a longer password, at least 8 characters.",
  same_password: "Choose a password you haven't used here before.",
  over_email_send_rate_limit: "Too many emails sent. Wait a few minutes and try again.",
  over_request_rate_limit: "Too many attempts. Wait a few minutes and try again.",
  signup_disabled: "New accounts are turned off for this site.",
};

export function authMessage(error: { code?: string; status?: number; message: string }) {
  if (error.code && MESSAGES[error.code]) return MESSAGES[error.code];
  if (!error.status) return "Can't reach the sign-in service. Check your connection and try again.";
  return error.message;
}
