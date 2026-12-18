import createClient, { type Middleware } from "openapi-fetch";
import type { components, paths } from "./schema";
import { getToken, notifyExpired, setToken } from "./session";

// `paths` is generated from the API's OpenAPI file (npm run gen:api). Every call below is
// checked by the compiler: a wrong URL, a missing field or a wrong response shape is a build error.
//
// "/api" is not a real API path: the Vite dev server forwards it to the backend (see
// vite.config.ts). The browser only ever talks to one origin, so the API needs no CORS setup.
export const api = createClient<paths>({ baseUrl: "/api" });

// Middleware = code that runs on EVERY call, so no screen has to remember the token.
const auth: Middleware = {
  onRequest({ request }) {
    const token = getToken();
    if (token) request.headers.set("Authorization", `Bearer ${token}`);
    return request;
  },
  onResponse({ response }) {
    // 401 while we HOLD a token = it expired (or was revoked). A failed login has no token yet,
    // so it does not trigger this.
    if (response.status === 401 && getToken()) {
      setToken(null);
      notifyExpired();
    }
    return undefined;
  },
};
api.use(auth);

// Handy names for the shapes the API sends, taken from the generated types.
export type Schemas = components["schemas"];
export type Me = Schemas["MeResponse"];
export type Order = Schemas["OrderResponse"];
export type Shipment = Schemas["ShipmentResponse"];
export type AuditEvent = Schemas["AuditEventResponse"];
