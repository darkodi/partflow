// The login token lives here, in a plain variable: in memory only.
//
// Why not localStorage? Anything stored there can be read by any script running on the page,
// so one injected script (XSS) could steal the token. A variable inside this module is out of
// reach of other scripts' simple lookups. The price: a page refresh forgets the token, so you
// sign in again. For a tool that handles purchase orders, that is the right trade.
let token: string | null = null;
let onExpired: (() => void) | null = null;

export const getToken = (): string | null => token;
export const setToken = (value: string | null): void => {
  token = value;
};

// The app registers one function here; the client calls it when the server says "401".
export const setOnExpired = (callback: (() => void) | null): void => {
  onExpired = callback;
};
export const notifyExpired = (): void => onExpired?.();
