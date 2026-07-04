"use client";

import { createContext, useContext, useEffect, useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import { api, tokenStore, type AuthResult } from "@/lib/api";

interface User {
  id: string;
  email: string;
  full_name: string;
}

interface AuthState {
  user: User | null;
  workspaceId: string | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, fullName: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [workspaceId, setWorkspaceId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const router = useRouter();

  useEffect(() => {
    const token = tokenStore.get();
    if (!token) {
      setLoading(false);
      return;
    }
    api
      .me()
      .then((u) => setUser(u))
      .catch(() => tokenStore.clear())
      .finally(() => setLoading(false));
  }, []);

  const apply = useCallback((res: AuthResult) => {
    tokenStore.set(res.tokens.access_token, res.tokens.refresh_token);
    setUser(res.user);
    setWorkspaceId(res.workspace_id);
  }, []);

  const login = useCallback(
    async (email: string, password: string) => {
      apply(await api.login({ email, password }));
      router.push("/dashboard");
    },
    [apply, router],
  );

  const register = useCallback(
    async (email: string, password: string, fullName: string) => {
      apply(await api.register({ email, password, full_name: fullName }));
      router.push("/dashboard");
    },
    [apply, router],
  );

  const logout = useCallback(() => {
    tokenStore.clear();
    setUser(null);
    setWorkspaceId(null);
    router.push("/login");
  }, [router]);

  return (
    <AuthContext.Provider value={{ user, workspaceId, loading, login, register, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
