import { Link, useLocation } from "react-router-dom";
import {
  Building2, CalendarClock, CalendarDays, Clock, FileSignature,
  ShieldCheck, Users, Wallet, FileText, BarChart3,
} from "lucide-react";
import { homeFor, useAuth } from "../../auth.jsx";
import { useI18n } from "../../i18n.jsx";

const FEATURES = [
  ["rh", Users], ["paie", Wallet], ["facturation", FileText], ["comptabilite", FileSignature],
  ["temps", Clock], ["absences", CalendarDays], ["pilotage", BarChart3], ["securite", ShieldCheck],
];

export default function Landing() {
  const i = useI18n();
  const { t } = i;
  const { user } = useAuth();

  return (
    <>
      <section className="hero">
        <div className="wrap">
          <div>
            <span className="badge blue" style={{ marginBottom: 14 }}>{t("landing.kicker")}</span>
            <h1>{t("landing.title_a")} <em>{t("landing.title_b")}</em></h1>
            <p className="lead">{t("landing.lead")}</p>
            <div className="row">
              <Link className="btn primary lg" to={user ? homeFor(user) : "/login"}>
                {user ? t("nav.my_space") : t("landing.cta_login")} <ArrowRight size={18} />
              </Link>
             
            </div>
          </div>
          <div className="card hero-card" aria-hidden="true">
            <div className="mini-stat"><span className="ico"><Users size={20} /></span>
              <div><b>{t("landing.m1")}</b><div className="muted small">{t("landing.m1s")}</div></div></div>
            <div className="mini-stat"><span className="ico green"><CalendarClock size={20} /></span>
              <div><b>{t("landing.m2")}</b><div className="muted small">{t("landing.m2s")}</div></div></div>
            <div className="mini-stat"><span className="ico orange"><Wallet size={20} /></span>
              <div><b>{t("landing.m3")}</b><div className="muted small">{t("landing.m3s")}</div></div></div>
          </div>
        </div>
      </section>

      <section className="section" id="features">
        <div className="wrap">
          <h2>{t("landing.features_title")}</h2>
          <p className="sub">{t("landing.features_sub")}</p>
          <div className="features">
            {FEATURES.map(([k, Icon]) => (
              <div key={k} className="card feature">
                <span className="ico"><Icon size={21} /></span>
                <h3>{t(`feature.${k}`)}</h3>
                <p>{t(`feature.${k}_text`)}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="section" id="bulletin">
        <div className="wrap">
          <h2>{t("landing.bulletin_title")}</h2>
          <p className="sub">{t("landing.bulletin_sub")}</p>
          <div className="features">
            <div className="card feature">
              <span className="ico"><FileText size={21} /></span>
              <h3>{t("landing.bulletin_create_title")}</h3>
              <p>{t("landing.bulletin_create_text")}</p>
            </div>
            <div className="card feature">
              <span className="ico"><Wallet size={21} /></span>
              <h3>{t("landing.bulletin_calculate_title")}</h3>
              <p>{t("landing.bulletin_calculate_text")}</p>
            </div>
            <div className="card feature">
              <span className="ico"><ShieldCheck size={21} /></span>
              <h3>{t("landing.bulletin_access_title")}</h3>
              <p>{t("landing.bulletin_access_text")}</p>
            </div>
          </div>
        </div>
      </section>

      <section className="section" style={{ background: "var(--surface)", borderTop: "1px solid var(--border)", borderBottom: "1px solid var(--border)" }}>
        <div className="wrap">
          <h2>{t("landing.profiles_title")}</h2>
          <p className="sub">{t("landing.profiles_sub")}</p>
          <div className="features">
            <div className="card feature">
              <span className="ico"><Building2 size={21} /></span>
              <h3>{t("landing.profiles_roles_title")}</h3>
              <p>{t("landing.profiles_roles_text")}</p>
            </div>
            <div className="card feature">
              <span className="ico"><ShieldCheck size={21} /></span>
              <h3>{t("landing.profiles_access_title")}</h3>
              <p>{t("landing.profiles_access_text")}</p>
            </div>
            <div className="card feature">
              <span className="ico"><Users size={21} /></span>
              <h3>{t("landing.profiles_employee_title")}</h3>
              <p>{t("landing.profiles_employee_text")}</p>
            </div>
          </div>
        </div>
      </section>
    </>
  );
}

const ArrowRight = ({ size = 15 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
    <path d="M5 12h14" />
    <path d="m12 5 7 7-7 7" />
  </svg>
);

