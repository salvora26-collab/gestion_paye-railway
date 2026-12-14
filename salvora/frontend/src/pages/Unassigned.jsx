import { LogOut } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth.jsx";
import { useI18n } from "../i18n.jsx";

export default function Unassigned() {
  const { t } = useI18n();
  const { logout } = useAuth();
  const navigate = useNavigate();
  return (
    <div className="card pad" style={{ maxWidth: 520, margin: "40px auto" }}>
      <h1>{t("unassigned.title")}</h1>
      <p className="muted" style={{ marginTop: 8 }}>{t("unassigned.text")}</p>
      <button className="btn primary" style={{ marginTop: 20 }} onClick={async () => { await logout(); navigate("/login"); }}>
        <LogOut size={16} />{t("nav.logout")}
      </button>
    </div>
  );
}
