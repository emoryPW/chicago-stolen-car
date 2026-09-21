import type { MetaSource, SourceStatus } from '../types/api';

export interface StatusPresentation {
  label: string;
  tone: 'neutral' | 'good' | 'warning' | 'critical';
  meaning: string;
}

/**
 * `ready` means the last requested bounded scope finished — never "complete history"
 * and never "current vehicle status" (docs/API.md § meta).
 */
export const STATUS_PRESENTATION: Record<SourceStatus, StatusPresentation> = {
  not_imported: {
    label: 'Not imported',
    tone: 'neutral',
    meaning: 'No records from this source have been loaded yet.',
  },
  importing: {
    label: 'Importing',
    tone: 'warning',
    meaning: 'A bounded import run is in progress; counts will keep changing.',
  },
  partial: {
    label: 'Partial',
    tone: 'warning',
    meaning: 'Only part of the requested scope was committed. Coverage has gaps.',
  },
  ready: {
    label: 'Last run complete',
    tone: 'good',
    meaning:
      'The last requested bounded scope finished successfully. This is not proof of complete historical coverage.',
  },
  failed: {
    label: 'Last run failed',
    tone: 'critical',
    meaning: 'The most recent attempt failed. Earlier committed records are retained.',
  },
  unavailable: {
    label: 'Unavailable',
    tone: 'critical',
    meaning: 'The source could not be reached or refused access during the last attempt.',
  },
};

export function statusPresentation(status: string): StatusPresentation {
  return (
    STATUS_PRESENTATION[status as SourceStatus] ?? {
      label: status,
      tone: 'neutral',
      meaning: 'Status reported by the API.',
    }
  );
}

/** Sources that cannot be presented as complete coverage. */
export function incompleteSources(sources: MetaSource[]): MetaSource[] {
  return sources.filter((source) => source.status !== 'ready');
}

export function sumUndated(sources: MetaSource[]): number {
  return sources.reduce((total, source) => total + (source.undated || 0), 0);
}

/** Display names for source ids; events carry the id only. */
export function sourceNameMap(sources: MetaSource[]): Record<string, string> {
  const names: Record<string, string> = {};
  for (const source of sources) names[source.id] = source.name;
  return names;
}

export function sourceName(id: string, names: Record<string, string>): string {
  return names[id] ?? id;
}

export function sumStale(sources: MetaSource[]): number {
  return sources.reduce((total, source) => total + (source.staleCount || 0), 0);
}
