import { Database } from 'lucide-react';
import type { MetaResponse } from '../types/api';
import { formatCount, formatDateRange } from '../lib/format';
import { incompleteSources, statusPresentation } from '../lib/sources';

interface CoverageStripProps {
  meta: MetaResponse | null;
  loading: boolean;
  error: string | null;
}

/**
 * A permanent, honest one-liner about what is loaded. It never claims complete
 * coverage, and it always repeats the missing tow-archive caveat.
 */
export default function CoverageStrip({ meta, loading, error }: CoverageStripProps) {
  let state: string;
  if (error) {
    state = 'Coverage metadata is unavailable right now.';
  } else if (loading && !meta) {
    state = 'Checking what is loaded…';
  } else if (!meta || meta.total === 0) {
    state = 'No records have been imported into this database yet.';
  } else {
    const incomplete = incompleteSources(meta.sources);
    const detail =
      incomplete.length > 0
        ? `Partial import: ${incomplete
            .map((source) => `${source.name} — ${statusPresentation(source.status).label.toLowerCase()}`)
            .join('; ')}.`
        : 'Each source finished its last requested scope; that is not proof of complete history.';
    state = `${formatCount(meta.total)} records loaded, dated ${formatDateRange(
      meta.dateRange.from,
      meta.dateRange.to,
    )}. ${detail}`;
  }

  return (
    <div className="coverage-strip">
      <Database size={15} aria-hidden="true" />
      <p>
        {state} No complete historical tow archive exists in this database.{' '}
        <a href="#methodology-title">Coverage details</a>
      </p>
    </div>
  );
}
