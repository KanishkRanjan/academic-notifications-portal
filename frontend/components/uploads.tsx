"use client";
import { useEffect, useState } from "react";
import { z } from "zod";
import { FileText, RefreshCw, Trash2 } from "lucide-react";
import { api, okSchema, upload } from "../lib/api";
import { uploadStatusSchema } from "../lib/uploads";
import { moment } from "../lib/reports";
import { FileField } from "./interaction";

const labels = {
  quarantined: "Waiting for scan",
  scanning: "Scanning",
  clean: "Scan passed",
  bypassed: "Scan skipped",
  rejected: "File rejected",
  error: "Scan failed",
};
const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "The request failed.";

export function UploadStatus({
  id,
  removable = false,
  changed,
}: {
  id: string;
  removable?: boolean;
  changed?: () => Promise<void>;
}) {
  const [record, setRecord] = useState<z.infer<
    typeof uploadStatusSchema
  > | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function refresh() {
    setRecord(await api(`files/${id}/status`, uploadStatusSchema));
  }
  useEffect(() => {
    setRecord(null);
    setError("");
    void refresh().catch((e) => setError(errorText(e)));
  }, [id]);
  async function action(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="upload-status" aria-label="File scanning status">
      {record ? (
        <>
          <div className="upload-status-heading">
            <FileText size={18} />
            <strong>{record.filename}</strong>
            <span
              className={`badge ${record.scan === "clean" ? "green" : "purple"}`}
            >
              {labels[record.scan]}
            </span>
          </div>
          <p className="fine-print">{record.detail}</p>
          {record.scanned_at && (
            <p className="fine-print">
              Checked {moment(record.scanned_at)}. A scan reduces risk; it does
              not guarantee a harmless file.
            </p>
          )}
        </>
      ) : (
        <p className="fine-print">Loading scan status…</p>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <div className="upload-status-actions">
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={() =>
            void action(async () => {
              await refresh();
              await changed?.();
            })
          }
        >
          <RefreshCw size={14} />
          Refresh scan status
        </button>
        {record?.can_retry && (
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={() =>
              void action(async () => {
                await api(`files/${id}/retry`, okSchema, {});
                await refresh();
                await changed?.();
              })
            }
          >
            Retry scan
          </button>
        )}
        {record &&
          ["clean", "bypassed"].includes(record.scan) &&
          !record.removed && (
            <a
              className="button"
              href={`/api/files/${id}`}
              target="_blank"
              rel="noreferrer"
            >
              Open file
            </a>
          )}
        {removable && (
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={() =>
              void action(async () => {
                await api(`files/${id}/remove`, okSchema, {});
                if (changed) await changed();
              })
            }
          >
            <Trash2 size={14} />
            Remove from draft
          </button>
        )}
      </div>
    </div>
  );
}

export function ResponseUpload({
  labelId,
  versionId,
  value,
  disabled,
  onChange,
  onBusyChange,
}: {
  labelId: string;
  versionId?: number;
  value: unknown;
  disabled: boolean;
  onChange: (value: string) => void;
  onBusyChange?: (busy: boolean) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <div className="upload-area">
      <FileField
        chosen={busy ? "Uploading…" : value ? "File added" : ""}
        aria-labelledby={labelId}
        disabled={disabled || busy || !versionId}
        accept=".pdf,.png,.jpg,.jpeg,.docx,.xlsx"
        onChange={async (e) => {
          const input = e.currentTarget;
          const selected = input.files?.[0];
          if (!selected || !versionId) return;
          setBusy(true);
          onBusyChange?.(true);
          onChange("");
          setError("");
          try {
            const result = await upload(`forms/${versionId}/upload`, selected);
            onChange(result.id);
          } catch (e) {
            setError(errorText(e));
          } finally {
            setBusy(false);
            onBusyChange?.(false);
            input.value = "";
          }
        }}
      />
      <small>
        PDF, image, Word or Excel, 10 MB at most. Send the form once the file
        has passed its scan.
      </small>
      {busy && <p role="status">Uploading securely…</p>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {typeof value === "string" && value && (
        <UploadStatus key={value} id={value} />
      )}
    </div>
  );
}
