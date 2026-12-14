import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Archive, FilePlus2, FileSignature, Pencil, Plus, Trash2 } from "lucide-react";
import { api } from "../../api.js";
import { useAuth } from "../../auth.jsx";
import { useI18n } from "../../i18n.jsx";
import {
  Async, Empty, Field, FormModal, Input, Notice, Select, StatusBadge, Textarea, formObject, useApi, useConfirm, useToast,
} from "../../ui.jsx";

export const CONTRACT_TYPES = ["CDI", "CDD", "STAGE", "INTERIM"];

function irppTsRateForSalary(salary) {
  if (salary === "" || !Number.isFinite(Number(salary))) return null;
  const amount = Number(salary);
  if (amount <= 2_000_000) return 10;
  if (amount <= 3_000_000) return 15;
  if (amount <= 5_000_000) return 25;
  return 35;
}

function audiovisualFeeForSalary(salary) {
  if (salary === "" || !Number.isFinite(Number(salary))) return null;
  const amount = Number(salary);
  const brackets = [
    [62_000, 0],
    [100_000, 750],
    [200_000, 1_950],
    [300_000, 3_250],
    [400_000, 4_550],
    [500_000, 5_850],
    [600_000, 7_150],
    [700_000, 8_450],
    [800_000, 9_750],
    [900_000, 11_050],
    [1_000_000, 12_350],
  ];
  const bracket = brackets.find(([upperLimit]) => amount <= upperLimit);
  return bracket ? bracket[1] : 13_000;
}

function tdlAmountForSalary(salary) {
  if (salary === "" || !Number.isFinite(Number(salary))) return null;
  const amount = Number(salary);
  if (amount < 62_000) return 0;
  const brackets = [
    [75_000, 3_000],
    [100_000, 6_000],
    [125_000, 9_000],
    [150_000, 12_000],
    [200_000, 15_000],
    [250_000, 18_000],
    [300_000, 24_000],
    [500_000, 27_000],
  ];
  const bracket = brackets.find(([upperLimit]) => amount <= upperLimit);
  return bracket ? bracket[1] : 30_000;
}

function TruncatedHint({ text }) {
  return <small className="hint hint-truncated" title={text}>{text}</small>;
}

