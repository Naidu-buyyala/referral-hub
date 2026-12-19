import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import type { AuthTokenResponse, RoleMode, UserOut } from "../types/job";

const TOKEN_STORAGE_KEY = "referhub_access_token";
const API_BASE = import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") || "";

interface AuthContextValue {
  user: UserOut | null;
  token: string | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<UserOut>;
  register: (params: {
    email: string;
    password: string;
    full_name: string;
    phone?: string;
    role_mode?: RoleMode;
  }) => Promise<UserOut>;
  demoLogin: (persona: "candidate" | "referrer") => Promise<UserOut>;
  switchRoleMode: (role_mode: RoleMode) => Promise<UserOut>;
  refreshUser: () => Promise<UserOut | null>;
  logout: () => void;
  authFetch: (path: string, init?: RequestInit) => Promise<Response>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

async function parseErrorDetail(res: Response, fallback: string): Promise<string> {
  try {
    const data = await res.json();
    if (data?.detail) return String(data.detail);
  } catch {
    // ignore non-json error body
  }
  return fallback;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(() =>
    window.localStorage.getItem(TOKEN_STORAGE_KEY)
  );
  const [user, setUser] = useState<UserOut | null>(null);
  const [loading, setLoading] = useState<boolean>(Boolean(token));

  const persistSession = useCallback((nextToken: string, nextUser: UserOut) => {
    window.localStorage.setItem(TOKEN_STORAGE_KEY, nextToken);
    setToken(nextToken);
    setUser(nextUser);
  }, []);

  const logout = useCallback(() => {
    window.localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
  }, []);

  const authFetch = useCallback(
    async (path: string, init: RequestInit = {}) => {
      const headers = new Headers(init.headers);
      if (token) {
        headers.set("Authorization", `Bearer ${token}`);
      }
      return fetch(`${API_BASE}${path}`, { ...init, headers });
    },
    [token]
  );

  const refreshUser = useCallback(async (): Promise<UserOut | null> => {
    const currentToken = window.localStorage.getItem(TOKEN_STORAGE_KEY);
    if (!currentToken) {
      setUser(null);
      setLoading(false);
      return null;
    }
    try {
      const res = await fetch(`${API_BASE}/api/v1/auth/me`, {
        headers: { Authorization: `Bearer ${currentToken}` },
      });
      if (!res.ok) {
        logout();
        return null;
      }
      const nextUser: UserOut = await res.json();
      setUser(nextUser);
      return nextUser;
    } catch {
      return null;
    } finally {
      setLoading(false);
    }
  }, [logout]);

  useEffect(() => {
    refreshUser();
  }, [refreshUser]);

  const login = useCallback(
    async (email: string, password: string): Promise<UserOut> => {
      const res = await fetch(`${API_BASE}/api/v1/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      if (!res.ok) {
        throw new Error(await parseErrorDetail(res, "Login failed"));
      }
      const data: AuthTokenResponse = await res.json();
      persistSession(data.access_token, data.user);
      return data.user;
    },
    [persistSession]
  );

  const register = useCallback(
    async (params: {
      email: string;
      password: string;
      full_name: string;
      phone?: string;
      role_mode?: RoleMode;
    }): Promise<UserOut> => {
      const res = await fetch(`${API_BASE}/api/v1/auth/register`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(params),
      });
      if (!res.ok) {
        throw new Error(await parseErrorDetail(res, "Registration failed"));
      }
      const data: AuthTokenResponse = await res.json();
      persistSession(data.access_token, data.user);
      return data.user;
    },
    [persistSession]
  );

  const demoLogin = useCallback(
    async (persona: "candidate" | "referrer"): Promise<UserOut> => {
      const res = await fetch(`${API_BASE}/api/v1/auth/demo-login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ persona }),
      });
      if (!res.ok) {
        throw new Error(await parseErrorDetail(res, "Demo login failed"));
      }
      const data: AuthTokenResponse = await res.json();
      persistSession(data.access_token, data.user);
      return data.user;
    },
    [persistSession]
  );

  const switchRoleMode = useCallback(
    async (role_mode: RoleMode): Promise<UserOut> => {
      const res = await authFetch("/api/v1/auth/role-mode", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role_mode }),
      });
      if (!res.ok) {
        throw new Error(await parseErrorDetail(res, "Failed to switch role mode"));
      }
      const updatedUser: UserOut = await res.json();
      setUser(updatedUser);
      return updatedUser;
    },
    [authFetch]
  );

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        loading,
        login,
        register,
        demoLogin,
        switchRoleMode,
        refreshUser,
        logout,
        authFetch,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside <AuthProvider>");
  }
  return ctx;
}
