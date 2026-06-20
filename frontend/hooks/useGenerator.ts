'use client';
import { useState, useRef, useCallback } from 'react';
import type { AppState, GenerateParams, GenerateResult, ErrorResult } from '@/types';

export function useGenerator() {
  const [state, setState] = useState<AppState>('idle');
  const [result, setResult] = useState<GenerateResult | null>(null);
  const [error, setError] = useState<ErrorResult | null>(null);
  const prevBlobUrl = useRef<string | null>(null);

  const generate = useCallback(async (
    file: File | null,
    pastedText: string,
    params: GenerateParams
  ) => {
    // Revoke previous blob URL to prevent memory leak
    if (prevBlobUrl.current) {
      URL.revokeObjectURL(prevBlobUrl.current);
      prevBlobUrl.current = null;
    }

    setState('generating');
    setError(null);
    setResult(null);

    try {
      const formData = new FormData();
      if (file) {
        formData.append('file', file);
      }
      if (pastedText.trim()) {
        formData.append('text', pastedText);
      }
      formData.append('target_pages', String(params.targetPages));
      formData.append('columns', String(params.columns));
      formData.append('fix_errors', String(params.fixErrors));
      formData.append('page_size', params.pageSize);
      if (params.preset && params.preset !== 'none') {
        formData.append('preset', params.preset);
      }
      formData.append('group_sections', String(params.groupSections));
      formData.append('code_style', params.codeStyle);
      formData.append('extract_code_only', String(params.extractCodeOnly));

      const res = await fetch('http://localhost:8000/api/generate', {
        method: 'POST',
        body: formData,
        // Do NOT set Content-Type — browser sets multipart boundary automatically
      });

      if (!res.ok) {
        // Parse the JSON error response from FastAPI
        const errData = await res.json().catch(() => ({
          error: 'Unknown error',
          error_type: 'Unknown',
          min_pages: null,
        }));
        setError({
          message: errData.error || 'An error occurred.',
          errorType: errData.error_type || 'Unknown',
          minPages: errData.min_pages ?? null,
        });
        setState('error');
        return;
      }

      const blob = await res.blob();
      const pdfUrl = URL.createObjectURL(blob);
      prevBlobUrl.current = pdfUrl;

      const actualPages = parseInt(res.headers.get('X-Actual-Pages') || '0', 10);
      const warningsRaw = res.headers.get('X-Warnings');
      const warnings: string[] = warningsRaw ? JSON.parse(warningsRaw) : [];

      const originalBlocks = parseInt(res.headers.get('X-Original-Blocks') || '0', 10);
      const finalBlocks = parseInt(res.headers.get('X-Final-Blocks') || '0', 10);
      const originalLines = parseInt(res.headers.get('X-Original-Lines') || '0', 10);
      const finalLines = parseInt(res.headers.get('X-Final-Lines') || '0', 10);
      const summaryRaw = res.headers.get('X-Extraction-Summary');
      const extractionSummary = summaryRaw ? JSON.parse(summaryRaw) : undefined;

      setResult({
        pdfUrl,
        actualPages,
        warnings,
        targetPages: params.targetPages,
        columns: params.columns,
        pageSize: params.pageSize,
        originalBlocks,
        finalBlocks,
        originalLines,
        finalLines,
        extractionSummary,
      });
      setState('success');
    } catch (err) {
      setError({
        message:
          err instanceof Error
            ? err.message
            : 'Network error — is the backend running on port 8000?',
        errorType: 'NetworkError',
        minPages: null,
      });
      setState('error');
    }
  }, []);

  const reset = useCallback(() => {
    if (prevBlobUrl.current) {
      URL.revokeObjectURL(prevBlobUrl.current);
      prevBlobUrl.current = null;
    }
    setState('idle');
    setResult(null);
    setError(null);
  }, []);

  return { state, result, error, generate, reset };
}
