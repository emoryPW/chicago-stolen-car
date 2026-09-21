import type { MetaType, TypeCount } from '../types/api';
import { PRIMARY_TYPE_CODES } from './palette';

/**
 * Labels for the six record-type codes confirmed by the Find My Car search form's own
 * option values (docs/SOURCES.md). Labels only — every count shown in the UI comes
 * from the API. Unknown codes are preserved and shown with their raw code.
 */
export const OFFICIAL_TYPE_LABELS: Record<string, string> = {
  TOW: 'Tow',
  PVTTOW: 'Private tow',
  STLVEH: 'Stolen vehicle',
  REPOSS: 'Repossession',
  LSTPLT: 'Lost plates',
  STLPLT: 'Stolen plates',
};

const OFFICIAL_ORDER = ['TOW', 'PVTTOW', 'STLVEH', 'REPOSS', 'LSTPLT', 'STLPLT'];

export interface TypeCatalogEntry {
  code: string;
  label: string;
  description: string | null;
  confidence: string | null;
  /** Unfiltered database count from /api/meta, or null when meta has no entry. */
  totalCount: number | null;
  /**
   * Count from /api/summary under every filter except the type selection, or null only
   * when no summary has been loaded. A loaded summary that omits a code means zero, not
   * unknown. Because the type selection is excluded, these do not sum to the summary total
   * while a type filter is active — that is deliberate, so an unchecked type reports what it
   * holds rather than the zero its own exclusion would produce.
   */
  selectedCount: number | null;
  primary: boolean;
  /** True when the code is not one of the six confirmed form values. */
  unknown: boolean;
}

/**
 * Merge the type list from /api/meta with any codes present in the filtered summary and
 * with the six confirmed codes, so the control always offers every official code and
 * any new code the collector discovers later.
 *
 * `summaryByType` distinguishes "no summary loaded" (`null`/`undefined` → every
 * filtered count is unknown) from "summary loaded" (an array → `byType` enumerates
 * every code with matching records, so a code it omits has **zero** matches and must
 * read `0`, not the missing-data em dash).
 */
export function mergeTypeCatalog(
  metaTypes: MetaType[] | null | undefined,
  summaryByType: TypeCount[] | null | undefined,
): TypeCatalogEntry[] {
  const meta = new Map<string, MetaType>();
  for (const type of metaTypes ?? []) meta.set(type.code, type);

  const summaryLoaded = Array.isArray(summaryByType);
  const selected = new Map<string, number>();
  for (const row of summaryByType ?? []) selected.set(row.code, row.count);

  const codes = new Set<string>([...OFFICIAL_ORDER, ...meta.keys(), ...selected.keys()]);

  const entries: TypeCatalogEntry[] = [];
  for (const code of codes) {
    const metaEntry = meta.get(code);
    entries.push({
      code,
      label: metaEntry?.label || OFFICIAL_TYPE_LABELS[code] || code,
      description: metaEntry?.description ?? null,
      confidence: metaEntry?.confidence ?? null,
      totalCount: metaEntry ? metaEntry.count : null,
      selectedCount: selected.has(code) ? (selected.get(code) as number) : summaryLoaded ? 0 : null,
      primary: PRIMARY_TYPE_CODES.includes(code),
      unknown: !(code in OFFICIAL_TYPE_LABELS),
    });
  }

  return entries.sort(compareEntries);
}

function compareEntries(a: TypeCatalogEntry, b: TypeCatalogEntry): number {
  const rank = (entry: TypeCatalogEntry): number => {
    if (entry.primary) return PRIMARY_TYPE_CODES.indexOf(entry.code);
    const official = OFFICIAL_ORDER.indexOf(entry.code);
    if (official >= 0) return 100 + official;
    return 1000;
  };
  const ra = rank(a);
  const rb = rank(b);
  return ra === rb ? a.code.localeCompare(b.code) : ra - rb;
}

export function typeLabel(code: string, catalog: TypeCatalogEntry[]): string {
  const entry = catalog.find((candidate) => candidate.code === code);
  return entry ? entry.label : (OFFICIAL_TYPE_LABELS[code] ?? code);
}