/** Create or edit a contract. The backend refuses overlapping contracts (one active contract at a time). */
export function ContractForm({ contract, employeeId, onClose, onSaved }) {
  const i = useI18n();
  const { t } = i;
  const { today } = useAuth();
  const editing = !!contract;
  const c = contract || {};
  const [type, setType] = useState(c.type || "CDI");
  const [monthlySalary, setMonthlySalary] = useState(c.monthly_salary == null ? "" : String(c.monthly_salary));
  const [payItems, setPayItems] = useState(() => (c.custom_adjustments || []).map((item, index) => ({
    ...item,
    localId: `saved-${item.id || index}`,
  })));
  const nextPayItemId = useRef(0);
  const employees = useApi(() => (employeeId || editing ? Promise.resolve([]) : api.get("/employees/", { status: "active" })));
  const irppTsRate = irppTsRateForSalary(monthlySalary);
  const audiovisualFee = audiovisualFeeForSalary(monthlySalary);
  const tdlAmount = tdlAmountForSalary(monthlySalary);
  const updatePayItem = (index, field, value) => {
    setPayItems((current) => current.map((item, position) => (
      position === index ? { ...item, [field]: value } : item
    )));
  };
  const addPayItem = () => {
    setPayItems((current) => [...current, {
      localId: `new-${nextPayItemId.current++}`,
      label: "",
      amount: "",
      kind: "supplement",
    }]);
  };
  return (
    <FormModal title={editing ? t("contracts.edit") : t("contracts.new")} onClose={onClose}
      submit={async (fd) => {
        const data = formObject(fd, ["end_date"]);
        if (employeeId) data.employee = employeeId;
        if (editing) data.employee = c.employee;
        data.custom_adjustments = payItems.map(({ label, amount, kind }) => ({
          label: label.trim(),
          amount: String(amount),
          kind,
        }));
        onSaved(editing ? await api.patch(`/contracts/${c.id}/`, data) : await api.post("/contracts/", data));
      }}>
      <div className="form-grid">
        {!employeeId && !editing && (
          <Field label={t("field.employee")} name="employee" full>
            <Select name="employee" required placeholder={t("common.choose")} defaultValue=""
              options={(employees.data || []).map((e) => [e.id, `${e.last_name} ${e.first_name}${e.contract ? " · " + t("contract." + e.contract.type) : ""}`])} />
          </Field>
        )}
        <Field label={t("field.type")} name="type">
          <Select name="type" value={type} onChange={(e) => setType(e.target.value)} options={CONTRACT_TYPES.map((k) => [k, t("contract." + k + "_long")])} />
        </Field>
        <Field label={t("field.monthly_salary")} name="monthly_salary">
          <Input name="monthly_salary" type="number" min="0" step="100" required value={monthlySalary} onChange={(e) => setMonthlySalary(e.target.value)} />
        </Field>
        <Field label={t("field.transport_allowance")} name="transport_allowance">
          <Input name="transport_allowance" type="number" min="0" step="100" required defaultValue={c.transport_allowance ?? "0"} />
        </Field>
        <Field label={t("field.start_date")} name="start_date"><Input name="start_date" type="date" required defaultValue={c.start_date || today} /></Field>
        
          <Field label={t("field.end_date")} name="end_date">
          <Input name="end_date" type="date" required={type !== "CDI"} defaultValue={c.end_date || ""} />
            <TruncatedHint text={type === "CDI" ? t("contracts.cdi_hint") : t("contracts.end_required")} />
        </Field>
          <Field label={t("field.irpp_ts_rate")}>
          <Input type="text" readOnly value={irppTsRate === null ? "—" : `${irppTsRate} %`} />
            <TruncatedHint text={t("contracts.irpp_ts_rule")} />
        </Field>
        <Field label={t("field.audiovisual_fee")}>
          <Input type="text" readOnly value={audiovisualFee === null ? "—" : i.money(audiovisualFee)} />
          <TruncatedHint text={t("contracts.audiovisual_fee_rule")} />
        </Field>
        <Field label={t("field.tdl_amount")}>
          <Input type="text" readOnly value={tdlAmount === null ? "—" : i.money(tdlAmount)} />
          <TruncatedHint text={t("contracts.tdl_rule")} />
        </Field>

        <div className="field full">
          <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start" }}>
            <div>
              <b>{t("contracts.pay_items_title")}</b>
              <div className="hint">{t("contracts.pay_items_hint")}</div>
            </div>
            <button type="button" className="btn sm" onClick={addPayItem}>
              <Plus size={15} />{t("contracts.pay_item_add")}
            </button>
          </div>
          {payItems.length === 0 && <p className="muted small">{t("contracts.pay_items_empty")}</p>}
          {payItems.map((item, index) => (
            <div className="row" key={item.localId} style={{ alignItems: "flex-end", marginTop: 10 }}>
              <label className="field" style={{ flex: "2 1 180px" }}>
                <span>{t("contracts.pay_item_label")}</span>
                <input className="input" type="text" maxLength={100} required value={item.label}
                  onChange={(event) => updatePayItem(index, "label", event.target.value)} />
              </label>
              <label className="field" style={{ flex: "1 1 160px" }}>
                <span>{t("contracts.pay_item_type")}</span>
                <select className="input" value={item.kind}
                  onChange={(event) => updatePayItem(index, "kind", event.target.value)}>
                  <option value="supplement">{t("contracts.pay_item_supplement")}</option>
                  <option value="deduction">{t("contracts.pay_item_deduction")}</option>
                </select>
              </label>
              <label className="field" style={{ flex: "1 1 130px" }}>
                <span>{t("contracts.pay_item_amount")}</span>
                <input className="input" type="number" min="0.01" step="0.01" required value={item.amount}
                  onChange={(event) => updatePayItem(index, "amount", event.target.value)} />
              </label>
              <button type="button" className="btn ghost icon" title={t("contracts.pay_item_remove")}
                aria-label={t("contracts.pay_item_remove")}
                onClick={() => setPayItems((current) => current.filter((_, n) => n !== index))}>
                <Trash2 size={16} />
              </button>
            </div>
          ))}
        </div>
        <Field label={t("field.notes")} name="notes" full><Textarea name="notes" rows={2} defaultValue={c.notes} /></Field>
      </div>
      <Notice>{t("contracts.rule")}</Notice>
    </FormModal>
  );
}

