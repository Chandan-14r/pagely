export type AppState = 'idle' | 'generating' | 'success' | 'error';

export interface GenerateParams {
  targetPages: number;
  columns: number;     // 1 | 2 | 3
  pageSize: 'A4' | 'Letter';
  fixErrors: boolean;
  preset: 'none' | 'exam_cram' | 'readable';
  groupSections: boolean;
  codeStyle: 'none' | 'compact' | 'expanded';
  extractCodeOnly: boolean;
}

export interface ExtractionSummary {
  code_blocks: number;
  languages: string[];
  lines: number;
  dropped_prose: number;
  dropped_headings: number;
}

export interface GenerateResult {
  pdfUrl: string;       // blob URL
  actualPages: number;
  warnings: string[];
  targetPages: number;
  columns: number;
  pageSize: 'A4' | 'Letter';
  originalBlocks?: number;
  finalBlocks?: number;
  originalLines?: number;
  finalLines?: number;
  extractionSummary?: ExtractionSummary;
}

export interface ErrorResult {
  message: string;
  errorType: string;       // 'FitError' | 'ParseError' | 'ValidationError'
  minPages: number | null; // only for FitError
}
