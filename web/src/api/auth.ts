import { api, type Me } from "./client";
import { setToken } from "./session";

export type SignIn = { ok: true; me: Me } | { ok: false; message: string };

export async function signIn(email: string, password: string): Promise<SignIn> {
  try {
    const login = await api.POST("/auth/login", { body: { email, password } });
    if (!login.data) {
      // One message for "no such email" and "wrong password": the API does the same.
      if (login.response.status === 401) return { ok: false, message: "Wrong email or password." };
      if (login.response.status === 422) return { ok: false, message: "Check what you typed." };
      return { ok: false, message: `The API answered ${login.response.status}.` };
    }
    setToken(login.data.access_token);
    const me = await api.GET("/auth/me");
    if (!me.data) {
      setToken(null);
      return { ok: false, message: "Signed in, but could not read your profile." };
    }
    return { ok: true, me: me.data };
  } catch {
    return { ok: false, message: "No answer: is the API running on port 8000?" };
  }
}

export function signOut(): void {
  setToken(null); // forgetting the token IS signing out: nothing is stored anywhere else
}
