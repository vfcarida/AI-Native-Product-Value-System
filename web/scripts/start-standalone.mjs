#!/usr/bin/env node
/**
 * Zero-warning Next.js 15 standalone server launcher (Wave 22 / v6.3.0).
 *
 * Ensures `.next/static` and `public/` assets are mirrored into `.next/standalone`
 * before executing `node .next/standalone/server.js`, eliminating the
 * `"next start" does not work with "output: standalone"` warning across local dev,
 * Docker, and Playwright E2E runs.
 */

import { cpSync, existsSync, mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { spawn } from "node:child_process";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(scriptDir, "..");
const standaloneDir = path.join(webRoot, ".next", "standalone");
const serverEntry = path.join(standaloneDir, "server.js");

if (!existsSync(serverEntry)) {
  console.error(
    `Standalone server not found at ${serverEntry}. Run "npm --prefix web run build" first.`
  );
  process.exit(1);
}

const srcStatic = path.join(webRoot, ".next", "static");
const dstStatic = path.join(standaloneDir, ".next", "static");
if (existsSync(srcStatic)) {
  mkdirSync(path.dirname(dstStatic), { recursive: true });
  cpSync(srcStatic, dstStatic, { recursive: true, force: true });
}

const srcPublic = path.join(webRoot, "public");
const dstPublic = path.join(standaloneDir, "public");
if (existsSync(srcPublic)) {
  cpSync(srcPublic, dstPublic, { recursive: true, force: true });
}

const child = spawn(process.execPath, [serverEntry], {
  cwd: standaloneDir,
  stdio: "inherit",
  env: {
    ...process.env,
    HOSTNAME: process.env.HOSTNAME ?? "127.0.0.1",
    PORT: process.env.PORT ?? "3000",
  },
});

const forwardSignal = (sig) => {
  if (!child.killed) {
    child.kill(sig);
  }
};
process.on("SIGINT", () => forwardSignal("SIGINT"));
process.on("SIGTERM", () => forwardSignal("SIGTERM"));

child.on("exit", (code) => {
  process.exit(code ?? 0);
});
