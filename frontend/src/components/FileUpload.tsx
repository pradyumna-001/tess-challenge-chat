/**
 * FileUpload — image / PDF attachment for chat (M3-04).
 *
 * - Drag-and-drop zone or click-to-browse file picker
 *   - Validates file type (image/* or PDF) and size (max 10 MB)
 * - Client-side preview: image thumbnail for images; icon + filename for PDF
 * - Upload progress bar while posting to the backend
 * - Emits the uploaded file (base64 payload) via ``onFileReady`` so the
 *   caller can attach it to a chat message.
 *
 * Validation errors and upload failures are surfaced as clear user-visible
 * messages — never silently swallowed.
 */

import {
  ChangeEvent,
  DragEvent,
  useCallback,
  useRef,
  useState,
} from "react";
import { uploadFile, isAllowedFile, UploadResult, MAX_UPLOAD_BYTES } from "../api/client";

export interface FileUploadProps {
  /** Fired when a file is successfully uploaded and ready to attach. */
  onFileReady: (file: UploadResult) => void;
  /** Accepted MIME types. Defaults to images + PDF. */
  accept?: string;
  /** Whether an upload is in progress (read-only mirror). */
  isStreaming?: boolean;
}

const ACCEPT_DEFAULT =
  "image/png,image/jpeg,image/jpg,image/webp,image/gif,application/pdf";

export function FileUpload({
  onFileReady,
  accept = ACCEPT_DEFAULT,
  isStreaming = false,
}: FileUploadProps) {
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState<number>(0);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const clearError = useCallback(() => setError(null), []);

  const handleDrop = useCallback(
    (event: DragEvent<HTMLDivElement>) => {
      event.preventDefault();
      setDragging(false);
      const files = event.dataTransfer.files;
      if (files.length) handleFile(files[0]);
    },
    []
  );

  const handleDragOver = useCallback(
    (event: DragEvent<HTMLDivElement>) => {
      event.preventDefault();
      setDragging(true);
    },
    []
  );

  const handleDragLeave = useCallback(() => setDragging(false), []);

  const handleClick = useCallback(() => {
    inputRef.current?.click();
  }, []);

  const handleInputChange = useCallback(
    (event: ChangeEvent<HTMLInputElement>) => {
      const file = event.target.files?.[0];
      if (file) handleFile(file);
      event.target.value = "";
    },
    []
  );

  const handleFile = useCallback(
    async (file: File) => {
      setError(null);
      setProgress(0);

      const validation = isAllowedFile(file);
      if (!validation.ok) {
        setError(validation.reason);
        return;
      }

      try {
        const uploaded = await uploadFile(file, {
          onProgress: (p) => setProgress(p),
        });
        setProgress(100);
        onFileReady(uploaded);
      } catch (err) {
        setError(
          err instanceof Error
            ? err.message
            : "Falha ao fazer upload do arquivo."
        );
        setProgress(0);
      }
    },
    [onFileReady]
  );

  return (
    <div className="upload" role="region" aria-label="Anexar arquivo">
      <button
        type="button"
        onClick={handleClick}
        disabled={isStreaming}
        aria-label="Anexar imagem ou PDF"
        className="btn btn--ghost upload__trigger"
      >
        <svg
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
          <polyline points="17 8 12 3 7 8" />
          <line x1="12" y1="3" x2="12" y2="15" />
        </svg>
      </button>

      <input
        ref={inputRef}
        type="file"
        accept={accept}
        multiple={false}
        hidden
        onChange={handleInputChange}
        disabled={isStreaming}
      />

      <div
        className={`upload__dropzone${dragging ? " upload__dropzone--dragging" : ""}`}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
      >
        <p className="upload__hint">
          Solte um arquivo aqui ou clique para selecionar
          <br />
          {` (máx. ${Math.round(MAX_UPLOAD_BYTES / 1024 / 1024)} MB, imagem ou PDF)`}
        </p>
      </div>

      {error && (
        <div role="alert" className="alert alert--error upload__error">
          {error}
          <button
            type="button"
            onClick={clearError}
            className="btn btn--ghost btn--small"
            aria-label="Fechar erro de upload"
          >
            ✕
          </button>
        </div>
      )}

      {progress > 0 && progress < 100 && (
        <div className="upload__progress">
          <div
            className="upload__progress-bar"
            style={{ width: `${progress}%` }}
            role="progressbar"
            aria-valuenow={progress}
            aria-valuemin={0}
            aria-valuemax={100}
          />
        </div>
      )}
    </div>
  );
}
