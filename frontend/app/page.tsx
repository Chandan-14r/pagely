'use client';
import { useState, useCallback, useEffect } from 'react';
import UploadZone from '@/components/UploadZone';
import ControlPanel from '@/components/ControlPanel';
import PreviewPane from '@/components/PreviewPane';
import ErrorBanner from '@/components/ErrorBanner';
import { useGenerator } from '@/hooks/useGenerator';
import type { GenerateParams } from '@/types';

const DEFAULT_PARAMS: GenerateParams = {
  targetPages: 2,
  columns: 2,
  pageSize: 'A4',
  fixErrors: false,
  preset: 'none',
  groupSections: false,
  codeStyle: 'none',
  extractCodeOnly: false,
};

export default function Home() {
  const [file, setFile] = useState<File | null>(null);
  const [pastedText, setPastedText] = useState('');
  const [fileText, setFileText] = useState<string | null>(null);
  const [params, setParams] = useState<GenerateParams>(DEFAULT_PARAMS);
  const { state, result, error, generate, reset } = useGenerator();
  const [geminiAvailable, setGeminiAvailable] = useState(false);

  useEffect(() => {
    if (file) {
      const isText = file.type.startsWith('text/') || 
                     file.name.endsWith('.py') || 
                     file.name.endsWith('.js') || 
                     file.name.endsWith('.ts') || 
                     file.name.endsWith('.jsx') ||
                     file.name.endsWith('.tsx') ||
                     file.name.endsWith('.java') || 
                     file.name.endsWith('.cpp') || 
                     file.name.endsWith('.c') || 
                     file.name.endsWith('.h') || 
                     file.name.endsWith('.rs') ||
                     file.name.endsWith('.s') || 
                     file.name.endsWith('.asm') ||
                     file.name.endsWith('.md');
      if (isText) {
        const reader = new FileReader();
        reader.onload = (e) => {
          setFileText(e.target?.result as string || '');
        };
        reader.readAsText(file);
      } else {
        setFileText(null);
      }
    } else {
      setFileText(null);
    }
  }, [file]);

  useEffect(() => {
    fetch('http://localhost:8000/api/health')
      .then((res) => res.json())
      .then((data) => {
        if (data && data.gemini_available) {
          setGeminiAvailable(true);
        }
      })
      .catch((err) => {
        console.error('Failed to check health / Gemini availability:', err);
      });
  }, []);


  const hasInput = !!(file || pastedText.trim());
  const isGenerating = state === 'generating';

  const handleGenerate = useCallback(() => {
    if (!hasInput) return;
    generate(file, pastedText, params);
  }, [file, pastedText, params, hasInput, generate]);

  // One-click retry: update target pages and immediately re-generate
  const handleRetryWithPages = useCallback(
    (pages: number) => {
      const newParams = { ...params, targetPages: pages };
      setParams(newParams);
      generate(file, pastedText, newParams);
    },
    [file, pastedText, params, generate]
  );

  const handleDownload = useCallback(() => {
    if (!result?.pdfUrl) return;
    const a = document.createElement('a');
    a.href = result.pdfUrl;
    a.download = `pagely-${result.actualPages}p-${result.columns}col-${result.pageSize}.pdf`;
    a.click();
  }, [result]);

  return (
    <div className="app-shell">
      {/* ── Header ──────────────────────────────────────────────── */}
      <header className="app-header">
        <div className="app-logo">
          <div className="app-logo-icon">📃</div>
          <span className="app-logo-name">Pagely</span>
          <span className="app-logo-tag">MVP</span>
        </div>
        <div style={{ fontSize: 13, color: 'var(--text-3)', fontWeight: 500 }}>
          Dense · Bold · Print-Optimized
        </div>
      </header>

      {/* ── Left panel: upload + controls + errors ───────────────── */}
      <aside className="left-panel">
        <UploadZone
          file={file}
          pastedText={pastedText}
          onFile={setFile}
          onText={setPastedText}
          disabled={isGenerating}
        />

        <ControlPanel
          params={params}
          onChange={setParams}
          onGenerate={handleGenerate}
          disabled={!hasInput}
          generating={isGenerating}
          geminiAvailable={geminiAvailable}
        />

        {state === 'error' && error && (
          <ErrorBanner
            error={error}
            onRetryWithPages={handleRetryWithPages}
            onDismiss={reset}
          />
        )}
      </aside>

      {/* ── Right panel: PDF preview ─────────────────────────────── */}
      <main className="right-panel">
        <PreviewPane
          state={state}
          result={result}
          onDownload={handleDownload}
          inputText={fileText || pastedText}
          fileName={file ? file.name : null}
        />
      </main>
    </div>
  );
}
