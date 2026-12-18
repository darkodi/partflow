import { useCallback, useState, type FormEvent } from "react";
import { ACCEPT, downloadDocument, uploadDocument } from "../api/documents";
import { api } from "../api/client";
import { load, useLoad } from "../load";
import { Async } from "./Async";

export function DocumentsPanel(props: { orderId: string; canUpload: boolean }) {
  const { orderId } = props;
  const fetchDocuments = useCallback(
    () => load(api.GET("/orders/{order_id}/documents", { params: { path: { order_id: orderId } } })),
    [orderId],
  );
  const [documents, reload] = useLoad(fetchDocuments);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  const upload = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    if (!file) return;
    setBusy(true);
    setMessage(null);
    const result = await uploadDocument(orderId, file);
    setBusy(false);
    if (result.ok) {
      setMessage({ kind: "ok", text: "Uploaded." });
      setFile(null);
      form.reset(); // clears the file picker
      reload();
    } else {
      setMessage({ kind: "error", text: result.message });
    }
  };

  const download = async (documentId: string) => {
    const result = await downloadDocument(orderId, documentId);
    if (!result.ok) setMessage({ kind: "error", text: result.message });
  };

  return (
    <>
      <h3>Documents</h3>
      <Async result={documents}>
        {(list) =>
          list.length === 0 ? (
            <p className="muted">No documents yet.</p>
          ) : (
            <ul>
              {list.map((d) => (
                <li key={d.id}>
                  {d.filename} <span className="muted">{new Date(d.created_at).toLocaleString()}</span>{" "}
                  <button className="link" onClick={() => void download(d.id)}>download</button>
                </li>
              ))}
            </ul>
          )
        }
      </Async>
      {props.canUpload && (
        <form onSubmit={(e) => void upload(e)}>
          <label>
            Attach a document (PDF, PNG, JPEG or CSV, up to 10 MB)
            <input
              type="file"
              accept={ACCEPT}
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </label>
          <button type="submit" disabled={busy || file === null}>{busy ? "Uploading…" : "Upload"}</button>
        </form>
      )}
      {message && <p className={message.kind === "ok" ? "ok" : "error"}>{message.text}</p>}
    </>
  );
}
