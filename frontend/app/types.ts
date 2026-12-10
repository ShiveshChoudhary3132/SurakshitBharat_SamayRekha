export type EventRow = {
  id: number;
  case_id: string;
  raw_timestamp: string;
  tz_declaration: string | null;
  provenance_class: string;
  utc_lower: number;
  utc_upper: number;
  device_id: number | null;
  device_label: string | null;
  kind: string;
  actor: string | null;
  counterparty: string | null;
  payload: Record<string, any>;
  source_ref_id: number;
  locator: string;
  extractor: string;
  extractor_version: string;
  source_id: number;
  file_name: string;
  sha256: string;
};

type SourceBase = {
  source_ref_id: number;
  file_name: string;
  sha256: string;
  locator: string;
  extractor: string;
  extractor_version: string;
  ocr?: { conf: number; bbox: number[]; image: string };
};
export type SourceView =
  | (SourceBase & { view: "text"; highlight: [number, number]; total_lines: number; lines: { n: number; text: string }[] })
  | (SourceBase & { view: "hex"; highlight: [number, number]; total_bytes: number; value: string; rows: { n: number; hex: string; ascii: string }[] });

export type Device = {
  id: number;
  label: string;
  clock_offset_ms: number | null;
  clock_sigma_ms: number | null;
  anchor_count: number;
  method: string | null;
};

export type Anchor = {
  id: number;
  event_a: number;
  event_b: number;
  rule: string;
  refused: string | null;
  rule_sigma_ms: number | null; expected_lag_ms: number;
  rule_basis: string | null;
  residual_ms: number | null;
  measured_ms: number;
  used_in_solve: number;
  dev_a: string;
  dev_b: string;
  raw_a: string;
  raw_b: string;
  loc_a: string;
  loc_b: string;
  file_a: string;
  file_b: string;
  ref_a: number;
  ref_b: number;
};

/** Confidence is derived from provenance only; amber = verify. Nothing is ever green. */
export const PROVENANCE: Record<string, { label: string; tone: "solid" | "amber" | "red" }> = {
  UTC_EXPLICIT: { label: "UTC declared", tone: "solid" },
  OFFSET_EXPLICIT: { label: "Offset declared", tone: "solid" },
  TZ_INFERRED: { label: "Zone inferred, verify", tone: "amber" },
  NAIVE_ASSUMED_IST: { label: "ASSUMED IST, verify", tone: "amber" },
  UNKNOWN: { label: "Zone unknown", tone: "red" },
};

export const DEVICE_NAMES: Record<string, string> = {
  handset: "Handset<br><small>WhatsApp · calls · SMS · files</small>",
  camera: "Camera<br><small>photo EXIF</small>",
  dvr: "DVR / CCTV",
  telco_A: "Telco A<br><small>CDR · reference clock</small>",
  bank_CUBK: "Bank CUBK<br><small>statement · reference clock</small>",
  bank_NGCB: "Bank NGCB<br><small>statement · reference clock</small>",
  bank_DPBK: "Bank DPBK<br><small>statement · reference clock</small>",
  other: "Documents<br><small>seizure memo · no device clock</small>",
};

const IST_MS = 5.5 * 3600 * 1000;

export function fmtUtc(ms: number): string {
  return new Date(ms).toISOString().replace(".000Z", "Z").replace("T", " ");
}

export function fmtIst(ms: number): string {
  return new Date(ms + IST_MS).toISOString().slice(0, 19).replace("T", " ") + " IST";
}

export function fmtWidth(ms: number): string {
  if (ms === 0) return "exact";
  const half = ms / 2;
  if (half >= 3_600_000) return `±${+(half / 3_600_000).toFixed(1)} h`;
  if (half >= 60_000) return `±${+(half / 60_000).toFixed(1)} min`;
  return `±${+(half / 1000).toFixed(1)} s`;
}

/** Signed duration like "+3 m 07.6 s" */
export function fmtOffset(ms: number): string {
  const sign = ms < 0 ? "−" : "+";
  const a = Math.abs(ms) / 1000;
  const m = Math.floor(a / 60);
  const s = a - m * 60;
  return m ? `${sign}${m} m ${s.toFixed(1).padStart(4, "0")} s` : `${sign}${s.toFixed(1)} s`;
}
