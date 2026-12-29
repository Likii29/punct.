import { api, connection, SignedOut, WEB, type Draft } from "./api";

type Notifications = { items: { id: string; title: string; body: string | null; read_at: string | null; created_at: string; entity_type: string | null; entity_id: string | null }[]; unread: number; unread_messages: number; pending_proposals: number };

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({ id: "capture", title: "Add to Punct. as a commitment", contexts: ["selection", "page", "link"] });
  chrome.alarms.create("check", { periodInMinutes: 1 });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const draft: Draft = { text: info.selectionText ?? "", url: info.linkUrl ?? info.pageUrl ?? tab?.url ?? "", title: tab?.title ?? "" };
  await chrome.storage.session.set({ draft });
  // openPopup needs a focused window; the badge is the fallback.
  await chrome.action.openPopup().catch(() => chrome.action.setBadgeText({ text: "+" }));
});

// Only pages on the Punct. site can send this (externally_connectable), after the person presses Connect there.
chrome.runtime.onMessageExternal.addListener((message, sender, reply) => {
  if (sender.origin !== new URL(WEB).origin || message?.type !== "connect" || typeof message.token !== "string") return reply({ ok: false });
  chrome.storage.local.set({ connection: { token: message.token, company_id: message.company_id, api: message.api }, since: new Date().toISOString() }).then(() => {
    reply({ ok: true });
    void check();
  });
  return true;
});

async function check() {
  if (!(await connection())) return chrome.action.setBadgeText({ text: "" });
  try {
    const n = await api<Notifications>("GET", "/notifications");
    const count = n.unread + n.pending_proposals;
    await chrome.action.setBadgeBackgroundColor({ color: "#4a4ce8" });
    await chrome.action.setBadgeText({ text: count ? String(count) : "" });
    const { since } = await chrome.storage.local.get("since");
    const fresh = n.items.filter((i) => !i.read_at && i.created_at > ((since as string) ?? ""));
    for (const i of fresh.slice(0, 3)) chrome.notifications.create(`${i.entity_type}:${i.entity_id}:${i.id}`, { type: "basic", iconUrl: "icon128.png", title: i.title, message: i.body ?? "" });
    if (fresh.length) await chrome.storage.local.set({ since: fresh.map((i) => i.created_at).sort().at(-1) });
  } catch (e) {
    if (e instanceof SignedOut) await chrome.action.setBadgeText({ text: "" });
  }
}

chrome.alarms.onAlarm.addListener((a) => { if (a.name === "check") void check(); });
chrome.runtime.onStartup.addListener(() => void check());
chrome.notifications.onClicked.addListener(async (id) => {
  const [type, entity] = id.split(":");
  const me = await api<{ slug: string; web_url: string }>("GET", "/extension/me").catch(() => null);
  const path = { commitment: `/ledger/${entity}`, meeting: `/meetings/${entity}`, conversation: `/messages/${entity}`, appointment: "/calendar" }[type] ?? "/inbox";
  if (me) void chrome.tabs.create({ url: `${me.web_url}/w/${me.slug}${path}` });
  chrome.notifications.clear(id);
});
