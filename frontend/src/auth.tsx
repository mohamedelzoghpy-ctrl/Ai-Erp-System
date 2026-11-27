import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, getToken, setToken, setUnauthorizedHandler , setLicenseExpiredHandler } from "./api";
import type { Role, User } from "./types";

const ACCOUNTING_READ_ONLY_ACTIONS = new Set([
  "account",
  "cost_center",
  "export",
  "pdf",
  "reconcile",
  "report",
  "statement",
  "view",
]);

interface AuthState {
  user: User | null;
  loading: boolean;
  /** انتهت رخصة الشركة — أي استدعاء API أعاد رسالة الترخيص */
  licenseExpired: boolean;
  clearLicenseExpired: () => void;
  login: (username: string, password: string) => Promise<void>;
  setupAdmin: (username: string, password: string, fullName: string) => Promise<void>;
  logout: () => void;
  /** manager or admin */
  isManager: boolean;
  isAdmin: boolean;
  isPlatformAdmin: boolean;
  /** الصلاحيات الفعلية (من /auth/me) — "*" للمدير/الأدمن */
  permissions: string[];
  /** فحص صلاحية (any-of): can("sales.pos.use") */
  can: (...codes: string[]) => boolean;
  /** تحديث الصلاحيات بعد تعديلها من شاشة الإدارة */
  refreshPermissions: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [permissions, setPermissions] = useState<string[]>([]);
  const [loading, setLoading] = useState<boolean>(!!getToken());

  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
    setPermissions([]);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(logout);
    return () => setUnauthorizedHandler(null);
  }, [logout]);

  // Restore the session on first load.
  useEffect(() => {
    if (!getToken()) return;
    api
      .get<User>("/auth/me")
      .then((me) => {
        setUser(me);
        setPermissions(me.permissions ?? []);
      })
      .catch(() => setToken(null))
      .finally(() => setLoading(false));
  }, []);

  const login = useCallback(async (username: string, password: string) => {
    const { access_token } = await api.login(username, password);
    setToken(access_token);
    try {
      const me = await api.get<User>("/auth/me");
      setUser(me);
      setPermissions(me.permissions ?? []);
      sessionStorage.setItem("erp_welcome", "1"); // رسالة ترحيب للموظف بعد الدخول — Layout يعرضها مرة واحدة
    } catch (e) {
      setToken(null);
      throw e;
    }
  }, []);

  const refreshPermissions = useCallback(async () => {
    const me = await api.get<User>("/auth/me");
    setUser(me);
    setPermissions(me.permissions ?? []);
  }, []);

  const setupAdmin = useCallback(
    async (username: string, password: string, fullName: string) => {
      await api.post("/auth/setup", { username, password, full_name: fullName || null });
      await login(username, password);
    },
    [login],
  );

  const [licenseExpired, setLicenseExpired] = useState(false);
  useEffect(() => {
    setLicenseExpiredHandler(() => setLicenseExpired(true));
    return () => setLicenseExpiredHandler(null);
  }, []);

  const value = useMemo<AuthState>(() => {
    const role: Role | undefined = user?.role;
    const can = (...codes: string[]) => {
      return codes.some((code) => {
        if (user?.accounting_read_only && (code.startsWith("accounting.") || code.startsWith("admin.audit."))) {
          const action = code.split(".").at(-1);
          if (!action || !ACCOUNTING_READ_ONLY_ACTIONS.has(action)) return false;
        }
        return permissions.includes("*") || permissions.includes(code);
      });
    };
    return {
      user,
      loading,
      login,
      setupAdmin,
      logout,
      isManager: role === "admin" || role === "manager",
      isAdmin: role === "admin",
      isPlatformAdmin: user?.is_platform_admin ?? false,
      permissions,
      can,
      refreshPermissions,
      licenseExpired,
      clearLicenseExpired: () => setLicenseExpired(false),
    };
  }, [user, loading, login, setupAdmin, logout, permissions, refreshPermissions, licenseExpired]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
