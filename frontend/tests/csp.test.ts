import { buildCspHeader } from "@/next.config";

describe("Content Security Policy", () => {
  it("allows unsafe-eval only in development (Next.js fast refresh)", () => {
    const devCsp = buildCspHeader(true);
    expect(devCsp).toContain(
      "script-src 'self' 'unsafe-inline' 'unsafe-eval'"
    );
  });

  it("does not allow unsafe-eval in production", () => {
    const prodCsp = buildCspHeader(false);
    expect(prodCsp).not.toContain("'unsafe-eval'");
    expect(prodCsp).toContain("script-src 'self' 'unsafe-inline'");
  });

  it("keeps the rest of the CSP identical between environments", () => {
    const devCsp = buildCspHeader(true);
    const prodCsp = buildCspHeader(false);
    const devWithoutUnsafeEval = devCsp.replace(" 'unsafe-eval'", "");
    expect(devWithoutUnsafeEval).toBe(prodCsp);
  });
  it("allows the configured API origin without a wildcard or a fixed port", () => {
    const csp = buildCspHeader(false, "http://localhost:8001/api");
    expect(csp).toContain("connect-src 'self' http://localhost:8001;");
    expect(csp).not.toContain("http://localhost:8000");
    expect(buildCspHeader(false, "https://api.example.com")).toContain(
      "connect-src 'self' https://api.example.com;"
    );
    expect(() => buildCspHeader(false, "file:///api")).toThrow("must use HTTP or HTTPS");
  });
});
