import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import * as api from './api.js';

const AuthContext = createContext(null);
export const useAuth = () => useContext(AuthContext);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const clear = useCallback(() => setUser(null), []);

  useEffect(() => {
    api.setUnauthorizedHandler(clear);
    let cancelled = false;
    (async () => {
      // A free-tier server may be asleep: keep retrying instead of showing an error.
      for (let attempt = 0; attempt < 24 && !cancelled; attempt++) {
        try {
          const { user } = await api.getMe();
          if (!cancelled) setUser(user);
          break;
        } catch (err) {
          if (err.status === 401) break;
          await new Promise((resolve) => setTimeout(resolve, 4000));
        }
      }
      if (!cancelled) setLoading(false);
    })();
    return () => {
      cancelled = true;
    };
  }, [clear]);

  const value = useMemo(
    () => ({
      user,
      loading,
      login: async (email, password) => setUser((await api.login(email, password)).user),
      changePassword: async (currentPassword, newPassword) => {
        await api.changePassword(currentPassword, newPassword);
        setUser((await api.getMe()).user);
      },
      logout: async () => {
        await api.logout().catch(() => {});
        setUser(null);
      },
    }),
    [user, loading]
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
