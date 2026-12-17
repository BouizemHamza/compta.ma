import { afterEach, describe, expect, it, vi } from "vitest";
import { apiUrl, getApiBase, setApiBase } from "../api";
import {
  isTauri,
  loadDesktopConfig,
  normalizeServerUrl,
  saveDesktopConfig,
  type DesktopConfig,
} from "./desktop";

afterEach(() => {
  setApiBase("");
  delete (globalThis as { window?: unknown }).window;
});

describe("normalizeServerUrl", () => {
  it("normalizes LAN addresses with or without scheme", () => {
    expect(normalizeServerUrl("lan", "192.168.1.50:8000")).toEqual({ ok: true, url: "http://192.168.1.50:8000" });
    expect(normalizeServerUrl("lan", "http://192.168.1.50:8000/")).toEqual({ ok: true, url: "http://192.168.1.50:8000" });
    expect(normalizeServerUrl("lan", "https://compta.lan:8443///")).toEqual({ ok: true, url: "https://compta.lan:8443" });
  });

  it("requires HTTPS for Cloud mode and rejects plain HTTP", () => {
    expect(normalizeServerUrl("cloud", "app.compta.ma")).toEqual({ ok: true, url: "https://app.compta.ma" });
    expect(normalizeServerUrl("cloud", "https://app.compta.ma/")).toEqual({ ok: true, url: "https://app.compta.ma" });
    const bad = normalizeServerUrl("cloud", "http://app.compta.ma");
    expect(bad.ok).toBe(false);
  });

  it("rejects empty or invalid URLs", () => {
    expect(normalizeServerUrl("lan", "   ").ok).toBe(false);
    expect(normalizeServerUrl("lan", "ftp://192.168.1.50").ok).toBe(false);
  });
});

describe("apiUrl configurable base", () => {
  it("defaults to /api relative path for web deployments", () => {
    expect(getApiBase()).toBe("");
    expect(apiUrl("/auth/session/")).toBe("/api/auth/session/");
  });

  it("prefixes configured desktop server URL without double slashes", () => {
    setApiBase("http://192.168.1.50:8000/");
    expect(getApiBase()).toBe("http://192.168.1.50:8000");
    expect(apiUrl("/auth/session/")).toBe("http://192.168.1.50:8000/api/auth/session/");
  });
});

describe("Tauri detection and config persistence round-trip (all 3 modes)", () => {
  it("returns isTauri() === false outside Tauri webview", () => {
    expect(isTauri()).toBe(false);
  });

  it("writes and reads back LAN, Cloud, and Standalone configs via Tauri IPC", async () => {
    let persisted: DesktopConfig | null = null;
    const invoke = vi.fn(async (cmd: string, args?: Record<string, unknown>) => {
      if (cmd === "save_connection_config") {
        persisted = (args?.config as DesktopConfig) ?? null;
        return;
      }
      if (cmd === "load_connection_config") {
        return persisted;
      }
      throw new Error(`unexpected command ${cmd}`);
    });
    (globalThis as { window?: unknown }).window = { __TAURI__: { core: { invoke } } };

    expect(isTauri()).toBe(true);
    expect(await loadDesktopConfig()).toBeNull();

    const cases: DesktopConfig[] = [
      { mode: "lan", serverUrl: "http://192.168.1.50:8000" },
      { mode: "cloud", serverUrl: "https://app.compta.ma" },
      { mode: "standalone" },
    ];
    for (const cfg of cases) {
      await saveDesktopConfig(cfg);
      expect(await loadDesktopConfig()).toEqual(cfg);
    }
  });
});
