"use client";

import { useId, useState } from "react";
import { DateInput } from "@/components/ui/date-input";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { SearchField } from "@/components/ui/search-field";
import { Select } from "@/components/ui/select";
import { useAccounts, useContacts, useCrmOwners } from "@/hooks/use-crm";
import type { Deal, DealInput, Pipeline } from "@/services/deals";
import { DealFeedback } from "./deal-feedback";

export function readDealFields(data: FormData): DealInput {
  const value = (name: string) => String(data.get(name) ?? "").trim();
  return {
    title: value("title"),
    ...(data.has("amount") ? { amount: value("amount") || "0" } : {}),
    ...(data.has("currency") ? { currency: value("currency") || undefined } : {}),
    account_id: value("account_id") || null,
    primary_contact_id: value("primary_contact_id") || null,
    expected_close_date: value("expected_close_date") || null,
    ...(data.has("owner_membership_id")
      ? { owner_membership_id: value("owner_membership_id") || null }
      : {}),
  };
}

export function PipelineFields({
  pipelines,
  required = true,
}: {
  pipelines: Pipeline[];
  required?: boolean;
}) {
  const pipelineId = useId();
  const stageId = useId();
  const [selected, setSelected] = useState("");
  const pipeline =
    pipelines.find((p) => p.id === selected) ?? (required ? pipelines[0] : undefined);

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
      <div className="space-y-1.5">
        <Label htmlFor={pipelineId}>Pipeline</Label>
        <Select
          id={pipelineId}
          name="pipeline_id"
          required={required}
          value={pipeline?.id ?? ""}
          onChange={(event) => setSelected(event.target.value)}
        >
          <option value="">Choose a pipeline</option>
          {pipelines.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={stageId}>Stage</Label>
        <Select id={stageId} name="stage_id" key={pipeline?.id} required={required}>
          <option value="">Choose an open stage</option>
          {pipeline?.stages
            .filter((s) => !s.is_closed)
            .map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
        </Select>
      </div>
    </div>
  );
}

export function DealValueFields({
  deal,
  optionalTitle = false,
  amountLocked = false,
}: {
  deal?: Deal;
  optionalTitle?: boolean;
  amountLocked?: boolean;
}) {
  const titleId = useId();
  const amountId = useId();
  const currencyId = useId();
  const dateId = useId();

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <div className="space-y-1.5 sm:col-span-2 lg:col-span-1">
        <Label htmlFor={titleId}>Deal title</Label>
        <Input
          id={titleId}
          name="title"
          required={!optionalTitle}
          maxLength={200}
          defaultValue={deal?.title}
        />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={amountId}>Amount</Label>
        <Input
          id={amountId}
          name="amount"
          inputMode="decimal"
          pattern="[0-9]{1,16}([.][0-9]{1,2})?"
          defaultValue={deal?.amount}
          disabled={amountLocked}
          className="tabular-nums"
        />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={currencyId}>Currency</Label>
        <Input
          id={currencyId}
          name="currency"
          pattern="[A-Za-z]{3}"
          maxLength={3}
          defaultValue={deal?.currency}
          placeholder="Org default"
          required={!!deal && !amountLocked}
          disabled={amountLocked}
        />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={dateId}>Expected close date</Label>
        <DateInput
          id={dateId}
          name="expected_close_date"
          defaultValue={deal?.expected_close_date ?? ""}
        />
      </div>
    </div>
  );
}

export function DealEntityFields({
  deal,
  canAssign,
  canReadAccounts,
  canReadContacts,
}: {
  deal?: Deal;
  canAssign: boolean;
  canReadAccounts: boolean;
  canReadContacts: boolean;
}) {
  const [account, setAccount] = useState(deal?.account_id ?? "");
  const [contact, setContact] = useState(deal?.primary_contact_id ?? "");
  const [accountSearch, searchAccounts] = useState("");
  const [contactSearch, searchContacts] = useState("");
  const accounts = useAccounts({ limit: 100, q: accountSearch }, canReadAccounts);
  const contacts = useContacts(
    { limit: 100, account_id: account || undefined, q: contactSearch },
    !!account && canReadContacts
  );
  const owners = useCrmOwners(canAssign);

  const findCompanyId = useId();
  const companyId = useId();
  const findContactId = useId();
  const contactId = useId();
  const ownerId = useId();

  return (
    <div className="space-y-4">
      <DealFeedback error={accounts.error ?? contacts.error ?? owners.error} />
      {canReadAccounts && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor={findCompanyId}>Find company</Label>
            <SearchField
              id={findCompanyId}
              value={accountSearch}
              placeholder="Filter companies..."
              onChange={(event) => searchAccounts(event.target.value)}
              onClear={accountSearch ? () => searchAccounts("") : undefined}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor={companyId}>Company</Label>
            <Select
              id={companyId}
              name="account_id"
              value={account}
              onChange={(event) => {
                setAccount(event.target.value);
                setContact("");
                searchContacts("");
              }}
            >
              <option value="">No company</option>
              {account && !accounts.data?.items.some((item) => item.id === account) && (
                <option value={account}>Selected company</option>
              )}
              {accounts.data?.items.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </Select>
          </div>
        </div>
      )}
      {canReadContacts && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor={findContactId}>Find contact</Label>
            <SearchField
              id={findContactId}
              value={contactSearch}
              disabled={!account}
              placeholder={account ? "Filter contacts..." : "Select a company first"}
              onChange={(event) => searchContacts(event.target.value)}
              onClear={contactSearch ? () => searchContacts("") : undefined}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor={contactId}>Contact</Label>
            <Select
              id={contactId}
              name="primary_contact_id"
              value={contact}
              disabled={!account}
              onChange={(event) => setContact(event.target.value)}
            >
              <option value="">No contact</option>
              {contact && !contacts.data?.items.some((item) => item.id === contact) && (
                <option value={contact}>Selected contact</option>
              )}
              {contacts.data?.items.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.first_name} {item.last_name}
                </option>
              ))}
            </Select>
          </div>
        </div>
      )}
      {canAssign && (
        <div className="max-w-sm space-y-1.5">
          <Label htmlFor={ownerId}>Owner</Label>
          <Select id={ownerId} name="owner_membership_id" defaultValue={deal?.owner_membership_id ?? ""}>
            <option value="">{deal ? "Unassigned" : "Assign to me"}</option>
            {deal?.owner_membership_id &&
              !owners.data?.some((owner) => owner.id === deal.owner_membership_id) && (
                <option value={deal.owner_membership_id}>Current owner</option>
              )}
            {owners.data?.map((owner) => (
              <option key={owner.id} value={owner.id}>
                {owner.display_name}
              </option>
            ))}
          </Select>
        </div>
      )}
    </div>
  );
}
