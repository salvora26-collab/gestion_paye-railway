/* Session state: who is logged in (HR or employee), public settings, and the light/dark theme. */
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api } from "./api.js";

const Auth = createContext(null);

export const STAFF_ROLES = ["super_admin", "company_admin", "hr_manager", "payroll_manager"];

function roleOf(user) {
  return (user && (user.role_code || user.role)) || "";
}

export function capabilities(user) {
  const role = roleOf(user);
  const isSuperAdmin = role === "super_admin";
  const isCompanyAdmin = role === "company_admin";
  const isHrManager = role === "hr_manager";
  const isPayrollManager = role === "payroll_manager";
  const isEmployee = !!user && role === "employee";
  const canViewHR = STAFF_ROLES.includes(role);
  const canWriteHR = isSuperAdmin || isCompanyAdmin || isHrManager;
  const canViewPayroll = canViewHR;
  const canWritePayroll = isSuperAdmin || isCompanyAdmin || isPayrollManager;
  const canManageAccounts = isSuperAdmin || isCompanyAdmin;
  const canViewPersonalSpace = !!user && !!user.employee && (canViewHR || isEmployee);
  const assignableRoles = [];
  if (canWriteHR) assignableRoles.push(["employee", "accounts.role_employee"]);
  if (isSuperAdmin || isCompanyAdmin) {
    assignableRoles.push(
      ["hr_manager", "accounts.role_hr"],
      ["payroll_manager", "accounts.role_payroll"],
    );
  }
  if (isSuperAdmin) assignableRoles.push(["company_admin", "accounts.role_company_admin"]);
  return {
    role,
    isHR: canViewHR,
    isSuperAdmin,
    isCompanyAdmin,
    isHrManager,
    isPayrollManager,
    isEmployee,
    canViewHR,
    canWriteHR,
    canViewPayroll,
    canWritePayroll,
    canManageAccounts,
    canViewPersonalSpace,
    canCreateCompanyAdmin: isSuperAdmin,
    canCreateHrOrPayroll: isSuperAdmin || isCompanyAdmin,
    assignableRoles,
  };
}

function initialTheme() {
  try {
    const saved = localStorage.getItem("hrms-theme");
    if (saved === "light" || saved === "dark") return saved;
  } catch { /* storage unavailable */ }
  return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function AuthProvider({ children }) {
  const [user, setUser] = useState(undefined);          // undefined: loading, null: anonymous
  const [settings, setSettings] = useState(null);
  const [theme, setTheme] = useState(initialTheme);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("hrms-theme", theme); } catch { /* ignore */ }
  }, [theme]);

  const refresh = useCallback(async () => {
    await api.csrf();
    const [s, me] = await Promise.all([
      api.get("/public/settings/"),
      api.get("/auth/me/"),                                 // null for a visitor
    ]);
    setSettings(s);
    setUser(me);
    return me;
  }, []);

  // in the online demo a failure keeps the boot screen, which shows the error and a retry button
  useEffect(() => { refresh().catch(() => { if (!__DEMO__) setUser(null); }); }, [refresh]);

  const login = useCallback(async (email, password) => {
    await api.csrf();
    const me = await api.post("/auth/login/", { email, password });
    setUser(me);
    return me;
  }, []);

  const logout = useCallback(async () => {
    try { await api.post("/auth/logout/"); } finally { setUser(null); }
  }, []);

  const value = {
    user, settings, refresh, login, logout, setUser,
    ...capabilities(user),
    theme, toggleTheme: () => setTheme((x) => (x === "dark" ? "light" : "dark")),
    today: (settings && settings.today) || new Date().toISOString().slice(0, 10),
  };
  return <Auth.Provider value={value}>{children}</Auth.Provider>;
}

export function useAuth() {
  return useContext(Auth);
}

/** home page of a logged-in user */
export function homeFor(user) {
  if (!user) return "/login";
  if (user.must_change_password) return "/password";
  const caps = capabilities(user);
  if (caps.canViewHR) return "/hr";
  if (caps.canViewPersonalSpace) return "/me";
  return "/unassigned";
}
