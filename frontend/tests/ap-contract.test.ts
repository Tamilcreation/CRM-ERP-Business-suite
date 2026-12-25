import fs from "node:fs";
import path from "node:path";
import ts from "typescript";

interface OpenApiSchemaProperty {
  type?: string;
  anyOf?: Array<{ type?: string; $ref?: string; enum?: string[] }>;
  oneOf?: Array<{ type?: string; $ref?: string; enum?: string[] }>;
  enum?: string[];
  $ref?: string;
}

interface OpenApiSchemaDef {
  properties?: Record<string, OpenApiSchemaProperty>;
  required?: string[];
  enum?: string[];
}

interface OpenApiDocument {
  paths: Record<string, Record<string, unknown>>;
  components: {
    schemas: Record<string, OpenApiSchemaDef>;
  };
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
  const map = new Map<string, Map<string, TsFieldInfo>>();

  for (const filePath of files) {
    const sf = program.getSourceFile(filePath);
    if (!sf) throw new Error(`Cannot parse ${filePath}`);
    ts.forEachChild(sf, (node) => {
      if (ts.isInterfaceDeclaration(node)) {
        declarations.set(node.name.text, node);
      }
    });
  }

  const resolve = (name: string): Map<string, TsFieldInfo> => {
    const cached = map.get(name);
    if (cached) return cached;
    const decl = declarations.get(name);
    const fields = new Map<string, TsFieldInfo>();
    if (!decl) return fields;
    for (const hc of decl.heritageClauses ?? []) {
      if (hc.token !== ts.SyntaxKind.ExtendsKeyword) continue;
      for (const expr of hc.types) {
        const parentName = expr.expression.getText();
        for (const [k, v] of resolve(parentName)) {
          fields.set(k, v);
        }
      }
    }
    for (const member of decl.members) {
      if (!ts.isPropertySignature(member) || !member.name) continue;
      const propName = member.name.getText(decl.getSourceFile());
      const typeNode = member.type;
      const nullable = typeNode
        ? /\bnull\b/.test(checker.typeToString(checker.getTypeFromTypeNode(typeNode)))
        : false;
      fields.set(propName, {
        optional: Boolean(member.questionToken),
        nullable,
      });
    }
    map.set(name, fields);
    return fields;
  };

  for (const name of declarations.keys()) {
    resolve(name);
  }
  return map;
}

