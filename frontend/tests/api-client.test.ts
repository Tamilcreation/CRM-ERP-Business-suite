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

  it("FE-01: performs single-flight refresh on concurrent 401 responses and retries with fresh CSRF token", async () => {
    document.cookie = "bs_csrf_token=old-csrf; path=/";
    let refreshCalls = 0;
    let firstResourceAttempts = 0;
    let secondResourceAttempts = 0;

    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) {
        refreshCalls += 1;
        await new Promise((resolve) => setTimeout(resolve, 10));
        document.cookie = "bs_csrf_token=new-csrf; path=/";
        return {
          ok: true,
          status: 200,
          json: async () => ({ status: "refreshed" }),
        } as Response;
      }
      if (url.endsWith("/organizations/current")) {
        firstResourceAttempts += 1;
        if (firstResourceAttempts === 1) {
          return {
            ok: false,
            status: 401,
            json: async () => ({ message: "Token expired" }),
          } as Response;
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({ id: "org-1" }),
        } as Response;
      }
      if (url.endsWith("/branches")) {
        secondResourceAttempts += 1;
        if (secondResourceAttempts === 1) {
          return {
            ok: false,
            status: 401,
            json: async () => ({ message: "Token expired" }),
          } as Response;
        }
        const headers = init?.headers as Headers;
        return {
          ok: true,
          status: 200,
          json: async () => ({ csrf: headers.get("X-CSRF-Token") }),
        } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const [orgRes, branchRes] = await Promise.all([
      apiRequest<{ id: string }>("/organizations/current"),
      apiRequest<{ csrf: string }>("/branches", { method: "POST", body: { name: "HQ" } }),
    ]);

    expect(refreshCalls).toBe(1);
    expect(orgRes.id).toBe("org-1");
    expect(branchRes.csrf).toBe("new-csrf");
  });

  it("FE-01: does not attempt token refresh on /auth/login 401 responses", async () => {
    const fetchMock = jest.fn().mockResolvedValue({
      ok: false,
      status: 401,
      json: async () => ({ error: { message: "Invalid credentials" } }),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    await expect(
      apiRequest("/auth/login", { method: "POST", body: { email: "a@b.com", password: "wrong" } }),
    ).rejects.toThrow("Invalid credentials");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
