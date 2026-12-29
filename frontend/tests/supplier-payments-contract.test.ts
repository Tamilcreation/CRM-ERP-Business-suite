import fs from "node:fs";
import path from "node:path";
import ts from "typescript";

interface OpenApiSchemaProperty {
  type?: string;
  items?: OpenApiSchemaProperty;
  anyOf?: Array<{ type?: string; $ref?: string; items?: OpenApiSchemaProperty }>;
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
  typeText: string;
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
    baseUrl: path.resolve(__dirname, ".."),
    paths: { "@/*": ["./*"] },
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
      const typeText = member.type
        ? checker.typeToString(checker.getTypeFromTypeNode(member.type))
        : "unknown";
      const nullable = /\bnull\b/.test(typeText);
      fields.set(key, {
        optional: Boolean(member.questionToken),
        nullable,
        typeText,
      });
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
  if (prop.anyOf) return prop.anyOf.some((branch) => branch.type === "null");
  return false;
}

function openApiPrimitiveKind(prop: OpenApiSchemaProperty): string {
  const nonNull =
    prop.anyOf?.filter((b) => b.type !== "null") ?? (prop.type ? [{ type: prop.type }] : []);
  if (nonNull.length === 1 && nonNull[0]?.type) return nonNull[0].type;
  return "complex";
}

function assertTsMatchesOpenApiType(tsType: string, prop: OpenApiSchemaProperty, label: string) {
  const kind = openApiPrimitiveKind(prop);
  const cleaned = tsType.replace(/\s*\|\s*(null|undefined)/g, "").trim();
  if (kind === "string") {
    expect({
      label,
      ok:
        cleaned === "string" ||
        cleaned === "PaymentMethod" ||
        cleaned === "PaymentStatus" ||
        cleaned.includes('"'),
    }).toEqual({
      label,
      ok: true,
    });
  } else if (kind === "integer" || kind === "number") {
    expect({ label, ok: cleaned === "number" }).toEqual({ label, ok: true });
  } else if (kind === "boolean") {
    expect({ label, ok: cleaned === "boolean" }).toEqual({ label, ok: true });
  } else if (kind === "array") {
    expect({
      label,
      ok: cleaned.endsWith("[]") || cleaned.startsWith("Array<") || cleaned.startsWith("Record"),
    }).toEqual({ label, ok: true });
  }
}

describe("Supplier Payments 3D-3b OpenAPI <-> TypeScript AST contract", () => {
  const doc = loadOpenApiDoc();
  const tsFields = collectInterfaceFields([
    path.resolve(__dirname, "../types/payments.ts"),
    path.resolve(__dirname, "../types/supplier-payments.ts"),
  ]);
  const endpoints = extractServiceEndpoints(
    path.resolve(__dirname, "../services/supplier-payments.ts")
  );

  test("services/supplier-payments.ts calls all 16 3D-3b endpoints matching docs/api/openapi.json", () => {
    expect(endpoints).toHaveLength(16);
    for (const { method, apiPath } of endpoints) {
      expect(doc.paths[apiPath]).toBeDefined();
      expect(doc.paths[apiPath]?.[method]).toBeDefined();
    }
    // Verify deferred 3D-3c / 3D-3d routes remain absent
    expect(Object.keys(doc.paths).some((p) => p.includes("bank-reconciliation"))).toBe(false);
    expect(Object.keys(doc.paths).some((p) => p.includes("/aging"))).toBe(false);
  });

  const schemaPairs: Array<[string, string]> = [
    ["SupplierPaymentsSettingsRead", "SupplierPaymentsSettingsRead"],
    ["SupplierPaymentsActivateRequest", "SupplierPaymentsActivatePayload"],
    ["SupplierPaymentAllocationInput", "SupplierPaymentAllocationInputPayload"],
    ["SupplierPaymentCreateRequest", "SupplierPaymentCreatePayload"],
    ["SupplierPaymentUpdateRequest", "SupplierPaymentUpdatePayload"],
    ["SupplierPaymentVersionActionRequest", "SupplierPaymentVersionActionPayload"],
    ["SupplierPaymentRejectRequest", "SupplierPaymentRejectPayload"],
    ["SupplierPaymentPostRequest", "SupplierPaymentPostPayload"],
    ["SupplierPaymentAllocateRequest", "SupplierPaymentAllocatePayload"],
    ["SupplierPaymentUnapplyRequest", "SupplierPaymentUnapplyPayload"],
    ["SupplierPaymentReverseRequest", "SupplierPaymentReversePayload"],
    ["SupplierPaymentEventRead", "SupplierPaymentEventRead"],
    ["SupplierPaymentAllocationRead", "SupplierPaymentAllocationRead"],
    ["SupplierPaymentRead", "SupplierPaymentRead"],
    ["SupplierPaymentDetailRead", "SupplierPaymentDetailRead"],
    ["SupplierPaymentListRead", "SupplierPaymentListRead"],
    ["ApOpenItemRead", "ApOpenItemRead"],
    ["ApOpenItemListRead", "ApOpenItemListRead"],
    ["SupplierAdvancesReconciliationRead", "SupplierAdvancesReconciliationRead"],
  ];

  test.each(schemaPairs)(
    "OpenAPI schema %s strictly matches TS interface %s (names, optionality, nullability, types)",
    (schemaName, tsName) => {
      const schema = doc.components.schemas[schemaName];
      expect(schema).toBeDefined();
      const props: Record<string, OpenApiSchemaProperty> = { ...(schema?.properties ?? {}) };
      for (const part of schema?.allOf ?? []) {
        if (part.properties) Object.assign(props, part.properties);
      }
      const required = new Set(schema?.required ?? []);
      const fields = tsFields.get(tsName);
      expect(fields).toBeDefined();
      if (!fields) return;

      expect(Array.from(fields.keys()).sort()).toEqual(Object.keys(props).sort());
      for (const [key, prop] of Object.entries(props)) {
        const tf = fields.get(key);
        expect(tf).toBeDefined();
        if (!tf) continue;
        expect({ field: `${tsName}.${key}`, optional: tf.optional }).toEqual({
          field: `${tsName}.${key}`,
          optional: !required.has(key),
        });
        expect({ field: `${tsName}.${key}`, nullable: tf.nullable }).toEqual({
          field: `${tsName}.${key}`,
          nullable: isPropertyNullable(prop),
        });
        assertTsMatchesOpenApiType(tf.typeText, prop, `${tsName}.${key}`);
      }
    }
  );
});
