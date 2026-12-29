declare const __WEB__: string;
export const WEB = __WEB__;

export type Connection = { token: string; company_id: string; api: string };
export const connection = async () => (await chrome.storage.local.get("connection")).connection as Connection | undefined;

export class SignedOut extends Error {}

export async function api<T>(method: string, path: string, body?: unknown): Promise<T> {
  const c = await connection();
  if (!c) throw new SignedOut("Not connected");
  const res = await fetch(`${c.api}/v1/companies/${c.company_id}${path}`, {
    method,
    headers: { Authorization: `Bearer ${c.token}`, ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  }).catch(() => { throw new Error("Can't reach Punct. Check your connection."); });
  if (res.status === 401) {
    await chrome.storage.local.remove("connection");
    throw new SignedOut("Not connected");
  }
  if (res.status === 204) return undefined as T;
  const json = await res.json().catch(() => null);
  if (!res.ok) throw new Error(json?.error?.message ?? "Something went wrong. Try again.");
  return json as T;
}

export type Draft = { text: string; url: string; title: string };
