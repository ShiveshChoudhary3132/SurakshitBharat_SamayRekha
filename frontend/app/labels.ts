/** Plain-language names for the statuses, pages and terms the interface uses. The status codes
 *  (CONFLICT, REVIEW, ...) stay in the data and in exports; these are only what a person reads. */

export type Status = "CONFLICT" | "REVIEW" | "INSUFFICIENT_DATA" | "HIGH";

export const STATUS_ORDER: Status[] = ["CONFLICT", "REVIEW", "INSUFFICIENT_DATA", "HIGH"];

export const STATUS_INFO: Record<Status, { label: string; tone: string; means: string; todo: string }> = {
  CONFLICT: {
    label: "Conflict", tone: "red",
    means: "Two pieces of evidence in this case disagree about the same thing.",
    todo: "Open the cited rows side by side and decide which record is right, or dismiss it with a reason.",
  },
  REVIEW: {
    label: "Needs review", tone: "amber",
    means: "A pattern worth checking. Nothing contradicts it yet, and nothing confirms it either.",
    todo: "Check it against the original exhibit before relying on it.",
  },
  INSUFFICIENT_DATA: {
    label: "Not enough data", tone: "grey",
    means: "The check could not run properly: there was nothing to compare it against.",
    todo: "Add the missing evidence (another anchor, a statement) or note why it is not available.",
  },
  HIGH: {
    label: "Checks passed", tone: "solid",
    means: "The structural checks that ran found nothing wrong. It says nothing about whether the content is true.",
    todo: "No action needed unless other evidence points the other way.",
  },
};

export const statusLabel = (s: string) => STATUS_INFO[s as Status]?.label ?? s;
export const statusTone = (s: string) => STATUS_INFO[s as Status]?.tone ?? "grey";

export type Tab = "overview" | "timeline" | "findings" | "money" | "clocks" | "ledger" | "export";

export const TABS: { id: Tab; label: string }[] = [
  { id: "overview", label: "Overview" },
  // the rest follow the order the analysis runs in: register, correct clocks, order, link money, check, export
  { id: "ledger", label: "Custody ledger" },
  { id: "clocks", label: "Clocks" },
  { id: "timeline", label: "Timeline" },
  { id: "money", label: "Money trail" },
  { id: "findings", label: "Findings" },
  { id: "export", label: "Section 63 export" },
];

export const GLOSSARY: { term: string; text: string }[] = [
  { term: "Event", text: "One timestamped row read from an exhibit: a chat message, a call, a CCTV motion line, a bank transaction, a photo's capture time." },
  { term: "Source row", text: "The exact line, table cell or byte range an event was read from. Every event and every finding links back to one." },
  { term: "Time interval", text: "Each event is stored as a range of possible true times (in UTC), not a single instant. The range is wide when the timezone or the device clock is uncertain." },
  { term: "Assumed IST", text: "The file gave a time with no timezone. The tool assumes Indian Standard Time and marks the event amber so a person verifies it. It never does this silently." },
  { term: "Clock offset", text: "How far a device's clock was from true time. +3 m means the device read three minutes ahead. Corrected times subtract it." },
  { term: "Anchor", text: "A pair of records that must describe the same moment on two different clocks, such as a call in the handset log and the same call in the operator's CDR. Anchors are what the offsets are measured from." },
  { term: "Reference clock", text: "A clock taken as correct: the telecom operator's and the banks' servers. Every other device is measured against them." },
  { term: "σ (sigma)", text: "The uncertainty of a measured offset. ±2 s means the true offset is very likely within about two seconds of the number shown." },
  { term: "CDR", text: "Call detail record: the operator's own log of calls. Used here only for timing, never for location." },
  { term: "Finding", text: "Something a check flagged for a person to look at. A finding is a lead, not a conclusion, and it always cites the rows it is based on." },
  { term: "Strength (C1–C4)", text: "How firmly a finding may be worded, from Casey's certainty scale. Automated checks never claim more than C4, \"probable\"." },
  { term: "Layer", text: "In the money trail: layer 1 received the money directly from the victim, layer 2 received it from layer 1, and so on." },
  { term: "At least / at most", text: "Bounds on how much traced money can have reached an account. The true figure lies between them, whichever tracing convention a court applies." },
  { term: "Custody ledger", text: "An append-only log of every load, review and export. Each entry includes the hash of the one before, so editing or deleting any entry breaks the chain." },
  { term: "SHA-256 hash", text: "A fingerprint of a file's exact bytes. Change one byte and the hash changes completely." },
  { term: "Seal", text: "A signed checkpoint of the ledger. A later copy can be shown to extend it without rewriting anything before it." },
  { term: "Section 63 BSA", text: "The section of the Bharatiya Sakshya Adhiniyam, 2023 on certificates for electronic records. The export is a draft for a qualified person to check and sign." },
];
