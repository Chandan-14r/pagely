'use client';
import type { AppState, GenerateResult } from '@/types';

interface Props {
  state: AppState;
  result: GenerateResult | null;
  onDownload: () => void;
  inputText: string;
  fileName: string | null;
}

interface Block {
  type: 'heading' | 'paragraph' | 'code' | 'list_item';
  content: string;
  level?: number;
}

function parseTextToBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  const lines = text.split('\n');
  let currentPara: string[] = [];
  let inCode = false;
  let codeLines: string[] = [];

  for (let line of lines) {
    const trimmed = line.trim();
    if (trimmed.startsWith('```')) {
      if (inCode) {
        if (codeLines.length) {
          blocks.push({ type: 'code', content: codeLines.join('\n') });
        }
        codeLines = [];
        inCode = false;
      } else {
        if (currentPara.length) {
          blocks.push({ type: 'paragraph', content: currentPara.join(' ') });
          currentPara = [];
        }
        inCode = true;
      }
    } else if (inCode) {
      codeLines.push(line);
    } else if (trimmed.startsWith('#')) {
      if (currentPara.length) {
        blocks.push({ type: 'paragraph', content: currentPara.join(' ') });
        currentPara = [];
      }
      const match = line.match(/^(#{1,6})\s(.*)$/);
      if (match) {
        blocks.push({ type: 'heading', level: match[1].length, content: match[2] });
      } else {
        blocks.push({ type: 'heading', level: 1, content: trimmed.replace(/^#+\s*/, '') });
      }
    } else if (trimmed.startsWith('-') || trimmed.startsWith('*') || /^\d+\.\s/.test(trimmed)) {
      if (currentPara.length) {
        blocks.push({ type: 'paragraph', content: currentPara.join(' ') });
        currentPara = [];
      }
      const content = trimmed.replace(/^[-*\d.]\s*/, '');
      blocks.push({ type: 'list_item', content });
    } else if (!trimmed) {
      if (currentPara.length) {
        blocks.push({ type: 'paragraph', content: currentPara.join(' ') });
        currentPara = [];
      }
    } else {
      currentPara.push(trimmed);
    }
  }

  if (currentPara.length) {
    blocks.push({ type: 'paragraph', content: currentPara.join(' ') });
  }
  if (inCode && codeLines.length) {
    blocks.push({ type: 'code', content: codeLines.join('\n') });
  }

  return blocks.filter(b => b.content.trim());
}

export default function PreviewPane({ state, result, onDownload, inputText, fileName }: Props) {
  if (state === 'idle' || state === 'error') {
    return (
      <div className="preview-placeholder fade-in">
        <div className="preview-placeholder-icon">📃</div>
        <div className="preview-placeholder-title">Your PDF will appear here</div>
        <div className="preview-placeholder-sub">
          Upload a document or paste text, set your target page count, then click{' '}
          <strong style={{ color: 'var(--accent-light)' }}>Generate PDF</strong>.
        </div>
      </div>
    );
  }

  if (state === 'generating') {
    return (
      <div className="preview-loading fade-in">
        <div className="preview-loading-ring" />
        <div className="preview-loading-text">Calculating layout…</div>
        <div className="preview-loading-sub">
          Binary search on compression factor · Fitting blocks to page count
        </div>
      </div>
    );
  }

  if (state === 'success' && result) {
    const matched = result.actualPages === result.targetPages;
    return (
      <div className="preview-success fade-in" style={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
        {/* Toolbar */}
        <div className="preview-toolbar">
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <div className="summary-chip">
              <div className="summary-dot" />
              <span>
                Target: <strong>{result.targetPages}p</strong>
              </span>
              <span className="divider">·</span>
              <span>
                Actual: <strong>{result.actualPages}p</strong>
              </span>
              <span className="divider">·</span>
              <span>{result.columns}-col</span>
              <span className="divider">·</span>
              <span>{result.pageSize}</span>
              {!matched && (
                <span style={{ color: 'var(--warning)', marginLeft: 4 }}>⚠</span>
              )}
            </div>

            {/* V2 Stats */}
            {(result.originalBlocks !== undefined || result.originalLines !== undefined) && (
              <div className="summary-chip" style={{ borderStyle: 'dashed', borderColor: 'var(--accent-light)' }}>
                <span>Blocks: <strong>{result.originalBlocks}</strong> ➔ <strong>{result.finalBlocks}</strong></span>
                <span className="divider">|</span>
                <span>Lines: <strong>{result.originalLines}</strong> ➔ <strong>{result.finalLines}</strong></span>
              </div>
            )}
          </div>
          <button
            id="download-btn"
            className="btn-download"
            onClick={onDownload}
            type="button"
          >
            ⬇ Download PDF
          </button>
        </div>

        {/* Warnings */}
        {result.warnings.length > 0 && (
          <div className="warning-list">
            {result.warnings.map((w, i) => (
              <div key={i} className="warning-item">
                ⚠️ {w}
              </div>
            ))}
          </div>
        )}

        {/* Extraction Summary */}
        {result.extractionSummary && (
          <div
            style={{
              background: 'rgba(124, 58, 237, 0.08)',
              border: '1px solid rgba(124, 58, 237, 0.25)',
              borderRadius: 'var(--radius-sm)',
              padding: '12px 16px',
              display: 'flex',
              flexDirection: 'column',
              gap: 8,
              fontSize: 12,
            }}
          >
            <div style={{ fontWeight: 600, color: 'var(--accent-light)', display: 'flex', alignItems: 'center', gap: 6 }}>
              <span>✨ Code Extraction Summary</span>
            </div>
            <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', color: 'var(--text-2)' }}>
              <span>📝 Extracted: <strong>{result.extractionSummary.code_blocks}</strong> code blocks ({result.extractionSummary.languages.map(l => l.toUpperCase()).join(', ') || 'unknown language'})</span>
              <span className="divider">·</span>
              <span>📈 Lines: <strong>{result.extractionSummary.lines}</strong> lines of code</span>
              {(result.extractionSummary.dropped_prose > 0 || result.extractionSummary.dropped_headings > 0) && (
                <>
                  <span className="divider">·</span>
                  <span style={{ color: 'var(--warning)' }}>
                    🗑️ Dropped: <strong>{result.extractionSummary.dropped_prose}</strong> prose blocks and <strong>{result.extractionSummary.dropped_headings}</strong> headings
                  </span>
                </>
              )}
            </div>
          </div>
        )}

        {/* Split Screen Layout */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.2fr', gap: 20, flex: 1, minHeight: 0, marginTop: 8 }}>
          {/* Left: Input Structure Viewer */}
          <div
            style={{
              background: 'var(--surface-2)',
              border: '1px solid var(--border)',
              borderRadius: 'var(--radius)',
              padding: 16,
              overflowY: 'auto',
              display: 'flex',
              flexDirection: 'column',
              gap: 12,
            }}
          >
            {fileName && (
              <div style={{ fontSize: 11, color: 'var(--text-2)', display: 'flex', alignItems: 'center', gap: 6, borderBottom: '1px solid var(--border)', paddingBottom: 8 }}>
                <span>📄 File: <strong>{fileName}</strong></span>
              </div>
            )}
            {fileName && !inputText ? (
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', flex: 1, color: 'var(--text-3)', textAlign: 'center', gap: 8, padding: 20 }}>
                <span style={{ fontSize: 32 }}>📦</span>
                <span style={{ fontSize: 13, fontWeight: 500, color: 'var(--text-2)' }}>Binary Document (DOCX/PDF)</span>
                <span style={{ fontSize: 11 }}>Original layout parsed and formatted directly on the backend.</span>
              </div>
            ) : (
              <div>
                <div className="card-label" style={{ marginBottom: 8 }}>Parsed Block Structure</div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {parseTextToBlocks(inputText).map((b, i) => {
                    let badgeColor = 'var(--accent-glow)';
                    let badgeText = b.type.toUpperCase();
                    if (b.type === 'heading') {
                      badgeColor = 'rgba(139, 92, 246, 0.15)';
                      badgeText = `H${b.level || 1}`;
                    } else if (b.type === 'code') {
                      badgeColor = 'rgba(99, 102, 241, 0.15)';
                      badgeText = 'CODE';
                    } else if (b.type === 'list_item') {
                      badgeColor = 'rgba(16, 185, 129, 0.15)';
                      badgeText = 'LIST';
                    }

                    return (
                      <div
                        key={i}
                        style={{
                          background: 'var(--surface-3)',
                          border: '1px solid var(--border)',
                          borderRadius: 'var(--radius-sm)',
                          padding: '10px 12px',
                          display: 'flex',
                          flexDirection: 'column',
                          gap: 6,
                          fontSize: 12,
                        }}
                      >
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <span
                            style={{
                              background: badgeColor,
                              color: 'var(--text)',
                              fontSize: 9,
                              fontWeight: 700,
                              padding: '2px 6px',
                              borderRadius: 4,
                              border: '1px solid var(--border)',
                            }}
                          >
                            {badgeText}
                          </span>
                          <span style={{ color: 'var(--text-3)', fontSize: 10 }}>Block #{i + 1}</span>
                        </div>
                        <pre
                          style={{
                            margin: 0,
                            whiteSpace: 'pre-wrap',
                            fontFamily: b.type === 'code' ? 'var(--font-mono, monospace)' : 'inherit',
                            color: b.type === 'code' ? 'var(--text-2)' : 'var(--text)',
                            maxHeight: 120,
                            overflowY: 'auto',
                            fontSize: b.type === 'code' ? 11 : 12,
                            padding: 0,
                            background: 'transparent',
                            border: 'none',
                          }}
                        >
                          {b.content}
                        </pre>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          {/* Right: PDF preview */}
          <iframe
            id="preview-iframe"
            src={result.pdfUrl}
            className="preview-iframe"
            title="PDF Preview"
            style={{ width: '100%', height: '100%' }}
          />
        </div>
      </div>
    );
  }

  return null;
}
