import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { PORTAL_MESSAGES } from "@/lib/i18n/messages";

function collectPageFiles(dir: string): string[] {
  const found: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      found.push(...collectPageFiles(full));
    } else if (entry.isFile() && entry.name === "page.tsx") {
      found.push(full);
    }
  }
  return found;
}

describe("Wave 22 Global i18n Coverage & Parity", () => {
  it("maintains 100% key parity and non-empty strings between pt-BR and en", () => {
    const ptKeys = Object.keys(PORTAL_MESSAGES["pt-BR"]).sort();
    const enKeys = Object.keys(PORTAL_MESSAGES.en).sort();
    expect(enKeys).toEqual(ptKeys);
    expect(ptKeys.length).toBeGreaterThanOrEqual(60);

    for (const key of ptKeys) {
      expect((PORTAL_MESSAGES["pt-BR"] as Record<string, string>)[key]?.trim()).toBeTruthy();
      expect((PORTAL_MESSAGES.en as Record<string, string>)[key]?.trim()).toBeTruthy();
    }
  });

  it("wires useLocale() across all 27 portal pages", () => {
    const appDir = path.resolve(__dirname, "..", "app");
    const pages = collectPageFiles(appDir);
    expect(pages.length).toBe(27);

    const missing: string[] = [];
    for (const pagePath of pages) {
      const src = fs.readFileSync(pagePath, "utf-8");
      if (!src.includes("useLocale")) {
        missing.push(path.relative(appDir, pagePath));
      }
    }
    expect(missing).toEqual([]);
  });
});
