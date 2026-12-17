import createClient from "openapi-fetch";
import type { paths } from "./schema";

// `paths` is generated from the API's OpenAPI file (npm run gen:api). Every call below is
// checked by the compiler: a wrong URL, a missing field or a wrong response shape is a build error.
//
// "/api" is not a real API path: the Vite dev server forwards it to the backend (see
// vite.config.ts). The browser only ever talks to one origin, so the API needs no CORS setup.
export const api = createClient<paths>({ baseUrl: "/api" });
