import { afterAll, beforeAll, describe, expect, it } from "vitest";
import {
  CPD_SOURCE,
  CRIME_SOURCE,
  createTestDb,
  getJson,
  insertEvent,
  startServer,
  testConfig,
  type RunningServer,
} from "./helpers";

/**
 * Above the 3000-point cap /api/map returns an evenly spaced sample (docs/API.md § GET
 * /api/map), not the newest 3000: matching rows are ranked in id order, every rank r with
 * (r × 3000) mod total < 3000 is kept, and the kept rows are returned in the events ordering.
 * The fixture is inserted in an order unlike the events ordering on purpose: three undated
 * rows, then the dated crime reports oldest first, then 300 tows on the newest date. In the
 * events ordering the tows come first, then the crime reports newest first, then the undated.
 */
const LIMIT = 3000;
const TOWS = 300;
const DATED = 8997;
const UNDATED = 3;

/** The rule docs/API.md states, applied to a known id order independently of the SQL. */
function evenlySpaced<T>(ordered: readonly T[], limit = LIMIT): T[] {
  if (ordered.length <= limit) return [...ordered];
  return ordered.filter((_, rank) => (rank * limit) % ordered.length < limit);
}

/** The ids of `eventsOrder` that the rule keeps from `idOrder`, still in `eventsOrder`. */
function expectedSample(
  idOrder: readonly string[],
  eventsOrder: readonly string[],
): string[] {
  const kept = new Set(evenlySpaced(idOrder));
  return eventsOrder.filter((id) => kept.has(id));
}

/** A synthetic calendar date `days` before 2026-08-31. */
function daysBefore(days: number): string {
  return new Date(Date.UTC(2026, 7, 31) - days * 86_400_000)
    .toISOString()
    .slice(0, 10);
}

let handle: ReturnType<typeof createTestDb>;
let server: RunningServer;
/** Ascending id order, which is also the order of the inserts below. */
const idOrder: string[] = [];
const towIds: string[] = [];
const undatedIds: string[] = [];
/** Dated crime rows, newest first. */
const datedIds: string[] = [];

beforeAll(async () => {
  handle = createTestDb();
  handle.db.exec("BEGIN");
  const crime = (rowKey: string, occurredAt: string | null, index: number) =>
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey,
      recordType: "STLVEH",
      occurredAt,
      block: "012XX W SAMPLE ST",
      latitude: 41.85 + (index % 50) * 0.001,
      longitude: -87.65,
      locationMethod: "source",
    });
  for (let index = 0; index < UNDATED; index += 1) {
    const id = crime(`SYNTH-SAMPLE-UNDATED-${index}`, null, index);
    undatedIds.push(id);
    idOrder.push(id);
  }
  for (let days = DATED - 1; days >= 0; days -= 1) {
    const id = crime(
      `SYNTH-SAMPLE-CRIME-${days}`,
      `${daysBefore(days)}T12:00:00`,
      days,
    );
    datedIds.unshift(id);
    idOrder.push(id);
  }
  for (let index = 0; index < TOWS; index += 1) {
    const id = insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: `SYNTH-SAMPLE-TOW-${index}`,
      recordType: "TOW",
      occurredAt: "2026-09-15",
      block: "011XX W SAMPLE ST",
      latitude: 41.8801,
      longitude: -87.6301,
      locationMethod: "block-centroid",
    });
    towIds.push(id);
    idOrder.push(id);
  }
  handle.db.exec("COMMIT");
  server = await startServer(handle.db, testConfig(handle.file));
});

afterAll(async () => {
  await server.close();
  handle.cleanup();
});

const ids = (body: any): string[] => body.points.map((point: any) => point.id);

describe("GET /api/map point sample", () => {
  it("returns exactly 3000 points chosen evenly by id and listed in the events ordering", async () => {
    const { body } = await getJson(server, "/api/map");
    expect(body.total).toBe(TOWS + DATED + UNDATED);
    expect(body.truncated).toBe(true);
    expect(body.points).toHaveLength(LIMIT);
    expect(ids(body)).toEqual(
      expectedSample(idOrder, [...towIds, ...datedIds, ...undatedIds]),
    );
  });

  it("smoke check: reaches past the newest end and keeps both sources", async () => {
    const { body } = await getJson(server, "/api/map");
    const dates: Array<string | null> = body.points.map(
      (point: any) => point.occurredAt,
    );
    const dated = dates.filter((date): date is string => date !== null);
    // Sorted newest first, with undated rows last, as the events ordering requires.
    expect([...dated].sort().reverse()).toEqual(dated);
    expect(dates.slice(dated.length).every((date) => date === null)).toBe(true);
    // The newest 3000 would all be later than the 300 tows plus 2700 days; a sample reaches
    // the oldest crime reports and keeps both sources.
    expect(dated[dated.length - 1] < daysBefore(DATED - 100)).toBe(true);
    const sources = new Set(body.points.map((point: any) => point.source));
    expect(sources).toEqual(new Set([CPD_SOURCE, CRIME_SOURCE]));
  });

  it("samples the filtered selection, not the whole table", async () => {
    const { body } = await getJson(server, "/api/map?types=STLVEH");
    expect(body.total).toBe(DATED + UNDATED);
    expect(ids(body)).toEqual(
      expectedSample(
        [...undatedIds, ...[...datedIds].reverse()],
        [...datedIds, ...undatedIds],
      ),
    );
  });

  it("returns every row, newest first, when the selection fits under the cap", async () => {
    const { body } = await getJson(server, "/api/map?types=TOW");
    expect(body.truncated).toBe(false);
    expect(ids(body)).toEqual(towIds);
  });

  it("is deterministic for unchanged data", async () => {
    const first = await getJson(server, "/api/map");
    const second = await getJson(server, "/api/map");
    expect(ids(second.body)).toEqual(ids(first.body));
  });

  it("serializes sampled points through the public allowlist only", async () => {
    const { body } = await getJson(server, "/api/map");
    for (const point of body.points) {
      expect(Object.keys(point).sort()).toEqual([
        "block",
        "freshness",
        "id",
        "latitude",
        "locationMethod",
        "longitude",
        "occurredAt",
        "overlap",
        "recordType",
        "source",
      ]);
    }
  });

  it("still aggregates every matching mapped row in the heatmap", async () => {
    const { body } = await getJson(server, "/api/map?mode=heatmap");
    const summed = body.cells.reduce(
      (total: number, cell: any) => total + cell.count,
      0,
    );
    expect(summed).toBe(TOWS + DATED + UNDATED);
  });
});
