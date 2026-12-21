"use client";

import { AlertTriangle, ShieldAlert } from "lucide-react";
import { useState, type FormEvent } from "react";

import {
  checkGstinHint,
  INDIAN_GST_STATES,
} from "@/components/finance/ar-helpers";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { ApiClientError } from "@/services/api-client";
import { toast } from "@/stores/toast-store";
import type {
  OrganizationSetting,
  OrganizationSettingUpdatePayload,
} from "@/types/api";
import type { EinvoiceApplicability, InvoiceRoundingMode } from "@/types/ar";

export interface TaxGstPolicyCardProps {
  settings: OrganizationSetting;
  saving: boolean;
  onUpdate: (payload: OrganizationSettingUpdatePayload) => Promise<unknown>;
}

export function TaxGstPolicyCard({
  settings,
  saving,
  onUpdate,
}: TaxGstPolicyCardProps) {
  const [gstRegistered, setGstRegistered] = useState(settings.gst_registered);
  const [isComposition, setIsComposition] = useState(
    settings.is_composition_scheme
  );
  const [gstStateCode, setGstStateCode] = useState(
    settings.gst_state_code ?? ""
  );
  const [gstin, setGstin] = useState(settings.gstin ?? "");
  const [turnoverOver5Cr, setTurnoverOver5Cr] = useState(
    settings.annual_turnover_over_5cr
  );
  const [einvoiceApplicability, setEinvoiceApplicability] =
    useState<EinvoiceApplicability>(
      (settings.einvoice_applicability as EinvoiceApplicability) || "unknown"
    );
  const [roundingMode, setRoundingMode] = useState<InvoiceRoundingMode>(
    (settings.invoice_rounding_mode as InvoiceRoundingMode) || "none"
  );
  const [taxInclusiveDefault, setTaxInclusiveDefault] = useState(
    settings.tax_inclusive_pricing_default
  );
  const [seriesPrefix, setSeriesPrefix] = useState(
    settings.default_invoice_series_prefix || "INV"
  );
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [confirmSelfIssueOpen, setConfirmSelfIssueOpen] = useState(false);

  const gstinCheck = checkGstinHint(gstin, gstStateCode || null);

  async function handleSavePolicy(e: FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    if (gstin.trim() && !gstinCheck.valid) {
      setErrorMsg(gstinCheck.hint ?? "Invalid GSTIN.");
      return;
    }
    try {
      await onUpdate({
        gst_registered: gstRegistered,
        is_composition_scheme: isComposition,
        gst_state_code: gstStateCode.trim() || null,
        gstin: gstin.trim().toUpperCase() || null,
        annual_turnover_over_5cr: turnoverOver5Cr,
        einvoice_applicability: einvoiceApplicability,
        invoice_rounding_mode: roundingMode,
        tax_inclusive_pricing_default: taxInclusiveDefault,
        default_invoice_series_prefix: seriesPrefix.trim().toUpperCase() || "INV",
      });
      toast({ title: "Tax & GST policy saved.", variant: "success" });
    } catch (err) {
      setErrorMsg(
        err instanceof ApiClientError
          ? err.message
          : "Failed to save Tax & GST policy."
      );
    }
  }

  async function handleToggleSelfIssue(nextValue: boolean) {
    setErrorMsg(null);
    try {
      await onUpdate({ allow_self_issue_invoice: nextValue });
      setConfirmSelfIssueOpen(false);
      toast({
        title: nextValue
          ? "Enabled AR invoice self-issuance."
          : "Enforced segregation of duties for AR invoice issuance.",
        variant: "success",
      });
    } catch (err) {
      setConfirmSelfIssueOpen(false);
      setErrorMsg(
        err instanceof ApiClientError
          ? err.message
          : "Failed to update AR self-issue policy."
      );
    }
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle>Tax &amp; GST Policy</CardTitle>
            <CardDescription>
              GSTIN, home state code, e-invoicing attestation, CGST Section 170
              rounding mode, series prefix, and AR invoice issuance SoD.
            </CardDescription>
          </div>
          <Badge
            variant={settings.allow_self_issue_invoice ? "warning" : "success"}
          >
            {settings.allow_self_issue_invoice
              ? "Self-issue allowed"
              : "AR SoD enforced"}
          </Badge>
        </div>
      </CardHeader>
      <CardContent className="space-y-5">
        <div
          role="note"
          className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-subtle px-4 py-3 text-xs text-warning-subtle-foreground"
        >
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <p>
            <strong>Audit &amp; compliance notice:</strong> Changes to{" "}
            <code>einvoice_applicability</code> and{" "}
            <code>allow_self_issue_invoice</code> are permanently recorded in
            the audit log. E-invoicing (IRN/QR) is not supported in Phase 3D-1:
            GST B2B issuance is blocked when applicability is{" "}
            <code>applicable</code> or <code>unknown</code>. Requires qualified
            CA review before production use.
          </p>
        </div>

        {errorMsg ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-danger/30 bg-danger-subtle px-4 py-3 text-sm text-danger"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        ) : null}

        <form onSubmit={(e) => void handleSavePolicy(e)} className="space-y-4">
          <div className="flex flex-wrap gap-6 text-sm">
            <label className="flex min-h-[44px] items-center gap-2 sm:min-h-0">
              <input
                type="checkbox"
                checked={gstRegistered}
                onChange={(e) => setGstRegistered(e.target.checked)}
              />
              GST registered
            </label>
            <label className="flex min-h-[44px] items-center gap-2 sm:min-h-0">
              <input
                type="checkbox"
                checked={isComposition}
                onChange={(e) => setIsComposition(e.target.checked)}
              />
              Composition scheme (blocks 3D-1 issue)
            </label>
            <label className="flex min-h-[44px] items-center gap-2 sm:min-h-0">
              <input
                type="checkbox"
                checked={turnoverOver5Cr}
                onChange={(e) => setTurnoverOver5Cr(e.target.checked)}
              />
              Annual turnover &gt; ₹5 Cr
            </label>
            <label className="flex min-h-[44px] items-center gap-2 sm:min-h-0">
              <input
                type="checkbox"
                checked={taxInclusiveDefault}
                onChange={(e) => setTaxInclusiveDefault(e.target.checked)}
              />
              Tax-inclusive pricing default
            </label>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <div className="space-y-1.5">
              <Label htmlFor="gstStateCode">GST State / UT Code</Label>
              <Select
                id="gstStateCode"
                value={gstStateCode}
                onChange={(e) => setGstStateCode(e.target.value)}
              >
                <option value="">Not set</option>
                {INDIAN_GST_STATES.map((s) => (
                  <option key={s.code} value={s.code}>
                    {s.code} — {s.name}
                  </option>
                ))}
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="orgGstin">Organization GSTIN</Label>
              <Input
                id="orgGstin"
                maxLength={15}
                value={gstin}
                onChange={(e) => setGstin(e.target.value.toUpperCase())}
                placeholder="27AAPFU0939F1ZV"
                aria-invalid={!gstinCheck.valid}
              />
              {gstinCheck.hint ? (
                <p
                  className={
                    gstinCheck.valid
                      ? "text-xs text-success"
                      : "text-xs text-danger"
                  }
                >
                  {gstinCheck.hint}
                </p>
              ) : null}
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="einvoiceApplicability">
                E-invoicing Applicability
              </Label>
              <Select
                id="einvoiceApplicability"
                value={einvoiceApplicability}
                onChange={(e) =>
                  setEinvoiceApplicability(
                    e.target.value as EinvoiceApplicability
                  )
                }
              >
                <option value="unknown">Unknown (blocks GST B2B issue)</option>
                <option value="not_applicable">Not applicable (&le; ₹5 Cr)</option>
                <option value="applicable">
                  Applicable (&gt; ₹5 Cr — blocks GST B2B issue)
                </option>
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="invoiceRoundingMode">Rounding Mode</Label>
              <Select
                id="invoiceRoundingMode"
                value={roundingMode}
                onChange={(e) =>
                  setRoundingMode(e.target.value as InvoiceRoundingMode)
                }
              >
                <option value="none">None (exact 0.01 — default)</option>
                <option value="rupee_nearest">
                  Rupee nearest (CGST Sec 170: -0.49..+0.50)
                </option>
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="seriesPrefix">Default Series Prefix</Label>
              <Input
                id="seriesPrefix"
                maxLength={4}
                value={seriesPrefix}
                onChange={(e) =>
                  setSeriesPrefix(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, ""))
                }
                placeholder="INV"
              />
              <p className="text-xs text-muted-foreground">
                1–4 uppercase alphanumeric chars (Rule 46(b) &le; 16 total).
              </p>
            </div>
          </div>

          <div className="flex justify-end">
            <Button
              type="submit"
              className="min-h-[44px] sm:min-h-0"
              disabled={saving}
            >
              {saving ? "Saving..." : "Save Tax & GST Policy"}
            </Button>
          </div>
        </form>

        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-border pt-4">
          <div className="space-y-0.5">
            <p className="text-sm font-medium text-foreground">
              Allow AR invoice self-issuance
            </p>
            <p className="text-xs text-muted-foreground">
              When disabled, invoice creators receive HTTP 403 if they attempt
              to issue their own draft invoice. Audited change.
            </p>
          </div>
          <Button
            type="button"
            role="switch"
            aria-checked={Boolean(settings.allow_self_issue_invoice)}
            variant={settings.allow_self_issue_invoice ? "danger" : "outline"}
            className="min-h-[44px] sm:min-h-0"
            disabled={saving}
            onClick={() => {
              if (settings.allow_self_issue_invoice) {
                void handleToggleSelfIssue(false);
              } else {
                setConfirmSelfIssueOpen(true);
              }
            }}
          >
            {settings.allow_self_issue_invoice
              ? "Disable self-issue"
              : "Enable self-issue"}
          </Button>
        </div>

        <ConfirmDialog
          open={confirmSelfIssueOpen}
          onClose={() => setConfirmSelfIssueOpen(false)}
          onConfirm={() => void handleToggleSelfIssue(true)}
          title="Enable AR invoice self-issuance?"
          description="This allows users (including single admins) to issue draft AR invoices they created themselves, bypassing four-eyes control. This change is permanently recorded in the audit log."
          confirmLabel="Enable self-issue"
          variant="danger"
          loading={saving}
        />
      </CardContent>
    </Card>
  );
}
