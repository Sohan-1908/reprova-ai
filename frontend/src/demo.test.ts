import { afterEach, expect, it, vi } from "vitest";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.resetModules();
});

it("the online demo reads recorded files and never changes anything", async () => {
  vi.stubEnv("MODE", "demo");
  vi.stubEnv("BASE_URL", "/reprova/");
  const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) =>
    Response.json({ text: "log", offset: 3 }),
  );
  vi.stubGlobal("fetch", fetchMock);
  vi.resetModules();
  const api = await import("./api");

  await expect(api.getRunLog("r1", 0)).resolves.toEqual({ text: "log", offset: 3 });
  await expect(api.getRunLog("r1", 3)).resolves.toEqual({ text: "", offset: 3 });
  await expect(api.deleteRun("r1")).rejects.toThrow("read-only");
  await expect(api.createWorkspace("x")).rejects.toThrow("read-only");
  expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(["/reprova/demo/runs/r1/log.json"]);
  expect(api.reportFileUrl("r1")).toBe("/reprova/demo/runs/r1/report.md");
  expect(api.paperFileUrl({ source_url: "https://arxiv.org/abs/1607.01759v3" } as never)).toBe(
    "https://arxiv.org/pdf/1607.01759v3",
  );
});
