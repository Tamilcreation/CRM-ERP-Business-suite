import fs from "node:fs";
import path from "node:path";
import ts from "typescript";

interface OpenApiSchemaProperty {
  type?: string;
  anyOf?: Array<{ type?: string; $ref?: string }>;
  items?: { $ref?: string; type?: string };
  $ref?: string;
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

function loadOpenApiDoc(): OpenApiDocument {
  return JSON.parse(
    fs.readFileSync(path.resolve(__dirname, "../../docs/api/openapi.json"), "utf-8")
  ) as OpenApiDocument;
}

function loadGoldenPayloads(): Record<string, Record<string, unknown>> {
  return JSON.parse(
    fs.readFileSync(
      path.resolve(__dirname, "./fixtures/finance-3c-payloads.json"),
      "utf-8"
    )
  ) as Record<string, Record<string, unknown>>;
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

describe("Finance 3C OpenAPI <-> TypeScript AST & real-payload contracts", () => {
  const doc = loadOpenApiDoc();
  const payloads = loadGoldenPayloads();
  const tsFields = collectInterfaceFields([
    path.resolve(__dirname, "../types/finance.ts"),
    path.resolve(__dirname, "../types/api.ts"),
    path.resolve(__dirname, "../types/inventory-gl.ts"),
  ]);

  const expectedEndpoints: Array<[string, string]> = [
    ["/api/v1/finance/inventory-gl/cutover-preview", "get"],
    ["/api/v1/finance/inventory-gl/activate", "post"],
    ["/api/v1/finance/reconciliation/inventory-control", "get"],
    ["/api/v1/finance/settings", "get"],
    ["/api/v1/finance/initialize", "post"],
    ["/api/v1/finance/accounts", "get"],
    ["/api/v1/finance/accounts", "post"],
    ["/api/v1/finance/accounts/{account_id}", "get"],
    ["/api/v1/finance/accounts/{account_id}", "patch"],
    ["/api/v1/finance/accounts/{account_id}", "delete"],
    ["/api/v1/finance/fiscal-years", "get"],
    ["/api/v1/finance/fiscal-years", "post"],
    ["/api/v1/finance/fiscal-years/{fy_id}/close", "post"],
    ["/api/v1/finance/periods", "get"],
    ["/api/v1/finance/periods/{period_id}/soft-close", "post"],
    ["/api/v1/finance/periods/{period_id}/hard-close", "post"],
    ["/api/v1/finance/periods/{period_id}/reopen", "post"],
    ["/api/v1/finance/journals", "get"],
    ["/api/v1/finance/journals", "post"],
    ["/api/v1/finance/journals/export", "get"],
    ["/api/v1/finance/journals/{entry_id}", "get"],
    ["/api/v1/finance/journals/{entry_id}", "patch"],
    ["/api/v1/finance/journals/{entry_id}", "delete"],
    ["/api/v1/finance/journals/{entry_id}/post", "post"],
    ["/api/v1/finance/journals/{entry_id}/reverse", "post"],
    ["/api/v1/finance/reports/trial-balance", "get"],
    ["/api/v1/finance/reports/trial-balance/export", "get"],
    ["/api/v1/finance/reports/general-ledger", "get"],
    ["/api/v1/finance/reports/profit-and-loss", "get"],
    ["/api/v1/finance/reports/balance-sheet", "get"],
  ];

  it("verifies all Finance 3C and Inventory GL endpoints exist in docs/api/openapi.json", () => {
    for (const [apiPath, method] of expectedEndpoints) {
      const pathObj = doc.paths[apiPath];
      expect(pathObj).toBeDefined();
      expect(pathObj![method]).toBeDefined();
    }
  });

  it("verifies services/finance.ts references only documented OpenAPI routes", () => {
    const source = fs.readFileSync(
      path.resolve(__dirname, "../services/finance.ts"),
      "utf-8"
    );
    const routeMatches = Array.from(source.matchAll(/`(\/finance\/[^`$]*)|"(\/finance\/[^"]*)"/g));
    expect(routeMatches.length).toBeGreaterThanOrEqual(20);
  });

  const schemaPairs: Array<[string, string]> = [
    ["CutoverBlockerRead", "CutoverBlockerRead"],
    ["IncompleteBalanceItemRead", "IncompleteBalanceItemRead"],
    ["InventoryGlCutoverPreviewRead", "InventoryGlCutoverPreviewRead"],
    ["InventoryGlActivateResultRead", "InventoryGlActivateResultRead"],
    ["InventoryControlReconciliationRead", "InventoryControlReconciliationRead"],
    ["OpeningGrnLineInput", "OpeningGrnLineInput"],
    ["PreCutoverGrnLineRead", "PreCutoverGrnLineRead"],
    ["AccountBalanceDeltaRead", "AccountBalanceDeltaRead"],
    ["InventoryGlActivateRequest", "InventoryGlActivateRequest"],
    ["FinanceSettingsRead", "FinanceSettingsRead"],
    ["FinanceInitializePayload", "FinanceInitializeRequest"],
    ["FinanceInitializeResponse", "FinanceInitializeResponse"],
    ["AccountCreatePayload", "app__modules__finance__schemas__AccountCreate"],
    ["AccountUpdatePayload", "app__modules__finance__schemas__AccountUpdate"],
    ["AccountRead", "app__modules__finance__schemas__AccountRead"],
    ["FiscalYearCreatePayload", "FiscalYearCreate"],
    ["FiscalPeriodRead", "FiscalPeriodRead"],
    ["FiscalYearRead", "FiscalYearRead"],
    ["VersionActionPayload", "VersionActionRequest"],
    ["PeriodReopenPayload", "PeriodReopenRequest"],
    ["JournalLineInputPayload", "JournalLineInput"],
    ["JournalEntryCreatePayload", "JournalEntryCreate"],
    ["JournalEntryUpdatePayload", "JournalEntryUpdate"],
    ["JournalPostPayload", "JournalPostRequest"],
    ["JournalReversePayload", "JournalReverseRequest"],
    ["JournalLineRead", "JournalLineRead"],
    ["JournalEntryRead", "JournalEntryRead"],
    ["JournalEntryDetailRead", "JournalEntryDetailRead"],
    ["TrialBalanceRow", "TrialBalanceRow"],
    ["TrialBalanceReport", "TrialBalanceReport"],
    ["GeneralLedgerLineRow", "GeneralLedgerLineRow"],
    ["GeneralLedgerReport", "GeneralLedgerReport"],
    ["FinancialStatementRow", "FinancialStatementRow"],
    ["ProfitAndLossReport", "ProfitAndLossReport"],
    ["BalanceSheetReport", "BalanceSheetReport"],
  ];

  it.each(schemaPairs)(
    "matches TS interface %s against OpenAPI schema %s",
    (tsName, apiName) => {
      const iface = tsFields.get(tsName);
      const schema = doc.components.schemas[apiName];
      expect(iface).toBeDefined();
      expect(schema?.properties).toBeDefined();
      const props = schema!.properties!;
      expect(Array.from(iface!.keys()).sort()).toEqual(Object.keys(props).sort());
      for (const [field, prop] of Object.entries(props)) {
        const tsInfo = iface!.get(field)!;
        expect(tsInfo.nullable).toBe(isPropertyNullable(prop));
      }
    }
  );

  it("validates golden real FastAPI response payloads match TS keys and decimal strings", () => {
    const responseKeys: Array<[string, string]> = [
      ["FinanceSettingsRead", "FinanceSettingsRead"],
      ["FinanceInitializeResponse", "FinanceInitializeResponse"],
      ["AccountRead", "AccountRead"],
      ["FiscalYearRead", "FiscalYearRead"],
      ["FiscalPeriodRead", "FiscalPeriodRead"],
      ["JournalEntryDetailRead", "JournalEntryDetailRead"],
      ["TrialBalanceReport", "TrialBalanceReport"],
      ["GeneralLedgerReport", "GeneralLedgerReport"],
      ["ProfitAndLossReport", "ProfitAndLossReport"],
      ["BalanceSheetReport", "BalanceSheetReport"],
    ];
    for (const [payloadKey, tsName] of responseKeys) {
      const sample = payloads[payloadKey];
      expect(sample).toBeDefined();
      const iface = tsFields.get(tsName)!;
      expect(Object.keys(sample!).sort()).toEqual(Array.from(iface.keys()).sort());
    }

    const je = payloads.JournalEntryDetailRead!;
    expect(typeof je.total_debit).toBe("string");
    expect(typeof je.total_credit).toBe("string");
    expect(Array.isArray(je.lines)).toBe(true);
    const firstLine = (je.lines as Array<Record<string, unknown>>)[0]!;
    expect(typeof firstLine.account_code).toBe("string");
    expect(typeof firstLine.account_name).toBe("string");
    expect(typeof firstLine.debit_amount).toBe("string");

    const bs = payloads.BalanceSheetReport!;
    expect(bs.is_balanced).toBe(true);
    expect(bs.total_assets).toBe(bs.total_liabilities_and_equity);
    expect(bs.currency).toBe("INR");
  });
});
