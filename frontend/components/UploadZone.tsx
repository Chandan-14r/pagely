'use client';
import { useCallback, useState } from 'react';
import { useDropzone } from 'react-dropzone';

interface Props {
  file: File | null;
  pastedText: string;
  onFile: (f: File | null) => void;
  onText: (t: string) => void;
  disabled?: boolean;
}

export default function UploadZone({ file, pastedText, onFile, onText, disabled }: Props) {
  const [showPaste, setShowPaste] = useState(false);

  const onDrop = useCallback(
    (accepted: File[]) => {
      if (accepted[0]) {
        onFile(accepted[0]);
        onText('');
      }
    },
    [onFile, onText]
  );

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: {
      'application/pdf': ['.pdf'],
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx'],
      'text/plain': ['.txt'],
      'text/markdown': ['.md'],
      'text/x-python': ['.py'],
      'application/javascript': ['.js'],
      'text/typescript': ['.ts'],
      'text/x-c': ['.c', '.cpp', '.h'],
    },
    maxFiles: 1,
    maxSize: 20 * 1024 * 1024,
    disabled: disabled || showPaste,
    noClick: showPaste,
    noDrag: showPaste,
  });

  const clearFile = (e: React.MouseEvent) => {
    e.stopPropagation();
    onFile(null);
  };

  const formatSize = (bytes: number) =>
    bytes < 1024 * 1024
      ? `${(bytes / 1024).toFixed(0)} KB`
      : `${(bytes / 1024 / 1024).toFixed(1)} MB`;

  return (
    <div className="card" style={{ padding: '16px' }}>
      <div className="card-label">Document Input</div>

      {!showPaste && (
        <div
          {...getRootProps()}
          className={`upload-zone${isDragActive ? ' drag-active' : ''}${file ? ' has-file' : ''}`}
        >
          <input {...getInputProps()} id="file-input" />

          {file ? (
            <>
              <div className="upload-icon">📄</div>
              <div className="file-badge">
                <span>📎</span>
                <span className="file-badge-name">{file.name}</span>
                <span className="file-badge-size">{formatSize(file.size)}</span>
                <button
                  className="file-badge-clear"
                  onClick={clearFile}
                  aria-label="Remove file"
                  type="button"
                >
                  ×
                </button>
              </div>
              <div className="upload-subtitle">Click or drop to replace</div>
            </>
          ) : (
            <>
              <div className="upload-icon">{isDragActive ? '✨' : '⬆️'}</div>
              <div className="upload-title">
                {isDragActive ? 'Drop it!' : 'Drop a file here'}
              </div>
              <div className="upload-subtitle">
                PDF, DOCX, TXT, MD, or code files · Max 20 MB
              </div>
            </>
          )}
        </div>
      )}

      <label
        className="paste-toggle"
        style={{ marginTop: showPaste ? 0 : 12 }}
      >
        <input
          type="checkbox"
          checked={showPaste}
          onChange={(e) => {
            setShowPaste(e.target.checked);
            if (e.target.checked) onFile(null);
            else onText('');
          }}
          disabled={disabled}
        />
        Paste text / code instead
      </label>

      {showPaste && (
        <textarea
          className="paste-textarea"
          placeholder="Paste your text, code, or Markdown here..."
          value={pastedText}
          onChange={(e) => onText(e.target.value)}
          disabled={disabled}
          rows={8}
          id="paste-textarea"
        />
      )}
    </div>
  );
}
