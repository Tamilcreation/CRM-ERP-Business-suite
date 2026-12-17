import fs from "node:fs";
import path from "node:path";
import ts from "typescript";

interface OpenApiSchemaProperty {
  type?: string;
  anyOf?: Array<{ type?: string; $ref?: string }>;
  oneOf?: Array<{ type?: string; $ref?: string }>;
  items?: { $ref?: string; type?: string };
  $ref?: string;
  additionalProperties?: boolean | object;
}

interface OpenApiSchemaDef {
  type?: string;
  properties?: Record<string, OpenApiSchemaProperty>;
  required?: string[];
  allOf?: Array<{ $ref?: string; properties?: Record<string, OpenApiSchemaProperty> }>;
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
  typeText: string;
}

function loadOpenApiDoc(): OpenApiDocument {
  const openapiPath = path.resolve(__dirname, "../../docs/api/openapi.json");
  const raw = fs.readFileSync(openapiPath, "utf-8");
  return JSON.parse(raw) as OpenApiDocument;
}

function collectInterfaceFields(
  files: string[]
): Map<string, Map<string, TsFieldInfo>> {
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
    if (!sf) {
      throw new Error(`Unable to parse TypeScript file: ${filePath}`);
    }
    ts.forEachChild(sf, (node) => {
      if (ts.isInterfaceDeclaration(node)) {
        declarations.set(node.name.text, node);
      }
    });
  }

  const resolved = new Map<string, Map<string, TsFieldInfo>>();

  const resolveInterface = (ifaceName: string): Map<string, TsFieldInfo> => {
    const cached = resolved.get(ifaceName);
    if (cached) return cached;

    const decl = declarations.get(ifaceName);
    if (!decl) {
      throw new Error(`Missing TypeScript interface declaration: ${ifaceName}`);
    }
    const fields = new Map<string, TsFieldInfo>();

    if (decl.heritageClauses) {
      for (const clause of decl.heritageClauses) {
        for (const expr of clause.types) {
          const baseName = expr.expression.getText();
          if (declarations.has(baseName)) {
            for (const [k, v] of resolveInterface(baseName)) {
              fields.set(k, v);
            }
          }
        }
      }
    }

    for (const member of decl.members) {
      if (!ts.isPropertySignature(member) || !member.name || !member.type) {
        continue;
      }
      const fieldName = member.name.getText().replace(/['"]/g, "");
      const optional = Boolean(member.questionToken);
      const typeNode = member.type;
      const typeText = typeNode.getText();
      const tsType = checker.getTypeFromTypeNode(typeNode);
      const nullable =
        Boolean(tsType.flags & ts.TypeFlags.Null) ||
        (tsType.isUnion() &&
          tsType.types.some((t) => Boolean(t.flags & ts.TypeFlags.Null))) ||
        /\bnull\b/.test(typeText);

      fields.set(fieldName, { optional, nullable, typeText });
    }

    resolved.set(ifaceName, fields);
    return fields;
  };

  for (const name of declarations.keys()) {
    resolveInterface(name);
  }
  return resolved;
}

function resolveOpenApiObjectSchema(
  schemaName: string,
  doc: OpenApiDocument
): {
  properties: Record<string, OpenApiSchemaProperty>;
  required: Set<string>;
} {
  const schema = doc.components.schemas[schemaName];
  if (!schema) {
    throw new Error(`Missing OpenAPI schema: ${schemaName}`);
  }
  const properties: Record<string, OpenApiSchemaProperty> = {
    ...(schema.properties ?? {}),
  };
  const required = new Set<string>(schema.required ?? []);
  if (schema.allOf) {
    for (const entry of schema.allOf) {
      if (entry.$ref) {
        const refName = entry.$ref.split("/").pop() ?? "";
        const sub = resolveOpenApiObjectSchema(refName, doc);
        Object.assign(properties, sub.properties);
        for (const r of sub.required) required.add(r);
      }
      if (entry.properties) {
        Object.assign(properties, entry.properties);
      }
    }
  }
  return { properties, required };
}

function isOpenApiNullable(prop: OpenApiSchemaProperty): boolean {
  if (prop.type === "null") return true;
  if (prop.anyOf?.some((opt) => opt.type === "null")) return true;
  if (prop.oneOf?.some((opt) => opt.type === "null")) return true;
  return false;
}

function extractServiceEndpoints(serviceFile: string): Array<{
  method: string;
  apiPath: string;
}> {
  const sourceText = fs.readFileSync(serviceFile, "utf-8");
  const sf = ts.createSourceFile(
    serviceFile,
    sourceText,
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

describe("Procurement 3B OpenAPI <-> TypeScript AST contract", () => {
  const openapiDoc = loadOpenApiDoc();
  const typesProcurementPath = path.resolve(
    __dirname,
    "../types/procurement.ts"
  );
  const typesApiPath = path.resolve(__dirname, "../types/api.ts");
  const servicesProcurementPath = path.resolve(
    __dirname,
    "../services/procurement.ts"
  );

  const interfaceFields = collectInterfaceFields([
    typesProcurementPath,
    typesApiPath,
  ]);

  const paramRenameMap: Record<string, string> = {
    supplierId: "supplier_id",
    prId: "pr_id",
    poId: "po_id",
    grnId: "grn_id",
  };

  it("verifies every endpoint path and HTTP method in services/procurement.ts exists in openapi.json", () => {
    const called = extractServiceEndpoints(servicesProcurementPath);
    expect(called.length).toBe(33);

    for (const { method, apiPath } of called) {
      let normalized = apiPath;
      for (const [camel, snake] of Object.entries(paramRenameMap)) {
        normalized = normalized.replace(`{${camel}}`, `{${snake}}`);
      }
      const pathEntry = openapiDoc.paths[normalized];
      expect(pathEntry).toBeDefined();
      expect(pathEntry?.[method]).toBeDefined();
    }
  });

  const schemaMappings: Array<{
    tsName: string;
    openApiName: string;
    isRequest?: boolean;
  }> = [
    { tsName: "OrganizationSetting", openApiName: "OrganizationSettingRead" },
    {
      tsName: "OrganizationSettingUpdatePayload",
      openApiName: "OrganizationSettingUpdate",
      isRequest: true,
    },
    { tsName: "SupplierRead", openApiName: "SupplierRead" },
    {
      tsName: "SupplierCreatePayload",
      openApiName: "SupplierCreate",
      isRequest: true,
    },
    {
      tsName: "SupplierUpdatePayload",
      openApiName: "SupplierUpdate",
      isRequest: true,
    },
    {
      tsName: "PurchaseRequisitionLineInput",
      openApiName: "PurchaseRequisitionLineInput",
      isRequest: true,
    },
    {
      tsName: "PurchaseRequisitionCreatePayload",
      openApiName: "PurchaseRequisitionCreate",
      isRequest: true,
    },
    {
      tsName: "PurchaseRequisitionUpdatePayload",
      openApiName: "PurchaseRequisitionUpdate",
      isRequest: true,
    },
    {
      tsName: "ProcurementVersionActionPayload",
      openApiName: "ProcurementVersionActionRequest",
      isRequest: true,
    },
    {
      tsName: "PurchaseRequisitionRejectPayload",
      openApiName: "PurchaseRequisitionRejectRequest",
      isRequest: true,
    },
    {
      tsName: "PurchaseRequisitionConvertPayload",
      openApiName: "PurchaseRequisitionConvertRequest",
      isRequest: true,
    },
    {
      tsName: "PurchaseRequisitionLineRead",
      openApiName: "PurchaseRequisitionLineRead",
    },
    {
      tsName: "PurchaseRequisitionRead",
      openApiName: "PurchaseRequisitionRead",
    },
    {
      tsName: "PurchaseRequisitionDetailRead",
      openApiName: "PurchaseRequisitionDetailRead",
    },
    {
      tsName: "PurchaseOrderLineInput",
      openApiName: "PurchaseOrderLineInput",
      isRequest: true,
    },
    {
      tsName: "PurchaseOrderCreatePayload",
      openApiName: "PurchaseOrderCreate",
      isRequest: true,
    },
    {
      tsName: "PurchaseOrderUpdatePayload",
      openApiName: "PurchaseOrderUpdate",
      isRequest: true,
    },
    {
      tsName: "PurchaseOrderReasonActionPayload",
      openApiName: "PurchaseOrderReasonActionRequest",
      isRequest: true,
    },
    { tsName: "PurchaseOrderLineRead", openApiName: "PurchaseOrderLineRead" },
    { tsName: "PurchaseOrderRead", openApiName: "PurchaseOrderRead" },
    {
      tsName: "PurchaseOrderDetailRead",
      openApiName: "PurchaseOrderDetailRead",
    },
    {
      tsName: "GoodsReceiptLineInput",
      openApiName: "GoodsReceiptLineInput",
      isRequest: true,
    },
    {
      tsName: "GoodsReceiptCreatePayload",
      openApiName: "GoodsReceiptCreate",
      isRequest: true,
    },
    {
      tsName: "GoodsReceiptUpdatePayload",
      openApiName: "GoodsReceiptUpdate",
      isRequest: true,
    },
    {
      tsName: "GoodsReceiptReversalLineInput",
      openApiName: "GoodsReceiptReversalLineInput",
      isRequest: true,
    },
    {
      tsName: "GoodsReceiptReversePayload",
      openApiName: "GoodsReceiptReverseRequest",
      isRequest: true,
    },
    { tsName: "GoodsReceiptLineRead", openApiName: "GoodsReceiptLineRead" },
    {
      tsName: "GoodsReceiptReversalLineRead",
      openApiName: "GoodsReceiptReversalLineRead",
    },
    {
      tsName: "GoodsReceiptReversalRead",
      openApiName: "GoodsReceiptReversalRead",
    },
    { tsName: "GoodsReceiptRead", openApiName: "GoodsReceiptRead" },
    { tsName: "GoodsReceiptDetailRead", openApiName: "GoodsReceiptDetailRead" },
  ];

  it.each(schemaMappings)(
    "verifies $tsName matches OpenAPI schema $openApiName (fields, optionality, nullability)",
    ({ tsName, openApiName, isRequest }) => {
      const tsFields = interfaceFields.get(tsName);
      expect(tsFields).toBeDefined();
      const { properties, required } = resolveOpenApiObjectSchema(
        openApiName,
        openapiDoc
      );

      expect(Array.from(tsFields!.keys()).sort()).toEqual(
        Object.keys(properties).sort()
      );

      for (const [propName, propSchema] of Object.entries(properties)) {
        const tsField = tsFields!.get(propName);
        expect(tsField).toBeDefined();
        const apiNullable = isOpenApiNullable(propSchema);

        if (isRequest) {
          const isApiRequired = required.has(propName);
          if (isApiRequired) {
            expect(tsField!.optional).toBe(false);
          } else {
            expect(tsField!.optional).toBe(true);
          }
          expect(tsField!.nullable).toBe(apiNullable);
        } else {
          expect(tsField!.optional).toBe(false);
          expect(tsField!.nullable).toBe(apiNullable);
        }
      }
    }
  );
});
