import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import ts from "typescript";

interface OpenApiSchemaProperty {
  type?: string;
  anyOf?: Array<{ type?: string; $ref?: string }>;
}

interface OpenApiSchemaDef {
  type?: string;
  properties?: Record<string, OpenApiSchemaProperty>;
  required?: string[];
  allOf?: Array<{ $ref?: string; properties?: Record<string, OpenApiSchemaProperty> }>;
}

interface OpenApiDocument {
  paths: Record<string, Record<string, unknown>>;
  components: { schemas: Record<string, OpenApiSchemaDef> };
}

interface TsFieldInfo {
  optional: boolean;
  nullable: boolean;
}

function loadLiveOrSnapshotOpenApi(): { doc: OpenApiDocument; source: "live" | "snapshot" } {
  const repoRoot = path.resolve(__dirname, "../..");
  const winPython = path.join(repoRoot, "backend", ".venv", "Scripts", "python.exe");
  const unixPython = path.join(repoRoot, "backend", ".venv", "bin", "python");
  const pythonBin = fs.existsSync(winPython)
    ? winPython
    : fs.existsSync(unixPython)
      ? unixPython
      : null;

  if (pythonBin) {
    const raw = execFileSync(
      pythonBin,
      [
        "-c",
        "import json, sys; sys.path.insert(0, 'backend'); from app.main import create_app; print(json.dumps(create_app().openapi()))",
      ],
      { cwd: repoRoot, encoding: "utf-8", maxBuffer: 20 * 1024 * 1024 }
    );
    return { doc: JSON.parse(raw) as OpenApiDocument, source: "live" };
  }

  // Node-only CI frontend job fallback; parallel backend CI job enforces live == snapshot.
  const snapshotRaw = fs.readFileSync(
    path.join(repoRoot, "docs", "api", "openapi.json"),
    "utf-8"
  );
  return { doc: JSON.parse(snapshotRaw) as OpenApiDocument, source: "snapshot" };
}

