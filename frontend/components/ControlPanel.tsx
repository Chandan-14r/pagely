'use client';
import type { GenerateParams } from '@/types';

interface Props {
  params: GenerateParams;
  onChange: (p: GenerateParams) => void;
  onGenerate: () => void;
  disabled?: boolean;
  generating?: boolean;
  geminiAvailable?: boolean;
}

export default function ControlPanel({
  params,
  onChange,
  onGenerate,
  disabled,
  generating,
  geminiAvailable = false,
}: Props) {
  const set = (partial: Partial<GenerateParams>) => {
    const next = { ...params, ...partial };
    // Clear preset if columns or pageSize is explicitly set
    if (partial.columns !== undefined || partial.pageSize !== undefined) {
      next.preset = 'none';
    }
    onChange(next);
  };

  const handlePresetChange = (p: 'none' | 'exam_cram' | 'readable') => {
    if (p === 'exam_cram') {
      onChange({
        ...params,
        preset: 'exam_cram',
        columns: 3,
        pageSize: 'A4',
      });
    } else if (p === 'readable') {
      onChange({
        ...params,
        preset: 'readable',
        columns: 1,
      });
    } else {
      onChange({
        ...params,
        preset: 'none',
      });
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>

      {/* ── Page count ──────────────────────────────────────────── */}
      <div className="card">
        <div className="card-label">Target Page Count</div>
        <div className="page-count-display">{params.targetPages}</div>
        <div className="page-count-label">pages</div>
        <input
          type="range"
          className="slider"
          min={1}
          max={20}
          step={1}
          value={params.targetPages}
          onChange={(e) => set({ targetPages: Number(e.target.value) })}
          disabled={disabled}
          id="page-count-slider"
        />
        <input
          type="number"
          className="number-input"
          min={1}
          max={20}
          value={params.targetPages}
          onChange={(e) => {
            const v = Math.min(20, Math.max(1, Number(e.target.value) || 1));
            set({ targetPages: v });
          }}
          disabled={disabled}
          id="page-count-number"
        />
      </div>

      {/* ── Layout Presets ──────────────────────────────────────── */}
      <div className="card">
        <div className="card-label">Layout Preset</div>
        <div className="pill-group">
          {(['none', 'exam_cram', 'readable'] as const).map((p) => {
            let label = '⚙️ Custom';
            if (p === 'exam_cram') label = '⚡ Exam Cram';
            if (p === 'readable') label = '📖 Readable';
            return (
              <button
                key={p}
                id={`preset-${p}`}
                className={`pill${params.preset === p ? ' active' : ''}`}
                onClick={() => handlePresetChange(p)}
                disabled={disabled}
                type="button"
              >
                {label}
              </button>
            );
          })}
        </div>
      </div>

      {/* ── Layout options ──────────────────────────────────────── */}
      <div className="card">
        <div className="card-label">Columns</div>
        <div className="pill-group">
          {([1, 2, 3] as const).map((c) => (
            <button
              key={c}
              id={`col-${c}`}
              className={`pill${params.columns === c ? ' active' : ''}`}
              onClick={() => set({ columns: c })}
              disabled={disabled}
              type="button"
            >
              {c} {c === 1 ? 'column' : 'columns'}
            </button>
          ))}
        </div>

        <div className="card-label" style={{ marginTop: 16 }}>Page Size</div>
        <div className="pill-group">
          {(['A4', 'Letter'] as const).map((ps) => (
            <button
              key={ps}
              id={`size-${ps}`}
              className={`pill${params.pageSize === ps ? ' active' : ''}`}
              onClick={() => set({ pageSize: ps })}
              disabled={disabled}
              type="button"
            >
              {ps === 'A4' ? '📐 A4' : '📄 Letter'}
            </button>
          ))}
        </div>

        {/* Section Grouping toggle */}
        <div className="toggle-row" style={{ marginTop: 16 }}>
          <div className="toggle-label">
            <span className="toggle-label-text">Group Prose & Code</span>
            <span className="toggle-label-sub">
              Notes at top, code listings below
            </span>
          </div>
          <label className="toggle-switch">
            <input
              type="checkbox"
              checked={params.groupSections}
              onChange={(e) => set({ groupSections: e.target.checked })}
              disabled={disabled}
            />
            <span className="toggle-track" style={{ cursor: disabled ? 'not-allowed' : 'pointer' }} />
          </label>
        </div>
        {params.groupSections && (
          <div style={{ fontSize: 11, color: 'var(--success)', marginTop: 4, fontWeight: 500 }}>
            🟢 View: Grouped (Notes → Code)
          </div>
        )}

        {/* Extract Code Only toggle */}
        <div className="toggle-row">
          <div className="toggle-label">
            <span className="toggle-label-text">Extract Code Only</span>
            <span className="toggle-label-sub">
              Filter document to code blocks only
            </span>
          </div>
          <label className="toggle-switch">
            <input
              type="checkbox"
              checked={params.extractCodeOnly}
              onChange={(e) => set({ extractCodeOnly: e.target.checked })}
              disabled={disabled}
            />
            <span className="toggle-track" style={{ cursor: disabled ? 'not-allowed' : 'pointer' }} />
          </label>
        </div>

        {/* Fix errors toggle */}
        <div className="toggle-row">
          <div className="toggle-label">
            <span className="toggle-label-text">Fix Errors (AI)</span>
            <span className="toggle-label-sub">
              {geminiAvailable ? 'Fix bugs & typos using Gemini' : 'Set GEMINI_API_KEY to enable'}
            </span>
          </div>
          <label
            className="toggle-switch"
            title={geminiAvailable ? 'Enable AI error fixing' : 'Set GEMINI_API_KEY in backend env to enable'}
          >
            <input
              type="checkbox"
              checked={params.fixErrors && !!geminiAvailable}
              onChange={(e) => set({ fixErrors: e.target.checked })}
              disabled={disabled || !geminiAvailable}
            />
            <span className="toggle-track" style={{ cursor: (disabled || !geminiAvailable) ? 'not-allowed' : 'pointer' }} />
          </label>
        </div>
      </div>

      {/* ── Code Formatting ────────────────────────────────────── */}
      <div className="card">
        <div className="card-label">Brace Style Formatter</div>
        <div className="pill-group">
          {(['none', 'compact', 'expanded'] as const).map((style) => {
            let label = 'Original';
            if (style === 'compact') label = 'Compact (K&R)';
            if (style === 'expanded') label = 'Expanded (Allman)';
            return (
              <button
                key={style}
                id={`code-style-${style}`}
                className={`pill${params.codeStyle === style ? ' active' : ''}`}
                onClick={() => set({ codeStyle: style })}
                disabled={disabled}
                type="button"
              >
                {label}
              </button>
            );
          })}
        </div>
        <div style={{ fontSize: 11, color: 'var(--text-3)', marginTop: 8 }}>
          Auto-gated: formats braces for C/Java/JS/TS; no-ops on assembly and Python.
        </div>
      </div>

      {/* ── Generate button ─────────────────────────────────────── */}
      <button
        id="generate-btn"
        className="btn-generate"
        onClick={onGenerate}
        disabled={disabled || generating}
        type="button"
      >
        {generating ? (
          <>
            <div className="spinner" />
            Generating PDF...
          </>
        ) : (
          <>✨ Generate PDF</>
        )}
      </button>
    </div>
  );
}
