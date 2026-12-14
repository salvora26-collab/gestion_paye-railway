/* Printable payslip (bulletin de paie), shared by HR payroll and the employee portal. */
import { useRef } from "react";
import { Printer } from "lucide-react";
import { parseDate, useI18n } from "../i18n.jsx";
import { Modal } from "../ui.jsx";

/* Isolated print document: Chrome otherwise paginates a blank 2nd page from the app shell. */
const PAYSLIP_PRINT_CSS = `
  @page { size: A4 portrait; margin: 10mm; }
  html, body {
    margin: 0;
    padding: 0;
    background: #fff;
    color: #111827;
    height: auto !important;
    min-height: 0 !important;
    overflow: hidden !important;
    font-family: "Segoe UI", system-ui, -apple-system, Roboto, "Helvetica Neue", Arial, sans-serif;
  }
  * { box-sizing: border-box; }
  .payslip {
    background: #fff;
    color: #111827;
    padding: 0;
    border: none;
    font-size: 10pt;
    line-height: 1.3;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }
  .payslip header {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 28mm minmax(0, 1fr);
    align-items: center;
    gap: 8px;
    border-bottom: 2px solid #059669;
    padding-bottom: 6px;
    margin-bottom: 8px;
  }
  .payslip header > div:first-child,
  .payslip header > div:last-child { min-width: 0; font-size: 9pt; line-height: 1.28; }
  .payslip-company-logo { display: flex; align-items: center; justify-content: center; min-width: 0; }
  .payslip-company-logo img { display: block; max-width: 100%; max-height: 18mm; object-fit: contain; }
  .payslip h2 { color: #059669; font-size: 13pt; margin: 0 0 4px; }
  .payslip .two {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 2px 16px;
    margin-bottom: 8px;
  }
  .payslip .two div {
    display: flex;
    justify-content: space-between;
    gap: 8px;
    border-bottom: 1px dotted #d1d5db;
    padding: 1px 0;
  }
  .payslip .two span { color: #6b7280; }
  .payslip table { width: 100%; border-collapse: collapse; }
  .payslip th {
    text-align: left;
    background: #f3f4f6;
    padding: 4px 6px;
    font-size: 8pt;
    text-transform: uppercase;
    color: #4b5563;
  }
  .payslip td { padding: 3px 6px; border-bottom: 1px solid #f0f0f0; }
  .payslip td.n, .payslip th.n { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .payslip tr.total td { font-weight: 700; border-top: 2px solid #111827; background: #e8f0ef; font-size: 11pt; }
  .payslip tr.sub td { font-weight: 700; background: #f9fafb; }
  .payslip footer {
    margin-top: 8px;
    color: #6b7280;
    font-size: 8pt;
    display: flex;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }
`;

function printPayslipNode(node, title) {
  const source = node?.classList?.contains("payslip") ? node : node?.querySelector?.(".payslip");
  if (!source) return;
  const prev = document.querySelector("iframe.payslip-print-frame");
  if (prev) prev.remove();

  const iframe = document.createElement("iframe");
  iframe.className = "payslip-print-frame";
  iframe.setAttribute("aria-hidden", "true");
  /* Chrome skips 0×0 iframes; do not use full A4 height or it adds a blank page. */
  iframe.style.cssText = "position:fixed;top:0;left:0;width:210mm;height:1px;border:0;opacity:0;pointer-events:none;z-index:-1;";
  document.body.appendChild(iframe);

  const doc = iframe.contentDocument;
  doc.open();
  doc.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>${title.replace(/[<>&"]/g, "")}</title><style>${PAYSLIP_PRINT_CSS}</style></head><body></body></html>`);
  doc.close();

  const clone = source.cloneNode(true);
  clone.querySelectorAll("img").forEach((img) => {
    if (img.src) img.setAttribute("src", img.src);
  });
  doc.body.appendChild(clone);
  iframe.style.height = `${doc.body.scrollHeight + 8}px`;

  const cleanup = () => { iframe.remove(); };
  iframe.contentWindow.addEventListener("afterprint", cleanup);

  const run = () => {
    iframe.contentWindow.focus();
    iframe.contentWindow.print();
    setTimeout(cleanup, 60_000);
  };
  const images = [...doc.images];
  Promise.all(images.map((img) => (img.decode ? img.decode().catch(() => {}) : Promise.resolve())))
    .then(() => requestAnimationFrame(() => setTimeout(run, 50)));
}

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
          {(p.custom_adjustments || []).map((adjustment) => adjustment.kind === "supplement" ? (
            <tr key={adjustment.id}><td>{adjustment.label}</td><td /><td className="n">{m(adjustment.amount)}</td><td /></tr>
          ) : (
            <tr key={adjustment.id}><td>{adjustment.label}</td><td /><td /><td className="n">{m(adjustment.amount)}</td></tr>
          ))}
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
  const printRef = useRef(null);
  return (
    <Modal wide title={t("slip.modal_title")} onClose={onClose}
      footer={<>
        <button className="btn" onClick={onClose}>{t("common.close")}</button>
        <button className="btn primary" onClick={() => printPayslipNode(printRef.current, document.title)}>
          <Printer size={16} />{t("slip.print")}
        </button>
      </>}>
      <div ref={printRef}><PayslipDoc p={payslip} /></div>
    </Modal>
  );
}