function extractServiceEndpoints(serviceFile: string): Array<{ method: string; apiPath: string }> {
  const sourceText = fs.readFileSync(serviceFile, "utf-8");
  const sf = ts.createSourceFile(serviceFile, sourceText, ts.ScriptTarget.ES2022, true);
  const endpoints: Array<{ method: string; apiPath: string }> = [];

  const visit = (node: ts.Node) => {
    if (
      ts.isCallExpression(node) &&
      ts.isIdentifier(node.expression) &&
      node.expression.text === "apiRequest" &&
      node.arguments.length >= 1
    ) {
      const pathArg = node.arguments[0];
      if (!pathArg) return;
      let rawPath = pathArg.getText(sf).replace(/^[`'"]|[`'"]$/g, "");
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

function isOpenApiNullable(prop: OpenApiSchemaProperty): boolean {
  if (prop.type === "null") return true;
  if (prop.anyOf?.some((x) => x.type === "null")) return true;
  if (prop.oneOf?.some((x) => x.type === "null")) return true;
  return false;
}

describe("AP 3D-2b OpenAPI <-> TypeScript AST contract", () => {
  const doc = loadOpenApiDoc();
  const typesPath = path.resolve(__dirname, "../types/ap.ts");
  const servicePath = path.resolve(__dirname, "../services/ap.ts");
  const interfaces = collectInterfaceFields([typesPath]);

  const paramRename: Record<string, string> = {
    billId: "bill_id",
    grnId: "grn_id",
    noteId: "note_id",
    supplierId: "supplier_id",
  };

  it("verifies all 22 endpoint paths and HTTP methods in services/ap.ts exist in openapi.json", () => {
    const called = extractServiceEndpoints(servicePath);
    expect(called.length).toBe(22);

    for (const { method, apiPath } of called) {
      let normalized = apiPath;
      for (const [camel, snake] of Object.entries(paramRename)) {
        normalized = normalized.replace(`{${camel}}`, `{${snake}}`);
      }
      const entry = doc.paths[normalized];
      expect(entry).toBeDefined();
      expect(entry?.[method]).toBeDefined();
    }
  });

  const schemaMappings: Array<{
    tsName: string;
    openApiName: string;
    isRequest?: boolean;
  }> = [
    { tsName: "ApBillLineInputPayload", openApiName: "ApBillLineInput", isRequest: true },
    { tsName: "ApBillCreatePayload", openApiName: "ApBillCreate", isRequest: true },
    { tsName: "ApBillUpdatePayload", openApiName: "ApBillUpdate", isRequest: true },
    { tsName: "ApBillFromGrnPayload", openApiName: "ApBillFromGrnRequest", isRequest: true },
    { tsName: "ApMatchOverridePayload", openApiName: "ApMatchOverrideRequest", isRequest: true },
    { tsName: "ApPostPayload", openApiName: "ApPostRequest", isRequest: true },
    { tsName: "ApVoidPayload", openApiName: "ApVoidRequest", isRequest: true },
    { tsName: "ApBillLineRead", openApiName: "ApBillLineRead" },
    { tsName: "ApBillRead", openApiName: "ApBillRead" },
    { tsName: "ApBillDetailRead", openApiName: "ApBillDetailRead" },
    { tsName: "ApBillLineMatchDetailRead", openApiName: "ApBillLineMatchDetailRead" },
    { tsName: "ApBillMatchDetailsRead", openApiName: "ApBillMatchDetailsRead" },
    { tsName: "ApNoteLineInputPayload", openApiName: "ApNoteLineInput", isRequest: true },
    { tsName: "ApNoteCreatePayload", openApiName: "ApNoteCreate", isRequest: true },
    { tsName: "ApNoteUpdatePayload", openApiName: "ApNoteUpdate", isRequest: true },
    { tsName: "ApNoteLineRead", openApiName: "ApNoteLineRead" },
    { tsName: "ApNoteRead", openApiName: "ApNoteRead" },
    { tsName: "ApNoteDetailRead", openApiName: "ApNoteDetailRead" },
    { tsName: "ApControlReconciliationRead", openApiName: "ApControlReconciliationRead" },
    { tsName: "GrniControlReconciliationRead", openApiName: "GrniControlReconciliationRead" },
    { tsName: "SupplierOutstandingRead", openApiName: "SupplierOutstandingRead" },
  ];

  it.each(schemaMappings)(
    "verifies $tsName matches OpenAPI schema $openApiName",
    ({ tsName, openApiName, isRequest }) => {
      const schema = doc.components.schemas[openApiName];
      expect(schema).toBeDefined();
      const props = schema!.properties ?? {};
      const required = new Set(schema!.required ?? []);
      const tsFields = interfaces.get(tsName);
      expect(tsFields).toBeDefined();

      expect(Array.from(tsFields!.keys()).sort()).toEqual(Object.keys(props).sort());
      for (const [propName, propDef] of Object.entries(props)) {
        const tf = tsFields!.get(propName);
        expect(tf).toBeDefined();
        const apiNull = isOpenApiNullable(propDef);
        if (isRequest) {
          expect(tf!.optional).toBe(!required.has(propName));
          expect(tf!.nullable).toBe(apiNull);
        } else {
          expect(tf!.optional).toBe(false);
          expect(tf!.nullable).toBe(apiNull);
        }
      }
    }
  );

  it("verifies ApNoteReasonCode enum matches backend OpenAPI", () => {
    const schema = doc.components.schemas["ApNoteReasonCode"];
    expect(schema?.enum?.sort()).toEqual([
      "additional_charge",
      "other",
      "price_correction",
      "purchase_return",
      "short_supply",
      "tax_correction",
    ]);
  });

  it("verifies bill and note list/export filter query parameters exist in OpenAPI", () => {
    const billListParams = (
      doc.paths["/api/v1/finance/bills"]?.get as { parameters?: Array<{ name: string }> }
    )?.parameters?.map((p) => p.name);
    expect(billListParams).toEqual(
      expect.arrayContaining([
        "status",
        "supplier_id",
        "purchase_order_id",
        "goods_receipt_id",
        "q",
        "limit",
        "offset",
      ])
    );
    const billExportParams = (
      doc.paths["/api/v1/finance/bills/export"]?.get as { parameters?: Array<{ name: string }> }
    )?.parameters?.map((p) => p.name);
    expect(billExportParams).toEqual(
      expect.arrayContaining(["status", "supplier_id", "purchase_order_id", "goods_receipt_id", "q"])
    );
    const noteListParams = (
      doc.paths["/api/v1/finance/ap-notes"]?.get as { parameters?: Array<{ name: string }> }
    )?.parameters?.map((p) => p.name);
    expect(noteListParams).toEqual(
      expect.arrayContaining(["note_type", "status", "original_bill_id", "q", "limit", "offset"])
    );
    const noteExportParams = (
      doc.paths["/api/v1/finance/ap-notes/export"]?.get as { parameters?: Array<{ name: string }> }
    )?.parameters?.map((p) => p.name);
    expect(noteExportParams).toEqual(
      expect.arrayContaining(["note_type", "status", "original_bill_id", "q"])
    );
  });
});
