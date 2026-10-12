import type { DatabaseSync } from 'node:sqlite';
import type {
  AdministrativeAreaCount,
  GeographyAccounting,
  GeographyScheme,
  SourceCount,
  TypeCount,
} from '../shared/api';
import { all, get, num } from './db';
import { getCompiledGeography } from './geography';
import { MAPPED_SQL, type WhereClause } from './query';

export interface DistrictAggregationResult {
  areas: AdministrativeAreaCount[];
  geography: GeographyAccounting;
}

/**
 * Counts the selected unmapped population under identical filters and snapshot.
 * Uses conditional SUM so NULL coordinates in 3-valued SQL logic never drift from totals().
 */
export function countUnmappedPopulation(db: DatabaseSync, where: WhereClause): number {
  const row = get(
    db,
    `SELECT SUM(CASE WHEN ${MAPPED_SQL} THEN 0 ELSE 1 END) AS unmapped
       FROM events e
      WHERE ${where.sql}`,
    where.params,
  );
  return num(row?.unmapped);
}

/**
 * Full-population official district / community area aggregation for GET /api/map?mode=districts.
 * Never samples records and never omits registered areas:
 * - every registered area appears, including zero counts;
 * - sum(areas.count) === geography.assigned;
 * - assigned + outside === total (total matching mapped records);
 * - each area's byType and bySource breakdown sums to that area's count;
 * - geography.unmapped is the selected unmapped population under identical filters;
 * - shared boundary or overlapping polygon ties deterministically select the lowest numeric ID.
 */
export function listMapDistricts(
  db: DatabaseSync,
  where: WhereClause,
  scheme: GeographyScheme,
  totalMapped: number,
  unmappedOverride?: number,
): DistrictAggregationResult {
  const catalog = getCompiledGeography(scheme);
  const unmapped =
    unmappedOverride !== undefined ? unmappedOverride : countUnmappedPopulation(db, where);

  const areaEntries = new Map<
    string,
    {
      id: string;
      name: string;
      count: number;
      byType: Map<string, number>;
      bySource: Map<string, number>;
    }
  >();

  for (let i = 0; i < catalog.features.length; i += 1) {
    const feat = catalog.features[i];
    areaEntries.set(feat.id, {
      id: feat.id,
      name: feat.name,
      count: 0,
      byType: new Map<string, number>(),
      bySource: new Map<string, number>(),
    });
  }

  let assigned = 0;
  let outside = 0;

  if (totalMapped > 0) {
    const rows = all(
      db,
      `SELECT atlas_area(?, e.latitude, e.longitude) AS area_id,
              e.record_type AS record_type,
              e.source_id AS source_id,
              COUNT(*) AS count
         FROM events e
        WHERE ${where.sql} AND ${MAPPED_SQL}
        GROUP BY area_id, e.record_type, e.source_id`,
      [scheme, ...where.params],
    );

    for (let i = 0; i < rows.length; i += 1) {
      const row = rows[i];
      const count = num(row.count);
      const rawAreaId = row.area_id;
      const areaId =
        rawAreaId !== null && rawAreaId !== undefined ? String(rawAreaId) : null;
      const recordType = String(row.record_type);
      const sourceId = String(row.source_id);

      if (areaId === null) {
        outside += count;
      } else {
        const entry = areaEntries.get(areaId);
        if (entry) {
          entry.count += count;
          entry.byType.set(recordType, (entry.byType.get(recordType) ?? 0) + count);
          entry.bySource.set(sourceId, (entry.bySource.get(sourceId) ?? 0) + count);
          assigned += count;
        } else {
          outside += count;
        }
      }
    }
  }

  if (assigned + outside !== totalMapped) {
    throw new Error(
      `District aggregation failed invariant: assigned (${assigned}) + outside (${outside}) !== totalMapped (${totalMapped})`,
    );
  }

  const areas: AdministrativeAreaCount[] = catalog.features.map((feat) => {
    const entry = areaEntries.get(feat.id)!;
    const byType: TypeCount[] = Array.from(entry.byType.entries())
      .map(([code, count]) => ({ code, count }))
      .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code));
    const bySource: SourceCount[] = Array.from(entry.bySource.entries())
      .map(([id, count]) => ({ id, count }))
      .sort((a, b) => b.count - a.count || a.id.localeCompare(b.id));

    return {
      id: feat.id,
      name: feat.name,
      count: entry.count,
      byType,
      bySource,
    };
  });

  return {
    areas,
    geography: {
      scheme,
      version: catalog.response.version,
      assigned,
      outside,
      unmapped,
    },
  };
}

export const aggregateDistricts = listMapDistricts;