function collectInterfaceFields(files: string[]): Map<string, Map<string, TsFieldInfo>> {
  const program = ts.createProgram(files, {
    target: ts.ScriptTarget.ES2022,
    module: ts.ModuleKind.ESNext,
    moduleResolution: ts.ModuleResolutionKind.Bundler,
    strict: true,
  });
  const checker = program.getTypeChecker();
  const declarations = new Map<string, ts.InterfaceDeclaration>();

  for (const filePath of files) {
    const sf = program.getSourceFile(filePath);
    if (!sf) throw new Error(`Unable to parse TypeScript file: ${filePath}`);
    ts.forEachChild(sf, (node) => {
      if (ts.isInterfaceDeclaration(node)) {
        declarations.set(node.name.text, node);
      }
    });
  }

  const resolved = new Map<string, Map<string, TsFieldInfo>>();
  const resolveInterface = (name: string): Map<string, TsFieldInfo> => {
    const cached = resolved.get(name);
    if (cached) return cached;
    const decl = declarations.get(name);
    if (!decl) throw new Error(`Missing TS interface: ${name}`);
    const fields = new Map<string, TsFieldInfo>();
    if (decl.heritageClauses) {
      for (const clause of decl.heritageClauses) {
        for (const expr of clause.types) {
          const baseName = expr.expression.getText();
          if (declarations.has(baseName)) {
            for (const [k, v] of resolveInterface(baseName)) fields.set(k, v);
          }
        }
      }
    }
    for (const member of decl.members) {
      if (!ts.isPropertySignature(member) || !member.name || !member.type) continue;
      const key = member.name.getText().replace(/['"]/g, "");
      const typeText = member.type.getText();
      const tsType = checker.getTypeFromTypeNode(member.type);
      const nullable =
        Boolean(tsType.flags & ts.TypeFlags.Null) ||
        (tsType.isUnion() && tsType.types.some((t) => Boolean(t.flags & ts.TypeFlags.Null))) ||
        /\bnull\b/.test(typeText);
      fields.set(key, { optional: Boolean(member.questionToken), nullable });
    }
    resolved.set(name, fields);
    return fields;
  };

  for (const key of declarations.keys()) resolveInterface(key);
  return resolved;
}

function isPropertyNullable(prop: OpenApiSchemaProperty): boolean {
  if (prop.type === "null") return true;
  if (prop.anyOf) return prop.anyOf.some((branch) => branch.type === "null");
  return false;
}

describe("AR 3D-1 live app.openapi() <-> TypeScript AST contract", () => {
  const { doc, source } = loadLiveOrSnapshotOpenApi();
  const tsFields = collectInterfaceFields([
    path.resolve(__dirname, "../types/ar.ts"),
    path.resolve(__dirname, "../types/sales.ts"),
    path.resolve(__dirname, "../types/crm.ts"),
  ]);

  const expectedEndpoints: Array<[string, string]> = [
    ["/api/v1/finance/tax-rates", "get"],
    ["/api/v1/finance/tax-rates", "post"],
    ["/api/v1/finance/tax-rates/{rate_id}", "patch"],
    ["/api/v1/finance/tax-rates/{rate_id}", "delete"],
    ["/api/v1/finance/invoices", "get"],
    ["/api/v1/finance/invoices/export", "get"],
    ["/api/v1/finance/invoices", "post"],
    ["/api/v1/finance/invoices/from-order/{order_id}", "post"],
    ["/api/v1/finance/invoices/{invoice_id}", "get"],
    ["/api/v1/finance/invoices/{invoice_id}", "patch"],
    ["/api/v1/finance/invoices/{invoice_id}", "delete"],
    ["/api/v1/finance/invoices/{invoice_id}/issue", "post"],
    ["/api/v1/finance/invoices/{invoice_id}/void", "post"],
    ["/api/v1/finance/notes", "get"],
    ["/api/v1/finance/notes", "post"],
    ["/api/v1/finance/notes/{note_id}", "get"],
    ["/api/v1/finance/notes/{note_id}", "patch"],
    ["/api/v1/finance/notes/{note_id}", "delete"],
    ["/api/v1/finance/notes/{note_id}/issue", "post"],
    ["/api/v1/finance/notes/{note_id}/void", "post"],
    ["/api/v1/finance/reconciliation/ar-control", "get"],
  ];

  test("contains all 21 AR 3D-1 endpoints", () => {
    expect(["live", "snapshot"]).toContain(source);
    expect(expectedEndpoints).toHaveLength(21);
    for (const [route, method] of expectedEndpoints) {
      expect(doc.paths[route]).toBeDefined();
      expect(doc.paths[route]?.[method]).toBeDefined();
    }
  });

  const schemaPairs: Array<[string, string]> = [
    ["TaxRateRead", "TaxRateRead"],
    ["TaxRateCreate", "TaxRateCreatePayload"],
    ["TaxRateUpdate", "TaxRateUpdatePayload"],
    ["ArInvoiceRead", "ArInvoiceRead"],
    ["ArInvoiceDetailRead", "ArInvoiceDetailRead"],
    ["ArInvoiceLineRead", "ArInvoiceLineRead"],
    ["ArInvoiceCreate", "ArInvoiceCreatePayload"],
    ["ArInvoiceUpdate", "ArInvoiceUpdatePayload"],
    ["ArInvoiceFromOrderRequest", "ArInvoiceFromOrderPayload"],
    ["ArIssueRequest", "ArIssuePayload"],
    ["ArVoidRequest", "ArVoidPayload"],
    ["ArNoteRead", "ArNoteRead"],
    ["ArNoteDetailRead", "ArNoteDetailRead"],
    ["ArNoteLineRead", "ArNoteLineRead"],
    ["ArNoteCreate", "ArNoteCreatePayload"],
    ["ArNoteUpdate", "ArNoteUpdatePayload"],
    ["ArControlReconciliationRead", "ArControlReconciliationRead"],
  ];

  test.each(schemaPairs)(
    "OpenAPI schema %s matches TS interface %s field-for-field",
    (schemaName, tsName) => {
      const schema = doc.components.schemas[schemaName];
      expect(schema).toBeDefined();
      const props: Record<string, OpenApiSchemaProperty> = { ...(schema?.properties ?? {}) };
      for (const part of schema?.allOf ?? []) {
        if (part.properties) Object.assign(props, part.properties);
      }
      const fields = tsFields.get(tsName);
      expect(fields).toBeDefined();
      if (!fields) return;

      const apiKeys = Object.keys(props).sort();
      const tsKeys = Array.from(fields.keys()).sort();
      expect(tsKeys).toEqual(apiKeys);

      for (const [key, prop] of Object.entries(props)) {
        const tsInfo = fields.get(key);
        expect(tsInfo).toBeDefined();
        if (isPropertyNullable(prop) && schemaName.endsWith("Read")) {
          expect(tsInfo?.nullable).toBe(true);
        }
      }
    }
  );

  test("AR list schemas return { items, total, limit, offset } matching ArListResponse", () => {
    for (const listName of ["TaxRateListRead", "ArInvoiceListRead", "ArNoteListRead"]) {
      const schema = doc.components.schemas[listName];
      expect(schema).toBeDefined();
      expect(Object.keys(schema?.properties ?? {}).sort()).toEqual([
        "items",
        "limit",
        "offset",
        "total",
      ]);
    }
  });

  test("NoteReasonCode options match OpenAPI enum verbatim", () => {
    const schema = doc.components.schemas.NoteReasonCode as { enum?: string[] } | undefined;
    const expected = [...(schema?.enum ?? [])].sort();
    expect(expected.length).toBeGreaterThan(0);
    const helpersSrc = fs.readFileSync(
      path.resolve(__dirname, "../components/finance/ar-helpers.tsx"),
      "utf-8"
    );
    const block = /NOTE_REASON_OPTIONS[\s\S]*?\[([\s\S]*?)\];/.exec(helpersSrc)?.[1] ?? "";
    const actual = Array.from(block.matchAll(/value:\s*"([^"]+)"/g), (m) => m[1]).sort();
    expect(actual).toEqual(expected);
  });

  test("notes schema never reintroduces affects_billed_qty (A2) and requires original_invoice_line_id (A15)", () => {
    const noteLineCreate = doc.components.schemas.ArNoteLineInput;
    expect(noteLineCreate?.properties?.affects_billed_qty).toBeUndefined();
    expect(noteLineCreate?.required).toContain("original_invoice_line_id");
  });

  test("live OpenAPI matches committed docs/api/openapi.json when Python venv is available", () => {
    if (source !== "live") return;
    const snapshotRaw = fs.readFileSync(
      path.resolve(__dirname, "../../docs/api/openapi.json"),
      "utf-8"
    );
    expect(doc).toEqual(JSON.parse(snapshotRaw));
  });
});
