import { apiRequest, readCookieValue } from "@/services/api-client";

describe("api-client", () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    jest.restoreAllMocks();
    globalThis.fetch = originalFetch;
    document.cookie = "bs_csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
  });

  it("extracts cookie values accurately", () => {
    expect(readCookieValue("bs_csrf_token", "other=1; bs_csrf_token=abc123")).toBe(
      "abc123"
    );
    expect(readCookieValue("missing", "other=1")).toBeNull();
  });

  it("sends credentials=include and attaches X-CSRF-Token on POST", async () => {
    document.cookie = "bs_csrf_token=test-csrf-value; path=/";
    const fetchMock = jest.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ status: "ok" }),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    await apiRequest<{ status: string }>("/auth/logout", {
      method: "POST",
      body: { allSessions: true },
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(init.credentials).toBe("include");
    const headers = init.headers as Headers;
    expect(headers.get("X-CSRF-Token")).toBe("test-csrf-value");
    expect(headers.get("Content-Type")).toBe("application/json");
  });
});
