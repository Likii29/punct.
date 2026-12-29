// Builds the extension into dist/. PUNCT_WEB_URL and PUNCT_API_URL choose which Punct. it talks to.
import { cp, mkdir, rm, writeFile } from "node:fs/promises";
import { build } from "esbuild";

const web = (process.env.PUNCT_WEB_URL ?? "http://localhost:3000").replace(/\/$/, "");
const api = (process.env.PUNCT_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
await rm("dist", { recursive: true, force: true });
await mkdir("dist");
await cp("public", "dist", { recursive: true });
await build({ entryPoints: ["src/popup.tsx", "src/background.ts"], bundle: true, minify: true, format: "esm", target: "chrome120", outdir: "dist", jsx: "automatic", define: { __WEB__: JSON.stringify(web), "process.env.NODE_ENV": '"production"' } });
// Chrome match patterns don't take a port, so localhost covers any.
const match = (url) => `${new URL(url).protocol}//${new URL(url).hostname}/*`;
await writeFile("dist/manifest.json", JSON.stringify({
  manifest_version: 3,
  name: "Punct.",
  version: "0.1.0",
  description: "Capture commitments from any page, and never miss one.",
  icons: { 16: "icon16.png", 48: "icon48.png", 128: "icon128.png" },
  action: { default_popup: "popup.html", default_icon: { 16: "icon16.png", 48: "icon48.png" } },
  background: { service_worker: "background.js", type: "module" },
  // activeTab and scripting read the selected text only when the person clicks. No access to pages in the background.
  permissions: ["storage", "contextMenus", "notifications", "alarms", "activeTab", "scripting"],
  host_permissions: [match(api)],
  externally_connectable: { matches: [match(web)] },
}, null, 2));
console.log(`Built dist/ for ${web}`);
