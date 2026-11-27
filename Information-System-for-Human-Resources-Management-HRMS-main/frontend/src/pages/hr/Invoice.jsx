/* Facturation : devis, factures, avoirs, relances et suivi des paiements (Lot G). */
import { useState } from "react";
import { Link } from "react-router-dom";
import { FileText, FilePlus2, Pencil, Archive, CreditCard, Send, CheckCircle2, Clock, RefreshCw } from "lucide-react";
import { api } from "../../api.js";
import { useI18n } from "../../i18n.jsx";
import {
  Async, Empty, Field, FormModal, Input, Notice, Select, StatusBadge, Textarea, formObject, useApi, useConfirm, useToast,
} from "../../ui.jsx";

const INVOICE_STATUSES = ["draft", "sent", "paid", "overdue", "cancelled"];
const INVOICE_TYPES = ["invoice", "quote", "credit_note"];

/* ---------- client / supplier (tiers) ---------- */
export function TierForm({ tier, kind, onClose, onSaved }) {
  const { t } = useI18n();
  const editing = !!tier;
  const c = tier || {};
  return (
    <FormModal title={editing ? t("invoice.edit") : t(kind === "client" ? "invoice.client_new" : "invoice.supplier_new")} onClose={onClose}
      submit={async (fd) => {
        const data = formObject(fd);
        onSaved(editing ? await api.patch(`/tiers/${c.id}/`, data) : await api.post("/tiers/", { ...data, kind }));
      }}>
      <div className="form-grid">
        <Field label={t("field.name")} name="name" full>
          <Input name="name" required defaultValue={c.name} />
        </Field>
        <Field label={t("field.email")} name="email">
          <Input name="email" type="email" defaultValue={c.email} />
        </Field>
        <Field label={t("field.phone")} name="phone">
          <Input name="phone" type="tel" defaultValue={c.phone} />
        </Field>
        <Field label={t("field.address")} name="address" full>
          <Textarea name="address" rows={2} defaultValue={c.address} />
        </Field>
        <Field label={t("invoice.bank_details")} name="bank_details" full>
          <Textarea name="bank_details" rows={2} defaultValue={c.bank_details} hint={t("invoice.payment_method")} />
        </Field>
        <Field label={t("invoice.payment_terms")} name="payment_terms">
          <Input name="payment_terms" type="number" min="0" defaultValue={c.payment_terms || 30} hint="jours" />
        </Field>
      </div>
    </FormModal>
  );
}

export function TierRows({ rows, kind, onEdit, onDelete }) {
  const i = useI18n();
  const { t } = i;
  const title = kind === "client" ? t("invoice.client_title") : t("invoice.supplier_title");
  return (
    <div className="card">
      <div className="card-head">
        <h3>{title}</h3>
        <button className="btn sm" onClick={() => onEdit(null)}><FilePlus2 size={15} />{kind === "client" ? t("invoice.client_new") : t("invoice.supplier_new")}</button>
      </div>
      <div className="card-body">
        {rows.length ? (
          <table className="table compact">
            <thead><tr><th>{t("field.name")}</th><th>{t("field.email")}</th><th>{t("field.phone")}</th><th className="right">{t("invoice.payment_terms")}</th><th className="right">{t("invoice.bank_details")}</th><th /></tr></thead>
            <tbody>
              {rows.map((x) => (
                <tr key={x.id}>
                  <td><b>{x.name}</b></td>
                  <td className="muted">{x.email || "â€”"}</td>
                  <td className="muted">{x.phone || "â€”"}</td>
                  <td className="num">{x.payment_terms}</td>
                  <td className="muted small">{x.bank_details || "â€”"}</td>
                  <td>
                    <div className="actions">
                      <button className="btn ghost sm icon" title={t("common.edit")} onClick={() => onEdit(x)}><Pencil size={15} /></button>
                      <button className="btn ghost sm icon" title={t("common.delete")} onClick={() => onDelete(x)}><Archive size={15} /></button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <Empty>{t("invoice.none")}</Empty>}
      </div>
    </div>
  );
}

/* ---------- invoice line items ---------- */
function LineItemRow({ item, index, onChange, onRemove }) {
  const i = useI18n();
  const { t } = i;
  return (
    <tr key={index} className="line-row">
      <td><Input name={`lines_${index}_description`} value={item.description || ""} onChange={(e) => onChange(index, "description", e.target.value)} /></td>
      <td className="num"><Input name={`lines_${index}_quantity`} type="number" min="0" step="1" value={item.quantity || 1} onChange={(e) => onChange(index, "quantity", e.target.value)} /></td>
      <td className="num"><Input name={`lines_${index}_unit_price`} type="number" min="0" step="0.01" value={item.unit_price || 0} onChange={(e) => onChange(index, "unit_price", e.target.value)} /></td>
      <td className="num"><b>{i.amount((item.quantity || 1) * (item.unit_price || 0))}</b></td>
      <td><button className="btn danger sm" onClick={() => onRemove(index)}>×</button></td>
    </tr>
  );
}