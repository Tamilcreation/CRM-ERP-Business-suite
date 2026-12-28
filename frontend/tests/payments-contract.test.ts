import fs from "node:fs";
import path from "node:path";
import ts from "typescript";

interface OpenApiSchemaProperty {
  type?: string;
  anyOf?: Array<{ type?: string; $ref?: string }>;
}

interface OpenApiSchemaDef {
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

function loadOpenApiDoc(): OpenApiDocument {
  const openapiPath = path.resolve(__dirname, "../../docs/api/openapi.json");
  return JSON.parse(fs.readFileSync(openapiPath, "utf-8")) as OpenApiDocument;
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
  const resolved = new Map<string, Map<string, TsFieldInfo>>();

  for (const filePath of files) {
    const sf = program.getSourceFile(filePath);
    if (!sf) throw new Error(`Cannot parse ${filePath}`);
    ts.forEachChild(sf, (node) => {
      if (ts.isInterfaceDeclaration(node)) declarations.set(node.name.text, node);
    });
  }

  const resolve = (name: string): Map<string, TsFieldInfo> => {
    const cached = resolved.get(name);
    if (cached) return cached;
    const decl = declarations.get(name);
    const fields = new Map<string, TsFieldInfo>();
    if (!decl) return fields;
    for (const hc of decl.heritageClauses ?? []) {
      if (hc.token !== ts.SyntaxKind.ExtendsKeyword) continue;
      for (const expr of hc.types) {
        for (const [k, v] of resolve(expr.expression.getText())) fields.set(k, v);
      }
    }
    for (const member of decl.members) {
      if (!ts.isPropertySignature(member) || !member.name) continue;
      const key = member.name.getText(decl.getSourceFile());
      const nullable = member.type
        ? /\bnull\b/.test(checker.typeToString(checker.getTypeFromTypeNode(member.type)))
        : false;
      fields.set(key, { optional: Boolean(member.questionToken), nullable });
    }
    resolved.set(name, fields);
    return fields;
  };

  for (const name of declarations.keys()) resolve(name);
  return resolved;
}

function extractServiceEndpoints(serviceFile: string): Array<{ method: string; apiPath: string }> {
  const sf = ts.createSourceFile(
    serviceFile,
    fs.readFileSync(serviceFile, "utf-8"),
    ts.ScriptTarget.ES2022,
    true
  );
  const endpoints: Array<{ method: string; apiPath: string }> = [];

  const visit = (node: ts.Node) => {
    if (
      ts.isCallExpression(node) &&
      ts.isIdentifier(node.expression) &&
      node.expression.text === "apiRequest" &&
      node.arguments.length >= 1
    ) {
      const arg0 = node.arguments[0];
      if (!arg0) return;
      let rawPath = arg0.getText(sf).replace(/^[`'"]|[`'"]$/g, "");
      rawPath = rawPath.replace(/\$\{qs\}/g, "");
      rawPath = rawPath.replace(/\$\{([a-zA-Z0-9_]+)\}/g, "{$1}");
      let method = "get";
      const opts = node.arguments[1];
      if (opts && ts.isObjectLiteralExpression(opts)) {
        for (const prop of opts.properties) {
          if (
            ts.isPropertyAssignment(prop) &&
            prop.name.getText(sf) === "method" &&
            ts.isStringLiteral(prop.initializer)
          ) {
            method = prop.initializer.text.toLowerCase();
          }
        }
      }
      endpoints.push({ method, apiPath: `/api/v1${rawPath}` });
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return endpoints;
}

function isPropertyNullable(prop: OpenApiSchemaProperty): boolean {
  if (prop.type === "null") return true;
  if (prop.anyOf) return prop.anyOf.some((b) => b.type === "null");
  return false;
}

describe("Payments 3D-3a OpenAPI <-> TypeScript AST contract", () => {
  const doc = loadOpenApiDoc();
  const tsFields = collectInterfaceFields([path.resolve(__dirname, "../types/payments.ts")]);
  const endpoints = extractServiceEndpoints(path.resolve(__dirname, "../services/payments.ts"));

  test("services/payments.ts calls all 20 receipt endpoints matching docs/api/openapi.json", () => {
    expect(endpoints).toHaveLength(20);
    for (const { method, apiPath } of endpoints) {
      expect(doc.paths[apiPath]).toBeDefined();
      expect(doc.paths[apiPath]?.[method]).toBeDefined();
    }
    // Phase 3D-3b introduces supplier-payments backend endpoints; 3D-3c/3D-3d remain absent.
    const spPaths = Object.keys(doc.paths).filter((p) => p.includes("supplier-payments"));
    expect(spPaths.length).toBeGreaterThanOrEqual(10);
    expect(Object.keys(doc.paths).some((p) => p.includes("bank-reconciliation"))).toBe(false);
  });

  const schemaPairs: Array<[string, string]> = [
    ["ReceiptsSettingsRead", "ReceiptsSettingsRead"],
    ["ReceiptsActivateRequest", "ReceiptsActivatePayload"],
    ["PaymentAccountCreateRequest", "PaymentAccountCreatePayload"],
    ["PaymentAccountUpdateRequest", "PaymentAccountUpdatePayload"],
    ["PaymentAccountRead", "PaymentAccountRead"],
    ["PaymentAccountListRead", "PaymentAccountListRead"],
    ["ReceiptAllocationInput", "ReceiptAllocationInputPayload"],
    ["ReceiptCreateRequest", "ReceiptCreatePayload"],
    ["ReceiptUpdateRequest", "ReceiptUpdatePayload"],
    ["ReceiptVersionActionRequest", "ReceiptVersionActionPayload"],
    ["ReceiptRejectRequest", "ReceiptRejectPayload"],
    ["ReceiptPostRequest", "ReceiptPostPayload"],
    ["ReceiptAllocateRequest", "ReceiptAllocatePayload"],
    ["ReceiptUnapplyRequest", "ReceiptUnapplyPayload"],
    ["ReceiptReverseRequest", "ReceiptReversePayload"],
    ["ReceiptEventRead", "ReceiptEventRead"],
    ["ReceiptAllocationRead", "ReceiptAllocationRead"],
    ["ReceiptRead", "ReceiptRead"],
    ["ReceiptDetailRead", "ReceiptDetailRead"],
    ["ReceiptListRead", "ReceiptListRead"],
    ["ArOpenItemRead", "ArOpenItemRead"],
    ["ArOpenItemListRead", "ArOpenItemListRead"],
    ["CustomerOutstandingRead", "CustomerOutstandingRead"],
    ["CustomerAdvancesReconciliationRead", "CustomerAdvancesReconciliationRead"],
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
      expect(Array.from(fields.keys()).sort()).toEqual(Object.keys(props).sort());
      for (const [key, prop] of Object.entries(props)) {
        if (isPropertyNullable(prop) && schemaName.endsWith("Read")) {
          expect(fields.get(key)?.nullable).toBe(true);
        }
      }
    }
  );
});