export function ContractRows({ rows, onEdit, onArchive, showEmployee = true }) {
  const i = useI18n();
  const { t } = i;
  return (
    <div className="table-wrap">
      <table className="table contracts-table">
        <thead><tr>
          {showEmployee && <th>{t("field.employee")}</th>}
          <th className="center">{t("field.type")}</th><th className="right nowrap">{t("field.start_date")}</th><th className="right nowrap">{t("field.end_date")}</th>
          <th className="right">{t("field.monthly_salary")}</th><th className="right hide-sm">{t("field.transport_allowance_short")}</th>
          <th className="right hide-sm">{t("field.daily_salary")}</th>
          <th className="center hide-sm">{t("field.irpp_ts_short")}</th>
          <th className="right hide-sm">{t("field.audiovisual_fee_short")}</th>
          <th className="right hide-sm">{t("field.tdl_short")}</th>
          <th className="center">{t("field.state")}</th><th />
        </tr></thead>
        <tbody>
          {rows.map((c) => (
            <tr key={c.id}>
              {showEmployee && <td><Link to={`/hr/employees/${c.employee}`}><b>{c.employee_name}</b></Link></td>}
              <td className="center"><span className="badge blue">{t("contract." + c.type)}</span></td>
              <td className="right nowrap">{i.date(c.start_date)}</td>
              <td className="right nowrap">{c.end_date ? i.date(c.end_date) : <span className="muted">{t("contracts.open_ended")}</span>}</td>
              <td className="num">{i.amount(c.monthly_salary)}</td>
              <td className="num hide-sm">{i.amount(c.transport_allowance)}</td>
              <td className="num hide-sm">{i.amount(c.daily_salary)}</td>
              <td className="center hide-sm">{i.num(c.irpp_ts_rate)} %</td>
              <td className="num hide-sm">{i.money(c.audiovisual_fee)}</td>
              <td className="num hide-sm">{i.money(c.tdl_amount)}</td>
              <td className="center"><StatusBadge group="cstate" value={c.state} /></td>
              <td>
                {c.state !== "archived" && onEdit && onArchive && (
                  <div className="actions">
                    <button className="btn ghost sm icon" title={t("common.edit")} aria-label={t("common.edit")} onClick={() => onEdit(c)}><Pencil size={15} /></button>
                    <button className="btn ghost sm icon" title={t("contracts.archive")} aria-label={t("contracts.archive")} onClick={() => onArchive(c)}><Archive size={15} /></button>
                  </div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function useContractActions(reload) {
  const i = useI18n();
  const toast = useToast();
  const [confirm, confirmNode] = useConfirm();
  const archive = async (c) => {
    if (!(await confirm(i.t("contracts.archive_confirm", { name: c.employee_name }), { label: i.t("contracts.archive") }))) return;
    try {
      await api.post(`/contracts/${c.id}/archive/`, {});
      toast(i.t("contracts.archived"));
      reload();
    } catch (err) {
      toast(i.error(err), "error");
    }
  };
  return { archive, confirmNode };
}

export default function Contracts() {
  const { t } = useI18n();
  const toast = useToast();
  const { canWriteHR } = useAuth();
  const [state, setState] = useState("active");
  const [type, setType] = useState("");
  const [editing, setEditing] = useState(null);
  const list = useApi(() => api.get("/contracts/", { state, type }), [state, type]);
  const { archive, confirmNode } = useContractActions(list.reload);
  return (
    <>
      <div className="page-head">
        <div><h1>{t("contracts.title")}</h1><p>{t("contracts.sub")}</p></div>
        {canWriteHR && <button className="btn primary" onClick={() => setEditing({})}><FilePlus2 size={16} />{t("contracts.new")}</button>}
      </div>
      <div className="card">
        <div className="card-head">
          <div className="toolbar">
            <div className="seg" role="group">
              {["active", "upcoming", "ended", "archived", ""].map((s) => (
                <button key={s} className={state === s ? "on" : ""} onClick={() => setState(s)}>{s ? t("cstate." + s) : t("common.all")}</button>
              ))}
            </div>
            <select className="input" value={type} onChange={(e) => setType(e.target.value)} aria-label={t("field.type")}>
              <option value="">{t("contracts.all_types")}</option>
              {CONTRACT_TYPES.map((k) => <option key={k} value={k}>{t("contract." + k + "_long")}</option>)}
            </select>
          </div>
          <span className="muted small">{list.data ? t("contracts.count", { n: list.data.length }) : ""}</span>
        </div>
        <Async q={list}>
          {(rows) => rows.length ? <ContractRows rows={rows} onEdit={canWriteHR ? setEditing : undefined} onArchive={canWriteHR ? archive : undefined} />
            : <Empty icon={FileSignature}>{t("contracts.none")}</Empty>}
        </Async>
      </div>
      {editing && (
        <ContractForm contract={editing.id ? editing : null} onClose={() => setEditing(null)} onSaved={() => {
          setEditing(null);
          toast(t("contracts.saved"));
          list.reload();
        }} />
      )}
      {confirmNode}
    </>
  );
}
