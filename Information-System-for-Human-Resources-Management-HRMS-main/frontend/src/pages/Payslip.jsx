/* Printable payslip (bulletin de paie), shared by HR payroll and the employee portal. */
import { createPortal } from "react-dom";
import { Printer } from "lucide-react";
import { parseDate, useI18n } from "../i18n.jsx";
import { Modal } from "../ui.jsx";

export function PayslipDoc({ p }) {
  const i = useI18n();
  const { t } = i;
  const cur = p.currency || "XAF";
  const m = (x) => i.money(x, cur);
  const rate = Math.round((p.social_security_rate || 0.042) * 1000) / 10;
  const irppRate = Number(p.irpp_ts_rate || 0);
  const formatLongDate = (date) => {
    if (!date) return "—";
    const formatted = new Intl.DateTimeFormat(i.locale, { day: "numeric", month: "long", year: "numeric" }).format(date);
    return i.locale === "fr-FR" ? formatted.replace(/^1(?=\s)/, "1er") : formatted;
  };
  return (
    <div className="payslip">
      <header>
        <div>
          <div><b>{t("slip.company_name_label")}</b> <strong>{(p.company_name || t("slip.company")).toUpperCase()}</strong></div>
          <div><b>{t("slip.company_email")}</b> {p.company_email || "—"}</div>
          <div><b>{t("slip.company_location")}</b> {p.company_localisation || p.company_city || "—"}</div>
          <div><b>{t("slip.company_niu")}</b> {p.company_niu || "—"}</div>
          <div><b>{t("slip.company_bp")}</b> {p.company_postal_box || "—"}</div>
          <div><b>{t("slip.company_cnps_number")}</b> {p.company_cnps_number || "—"}</div>
          <div><b>{t("slip.company_rccm")}</b> {p.company_rccm || "—"}</div>
        </div>
        <div className="payslip-company-logo">
          {p.company_logo && <img src={p.company_logo} alt={p.company_name || t("slip.company")} />}
        </div>
        <div style={{ textAlign: "right" }}>
          <h2>{t("slip.title")}</h2>
          <div><b>{t("slip.payment_method")}</b> {p.payment_method ? t("payment." + p.payment_method) : "—"}</div>
          <div><b>{t("slip.period_label")}</b> {i.month(p.period)}</div>
          <div><b>{t("slip.paid_on")}</b> {formatLongDate(parseDate(p.paid_at))}</div>
        </div>
      </header>
      <div className="two">
        <div><span>{t("field.employee")}</span><b>{p.employee_name}</b></div>
        <div><span>{t("field.service")}</span><b>{p.service_name}</b></div>
        <div><span>{t("field.position")}</span><b>{p.position || "—"}</b></div>
        <div><span>{t("field.hire_date")}</span><b>{i.date(p.hire_date)}</b></div>
        <div><span>{t("field.contract")}</span><b>{p.contract_type ? t("contract." + p.contract_type) : "—"}</b></div>
        <div><span>{t("slip.days_paid")}</span><b>{p.monthly_working_days}</b></div>
      </div>
      <table>
        <thead><tr><th>{t("slip.line")}</th><th className="n">{t("slip.base")}</th><th className="n">{t("slip.gain")}</th><th className="n">{t("slip.deduction")}</th></tr></thead>
        <tbody>
          <tr><td>{t("slip.base_salary")}</td><td className="n">{t("common.days_n", { n: p.monthly_working_days })}</td><td className="n">{m(p.base_salary)}</td><td /></tr>
          {Number(p.transport_allowance) > 0 && <tr><td>{t("slip.transport")}</td><td /><td className="n">{m(p.transport_allowance)}</td><td /></tr>}
          {Number(p.bonus) > 0 && <tr><td>{t("slip.bonus")}</td><td /><td className="n">{m(p.bonus)}</td><td /></tr>}
          {p.absence_days + p.unpaid_leave_days > 0 && (
            <tr>
              <td>{t("slip.absences")}{p.unpaid_leave_days ? ` (${t("slip.absences_detail", { a: p.absence_days, u: p.unpaid_leave_days })})` : ""}</td>
              <td className="n">{t("common.days_n", { n: p.absence_days + p.unpaid_leave_days })}</td><td /><td className="n">{m(p.absence_deduction)}</td>
            </tr>
          )}
          <tr><td>{t("slip.social")}</td><td className="n">{rate} %</td><td /><td className="n">{m(p.social_security)}</td></tr>
          {p.audiovisual_fee != null && <tr><td>{t("slip.audiovisual_fee")}</td><td /><td /><td className="n">{m(p.audiovisual_fee)}</td></tr>}
          {p.irpp_ts_amount != null && <tr><td>{t("slip.irpp_ts")}</td><td className="n">{irppRate} %</td><td /><td className="n">{m(p.irpp_ts_amount)}</td></tr>}
          {p.cac_irpp != null && <tr title={t("slip.cac_irpp_full")}><td>{t("slip.cac_irpp")}</td><td className="n">10 % {t("slip.of_irpp")}</td><td /><td className="n">{m(p.cac_irpp)}</td></tr>}
          {p.tdl_amount != null && <tr><td>{t("slip.tdl")}</td><td /><td /><td className="n">{m(p.tdl_amount)}</td></tr>}
          <tr className="sub"><td>{t("slip.gross")}</td><td /><td className="n">{m(p.gross)}</td><td /></tr>
          {Number(p.advance) > 0 && <tr><td>{t("slip.advance")}</td><td /><td /><td className="n">{m(p.advance)}</td></tr>}
          <tr className="total"><td>{t("slip.net")}</td><td /><td className="n" colSpan={2}>{m(p.net)}</td></tr>
        </tbody>
      </table>
      <footer>
        <span>{p.status === "validated" ? t("slip.validated_on", { date: i.date(p.validated_at) }) : t("slip.draft")}</span>
        <span>{t("slip.rule")}</span>
      </footer>
    </div>
  );
}

export function PayslipModal({ payslip, onClose }) {
  const { t } = useI18n();
  return <>
    <Modal wide title={t("slip.modal_title")} onClose={onClose}
      footer={<>
        <button className="btn" onClick={onClose}>{t("common.close")}</button>
        <button className="btn primary" onClick={() => window.print()}><Printer size={16} />{t("slip.print")}</button>
      </>}>
      <PayslipDoc p={payslip} />
    </Modal>
    {createPortal(<div className="payslip-print-root"><PayslipDoc p={payslip} /></div>, document.body)}
  </>;
}
