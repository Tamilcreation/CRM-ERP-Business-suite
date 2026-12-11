"use client";

import { useState } from "react";
import { useAccounts, useContacts, useCrmOwners } from "@/hooks/use-crm";
import type { Deal, DealInput, Pipeline } from "@/services/deals";
import { DealFeedback } from "./deal-feedback";

export function readDealFields(data: FormData): DealInput {
  const value = (name: string) => String(data.get(name) ?? "").trim();
  return {
    title: value("title"),
    amount: value("amount") || "0",
    currency: value("currency") || undefined,
    account_id: value("account_id") || null,
    primary_contact_id: value("primary_contact_id") || null,
    expected_close_date: value("expected_close_date") || null,
    ...(data.has("owner_membership_id") ? { owner_membership_id: value("owner_membership_id") || null } : {}),
  };
}

export function PipelineFields({ pipelines, required = true }: { pipelines: Pipeline[]; required?: boolean }) {
  const [selected, setSelected] = useState("");
  const pipeline = pipelines.find((p) => p.id === selected) ?? (required ? pipelines[0] : undefined);
  return <div className="flex flex-wrap gap-3">
    <label>Pipeline <select className="crm-select" name="pipeline_id" required={required} value={pipeline?.id ?? ""}
      onChange={(event) => setSelected(event.target.value)}>
      <option value="">Choose a pipeline</option>
      {pipelines.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
    </select></label>
    <label>Stage <select className="crm-select" name="stage_id" key={pipeline?.id} required={required}>
      <option value="">Choose an open stage</option>
      {pipeline?.stages.filter((s) => !s.is_closed).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
    </select></label>
  </div>;
}

export function DealValueFields({ deal, optionalTitle = false }: { deal?: Deal; optionalTitle?: boolean }) {
  return <div className="flex flex-wrap gap-3">
    <label>Deal title <input className="crm-select" name="title" required={!optionalTitle} maxLength={200} defaultValue={deal?.title} /></label>
    <label>Amount <input className="crm-select" name="amount" inputMode="decimal"
      pattern="[0-9]{1,16}([.][0-9]{1,2})?" defaultValue={deal?.amount} /></label>
    <label>Currency <input className="crm-select w-24" name="currency" pattern="[A-Za-z]{3}" maxLength={3}
      defaultValue={deal?.currency} placeholder="Org default" required={!!deal} /></label>
    <label>Expected close date <input className="crm-select" name="expected_close_date" type="date" defaultValue={deal?.expected_close_date ?? ""} /></label>
  </div>;
}

export function DealEntityFields({ deal, canAssign, canReadAccounts, canReadContacts }: {
  deal?: Deal; canAssign: boolean; canReadAccounts: boolean; canReadContacts: boolean;
}) {
  const [account, setAccount] = useState(deal?.account_id ?? "");
  const [contact, setContact] = useState(deal?.primary_contact_id ?? "");
  const [accountSearch, searchAccounts] = useState("");
  const [contactSearch, searchContacts] = useState("");
  const accounts = useAccounts({ limit: 100, q: accountSearch }, canReadAccounts);
  const contacts = useContacts({ limit: 100, account_id: account || undefined, q: contactSearch }, !!account && canReadContacts);
  const owners = useCrmOwners(canAssign);
  return <div className="space-y-3">
    <DealFeedback error={accounts.error ?? contacts.error ?? owners.error} />
    {canReadAccounts && <div className="flex flex-wrap gap-3">
      <label>Find company <input className="crm-select" type="search" value={accountSearch} onChange={(event) => searchAccounts(event.target.value)} /></label>
      <label>Company <select className="crm-select" name="account_id" value={account} onChange={(event) => {
        setAccount(event.target.value); setContact(""); searchContacts("");
      }}>
        <option value="">No company</option>
        {account && !accounts.data?.items.some((item) => item.id === account) && <option value={account}>Selected company</option>}
        {accounts.data?.items.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
    </div>}
    {canReadContacts && <div className="flex flex-wrap gap-3">
      <label>Find contact <input className="crm-select" type="search" value={contactSearch} disabled={!account} onChange={(event) => searchContacts(event.target.value)} /></label>
      <label>Contact <select className="crm-select" name="primary_contact_id" value={contact} disabled={!account} onChange={(event) => setContact(event.target.value)}>
        <option value="">No contact</option>
        {contact && !contacts.data?.items.some((item) => item.id === contact) && <option value={contact}>Selected contact</option>}
        {contacts.data?.items.map((item) => <option key={item.id} value={item.id}>{item.first_name} {item.last_name}</option>)}
      </select></label>
    </div>}
    {canAssign && <label>Owner <select className="crm-select" name="owner_membership_id" defaultValue={deal?.owner_membership_id ?? ""}>
      <option value="">{deal ? "Unassigned" : "Assign to me"}</option>
      {deal?.owner_membership_id && !owners.data?.some((owner) => owner.id === deal.owner_membership_id)
        && <option value={deal.owner_membership_id}>Current owner</option>}
      {owners.data?.map((owner) => <option key={owner.id} value={owner.id}>{owner.display_name}</option>)}
    </select></label>}
  </div>;
}

