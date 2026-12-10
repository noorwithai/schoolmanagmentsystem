import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, refreshAccessToken, tokenStore } from "./api";

export type Me = {
  id: number;
  username: string;
  full_name: string;
  email: string | null;
  must_change_password: boolean;
  roles: string[];
  permissions: string[];
  campus: { id: number; name: string; code: string };
  campuses: { id: number; name: string; code: string }[];
  school: { name: string; name_ur: string | null; logo_url: string | null; currency: string; theme_color: string; date_format: string };
};

type AuthCtx = {
  me: Me | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<Me>;
  logout: () => Promise<void>;
  reload: () => Promise<void>;
  can: (...perms: string[]) => boolean;
  switchCampus: (id: number) => Promise<void>;
};

const Ctx = createContext<AuthCtx | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const qc = useQueryClient();

  const loadMe = useCallback(async () => {
    const data = await api<Me>("/auth/me");
    setMe(data);
    if (data.school.theme_color && !localStorage.getItem("sms.accent")) {
      document.documentElement.dataset.accent = data.school.theme_color;
    }
    return data;
  }, []);

  useEffect(() => {
    tokenStore.onAuthLost(() => {
      setMe(null);
      qc.clear();
    });
    // restore a session from the refresh cookie, if any
    refreshAccessToken()
      .then(async (ok) => {
        if (ok) await loadMe();
      })
      .catch(() => undefined)
      .finally(() => setLoading(false));
  }, [loadMe, qc]);

  const login = useCallback(
    async (username: string, password: string) => {
      const res = await api<{ access_token: string }>("/auth/login", { body: { username, password } });
      tokenStore.set(res.access_token);
      return loadMe();
    },
    [loadMe],
  );

  const logout = useCallback(async () => {
    try {
      await api("/auth/logout", { method: "POST" });
    } finally {
      tokenStore.set(null);
      tokenStore.setCampus(null);
      setMe(null);
      qc.clear();
    }
  }, [qc]);

  const switchCampus = useCallback(
    async (id: number) => {
      tokenStore.setCampus(id);
      qc.clear();
      await loadMe();
    },
    [loadMe, qc],
  );

  const can = useCallback((...perms: string[]) => !!me && perms.every((p) => me.permissions.includes(p)), [me]);

  return (
    <Ctx.Provider value={{ me, loading, login, logout, reload: async () => void (await loadMe()), can, switchCampus }}>
      {children}
    </Ctx.Provider>
  );
}

export function useAuth() {
  const c = useContext(Ctx);
  if (!c) throw new Error("AuthProvider missing");
  return c;
}
