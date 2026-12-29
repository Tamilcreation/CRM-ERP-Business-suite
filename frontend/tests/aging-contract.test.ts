import fs from "node:fs";
import path from "node:path";
import ts from "typescript";

interface OpenApiParam {
  name: string;
  in: string;
  schema?: {
    type?: string;
    enum?: string[];
    anyOf?: Array<{ type?: string; enum?: string[] }>;
  };
}

interface OpenApiSchemaProperty {
  type?: string;
  enum?: string[];
  items?: OpenApiSchemaProperty;
  anyOf?: Array<{ type?: string; $ref?: string; enum?: string[]; items?: OpenApiSchemaProperty }>;
}

interface OpenApiSchemaDef {
  properties?: Record<string, OpenApiSchemaProperty>;
  required?: string[];
  allOf?: Array<{ $ref?: string; properties?: Record<string, OpenApiSchemaProperty> }>;
}

interface OpenApiOperation {
  parameters?: OpenApiParam[];
}

interface OpenApiDocument {
  paths: Record<string, Record<string, OpenApiOperation>>;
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

function collectInterfaceFields(filePath: string): {
  interfaces: Map<string, Map<string, TsFieldInfo>>;
  unions: Map<string, string[]>;
} {
  const program = ts.createProgram([filePath], {
    target: ts.ScriptTarget.ES2022,
    module: ts.ModuleKind.ESNext,
    moduleResolution: ts.ModuleResolutionKind.Bundler,
    baseUrl: path.resolve(__dirname, ".."),
    paths: { "@/*": ["./*"] },
    strict: true,
  });
  const checker = program.getTypeChecker();
  const interfaces = new Map<string, Map<string, TsFieldInfo>>();
  const unions = new Map<string, string[]>();
  const sf = program.getSourceFile(filePath);
  if (!sf) throw new Error(`Cannot parse ${filePath}`);

  ts.forEachChild(sf, (node) => {
    if (ts.isInterfaceDeclaration(node)) {
      const fields = new Map<string, TsFieldInfo>();
      for (const member of node.members) {
        if (!ts.isPropertySignature(member) || !member.name) continue;
        const key = member.name.getText(sf);
        const typeText = member.type
          ? checker.typeToString(checker.getTypeFromTypeNode(member.type))
          : "unknown";
        fields.set(key, {
          optional: Boolean(member.questionToken),
          nullable: /\bnull\b/.test(typeText),
          typeText,
        });
      }
      interfaces.set(node.name.text, fields);
    } else if (ts.isTypeAliasDeclaration(node) && ts.isUnionTypeNode(node.type)) {
      const vals = node.type.types
        .map((t) =>
          ts.isLiteralTypeNode(t) && ts.isStringLiteral(t.literal) ? t.literal.text : null
        )
        .filter((v): v is string => v !== null);
      if (vals.length > 0) unions.set(node.name.text, vals);
    }
  });
  return { interfaces, unions };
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

function extractEnum(prop: OpenApiSchemaProperty): string[] | undefined {
  if (prop.enum) return prop.enum;
  const branch = prop.anyOf?.find((b) => b.enum);
  return branch?.enum;
}

describe("Aging 3D-3c OpenAPI <-> TypeScript AST contract", () => {
  const doc = loadOpenApiDoc();
  const { interfaces, unions } = collectInterfaceFields(
    path.resolve(__dirname, "../types/aging.ts")
  );

  const routes: Array<{ path: string; partyParam: string; hasPagination: boolean }> = [
    { path: "/api/v1/finance/reports/ar-aging", partyParam: "customer_id", hasPagination: true },
    {
      path: "/api/v1/finance/reports/ar-aging/details",
      partyParam: "customer_id",
      hasPagination: true,
    },
    {
      path: "/api/v1/finance/reports/ar-aging/export",
      partyParam: "customer_id",
      hasPagination: false,
    },
    { path: "/api/v1/finance/reports/ap-aging", partyParam: "supplier_id", hasPagination: true },
    {
      path: "/api/v1/finance/reports/ap-aging/details",
      partyParam: "supplier_id",
      hasPagination: true,
    },
    {
      path: "/api/v1/finance/reports/ap-aging/export",
      partyParam: "supplier_id",
      hasPagination: false,
    },
  ];

  test.each(routes)("endpoint %s exists with exact query parameters and bucket enum", (spec) => {
    const op = doc.paths[spec.path]?.get;
    expect(op).toBeDefined();
    const params = op?.parameters ?? [];
    const names = new Set(params.map((p) => p.name));
    expect(names.has("as_of_date")).toBe(true);
    expect(names.has(spec.partyParam)).toBe(true);
    expect(names.has("bucket")).toBe(true);
    expect(names.has("overdue_only")).toBe(true);
    expect(names.has("q")).toBe(true);
    expect(names.has("limit")).toBe(spec.hasPagination);
    expect(names.has("offset")).toBe(spec.hasPagination);

    const bucketParam = params.find((p) => p.name === "bucket");
    const bucketEnum = bucketParam?.schema?.anyOf?.find((b) => b.enum)?.enum;
    expect(bucketEnum?.slice().sort()).toEqual(unions.get("AgingBucket")?.slice().sort());
  });

  const schemaPairs: Array<[string, string]> = [
    ["AgingTotalsRead", "AgingTotalsRead"],
    ["AgingReconciliationBridgeRead", "AgingReconciliationBridgeRead"],
    ["AgingPartySummaryRead", "AgingPartySummaryRead"],
    ["AgingSummaryReportRead", "AgingSummaryReportRead"],
    ["AgingDocumentDetailRead", "AgingDocumentDetailRead"],
    ["AgingDetailReportRead", "AgingDetailReportRead"],
  ];

  test.each(schemaPairs)(
    "OpenAPI schema %s strictly matches TS interface %s (names, optionality, nullability, types, enums)",
    (schemaName, tsName) => {
      const schema = doc.components.schemas[schemaName];
      expect(schema).toBeDefined();
      const props: Record<string, OpenApiSchemaProperty> = { ...(schema?.properties ?? {}) };
      for (const part of schema?.allOf ?? []) {
        if (part.properties) Object.assign(props, part.properties);
      }
      const required = new Set(schema?.required ?? []);
      const fields = interfaces.get(tsName);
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

        const cleaned = tf.typeText.replace(/\s*\|\s*(null|undefined)/g, "").trim();
        const kind = openApiPrimitiveKind(prop);
        const enumVals = extractEnum(prop);
        if (enumVals) {
          const tsEnumVals = unions.get(cleaned);
          expect(tsEnumVals?.slice().sort()).toEqual(enumVals.slice().sort());
        } else if (kind === "string") {
          expect({ label: `${tsName}.${key}`, ok: cleaned === "string" || cleaned === "AgingDomain" || cleaned === "AgingBucket" }).toEqual({
            label: `${tsName}.${key}`,
            ok: true,
          });
        } else if (kind === "integer" || kind === "number") {
          expect({ label: `${tsName}.${key}`, ok: cleaned === "number" }).toEqual({
            label: `${tsName}.${key}`,
            ok: true,
          });
        } else if (kind === "boolean") {
          expect({ label: `${tsName}.${key}`, ok: cleaned === "boolean" }).toEqual({
            label: `${tsName}.${key}`,
            ok: true,
          });
        } else if (kind === "array") {
          expect({ label: `${tsName}.${key}`, ok: cleaned.endsWith("[]") }).toEqual({
            label: `${tsName}.${key}`,
            ok: true,
          });
        }
      }
    }
  );

  test("all endpoints in frontend/services/aging.ts exist in OpenAPI spec", () => {
    const svcPath = path.resolve(__dirname, "../services/aging.ts");
    const svcSrc = fs.readFileSync(svcPath, "utf-8");
    const matches = Array.from(
      svcSrc.matchAll(/`(\/finance\/reports\/(?:ar|ap)-aging(?:\/(?:details|export))?)\$\{qs\}`/g)
    ).map((m) => `/api/v1${m[1]}`);
    expect(matches.sort()).toEqual(routes.map((r) => r.path).sort());
    for (const fullPath of matches) {
      expect(doc.paths[fullPath]?.get).toBeDefined();
    }
  });
});
