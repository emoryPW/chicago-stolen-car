import { AlertTriangle, ChevronRight } from 'lucide-react';

interface WarningListProps {
  warnings: string[];
  title?: string;
  compact?: boolean;
  /** Notes start collapsed; the count and the coverage strip stay visible either way. */
  defaultOpen?: boolean;
}

/**
 * Coverage and counting warnings come from the API and are always shown verbatim —
 * they are the honest caveats attached to a result, not decoration.
 *
 * They are long, repeat on every request and sit above the map, so the full text is
 * behind a native disclosure that is closed by default. Nothing is hidden silently:
 * the count is always on screen, the permanent coverage strip in the masthead still
 * states what is loaded, and one click or Enter expands every note.
 */
export default function WarningList({
  warnings,
  title,
  compact = false,
  defaultOpen = false,
}: WarningListProps) {
  if (warnings.length === 0) return null;

  const heading = title ?? `${warnings.length} coverage ${warnings.length === 1 ? 'note' : 'notes'}`;

  return (
    <details className={compact ? 'warnings warnings--compact' : 'warnings'} open={defaultOpen}>
      <summary className="warnings__head">
        <ChevronRight size={14} aria-hidden="true" className="warnings__chevron" />
        <AlertTriangle size={14} aria-hidden="true" className="warnings__icon" />
        <span className="warnings__count">{heading}</span>
        <span className="warnings__hint">about how these records were counted and collected</span>
      </summary>
      <ul className="warnings__list">
        {warnings.map((warning) => (
          <li key={warning}>{warning}</li>
        ))}
      </ul>
    </details>
  );
}
