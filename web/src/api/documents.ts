import { api, type Schemas } from "./client";

// The exact types the API accepts, taken from the generated contract.
type ContentType = Schemas["DocumentRequest"]["content_type"];

// The API accepts exactly these types. We pick the type from the file EXTENSION, because the
// browser's own guess differs between systems (a .csv is often "application/vnd.ms-excel" on
// Windows) and S3 only accepts the type the signed form was made for.
const TYPE_BY_EXTENSION: Record<string, ContentType> = {
  pdf: "application/pdf",
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  csv: "text/csv",
};
export const ACCEPT = Object.keys(TYPE_BY_EXTENSION).map((e) => `.${e}`).join(",");

// Same limit as the API (10 MiB). S3 enforces it for real; this just fails fast, before upload.
const MAX_BYTES = 10 * 1024 * 1024;

export type Outcome = { ok: true } | { ok: false; message: string };

function contentTypeOf(filename: string): ContentType | null {
  const dot = filename.lastIndexOf(".");
  if (dot < 0) return null;
  return TYPE_BY_EXTENSION[filename.slice(dot + 1).toLowerCase()] ?? null;
}

function explain(status: number): string {
  switch (status) {
    case 403:
      return "Only suppliers can upload documents.";
    case 404:
      return "Order not found.";
    case 422:
      return "That file name or type is not allowed.";
    case 503:
      return "Document storage is unavailable. Try again in a moment.";
    default:
      return `The API answered ${status}.`;
  }
}

// Step 1: ask OUR API for a signed upload form. Step 2: send the file straight to S3.
// The file's bytes never pass through our API.
export async function uploadDocument(orderId: string, file: File): Promise<Outcome> {
  const contentType = contentTypeOf(file.name);
  if (contentType === null) return { ok: false, message: "Allowed files: PDF, PNG, JPEG, CSV." };
  if (file.size === 0) return { ok: false, message: "That file is empty." };
  if (file.size > MAX_BYTES) return { ok: false, message: "Files can be at most 10 MB." };

  try {
    const { data, response } = await api.POST("/orders/{order_id}/documents", {
      params: { path: { order_id: orderId } },
      body: { filename: file.name, content_type: contentType },
    });
    if (!data) return { ok: false, message: explain(response.status) };

    // The signed fields must come first and the file LAST, or S3 refuses the form.
    const form = new FormData();
    for (const [name, value] of Object.entries(data.upload.fields)) form.append(name, value);
    form.append("file", file);
    const stored = await fetch(data.upload.url, { method: "POST", body: form });
    if (!stored.ok) {
      return { ok: false, message: "The storage refused the file (too large, or the link expired)." };
    }
    return { ok: true };
  } catch {
    // fetch throws on a network failure, and ALSO when the bucket's CORS rule does not allow us.
    return {
      ok: false,
      message: "Could not reach the storage. Is LocalStack running, and did you run init-bucket?",
    };
  }
}

// A signed download link lives 60 seconds. We ask for a fresh one on every click.
export async function downloadDocument(orderId: string, documentId: string): Promise<Outcome> {
  try {
    const { data, response } = await api.GET("/orders/{order_id}/documents/{document_id}/download", {
      params: { path: { order_id: orderId, document_id: documentId } },
    });
    if (!data) {
      return {
        ok: false,
        message: response.status === 409 ? "That file was never uploaded." : `The API answered ${response.status}.`,
      };
    }
    // Only follow real web links. The server's text is not trusted blindly.
    const url = new URL(data.url, window.location.href);
    if (url.protocol !== "http:" && url.protocol !== "https:") {
      return { ok: false, message: "Downloads are not available with the in-memory backend." };
    }
    // The link says "attachment", so the browser saves the file and stays on this page.
    window.location.assign(url.href);
    return { ok: true };
  } catch {
    return { ok: false, message: "No answer: is the API running on port 8000?" };
  }
}
