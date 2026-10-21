# Source investigation — 2026-09-20

## Chicago Police Find My Car: verified live

Search: https://publicsearch2.chicagopolice.org/FindMyCar/Vehicle/Search
Blank results: https://publicsearch2.chicagopolice.org/FindMyCar/Vehicle/Results?VIN=&LCS_PLT=&LCS_PLT_ST=&YEAR=&MAKE=&RD_NUM=&RECORD_TYPE=&TOP_COLOR=&BOTTOM_COLOR=&submit=Results

The blank search returned **557,352 records** during this investigation, **20 rows per page**. This is a changing operational result count, not a guarantee of complete historical records. Ordinary GET pagination is `&page=2` (1-based). Page 2 also worked using only `?page=2` **without cookies**. The cookie jar stayed empty for Search and Results requests. No special cookie or private database access is needed for these verified requests. Preserve full query filters on every page rather than relying on server state.

HTML is server rendered. Table columns are Record Type, RD Number, Inventory Number, VIN, License Plate, License Plate State, Vehicle Year, Vehicle Make, Top Color, Bottom Color, Tow Date, Tow Block Occurence (source spelling), Pound Location. Useful td class names: `recordType`, `rdnumber`, `inventorynumber`, `vin`, `licenseplatestate`, `vehicleyear`, `vehiclemake`, `towdate`, `towoccurence`. Parse by table headers/known classes, not guessed column positions alone. Some cells lack classes. A `Total Count` badge precedes the table. Pagination is `ul.pagination`, next link is `li.next a`.

- Sorting links expose `sort=TOW_DATE&sortdir=ASC|DESC`, `HDVEHICLE_TYPE_CODE_CD`, `RD_NO`, `INVENTORY_NO`, `LDVIN`, `LDLIC`, `LDLIS`, `LDVYR`, `LDVMA`.
- `?RECORD_TYPE=TOW&sort=TOW_DATE&sortdir=ASC&page=1` returned **57,593** TOW records; earliest sampled tow dates were **2000-01-06, 2002-08-01, 2003-02-16**. Thus some records are older than three years, but retention/completeness is unverified.
- Sampled STLVEH rows have **blank Tow Date**. Do not invent event dates or use ingestion dates as incident dates. Preserve undated records and explain exclusion when date filters apply. Official crime data is needed for historical dated thefts.
- Tow Block Occurence includes street numbers rather than consistently masked blocks. Normalize public output to hundred-block geography. Do not expose precise addresses merely because upstream does.
- No event date filters were found in the search form. `YEAR` is vehicle model year, NOT event year.
- A verified filtered `TOW_DATE DESC` TOW request took **32.63 seconds** and returned 20 rows normally when given a 90-second timeout. A 30-second timeout is therefore too short for some legitimate source queries. Use conservative sequential collection with a longer bounded timeout; do not interpret a slow query as an access-control challenge or work around a real denial.
- No bulk download link was found. At 20 rows/page, observed blank-search snapshot would take about 27,868 requests. A default 2-second delay alone is over 15 hours, plus network time. Do not silently launch this as a quick job or promise a static snapshot from a changing offset-paginated source.
- Root robots.txt returned HTTP 404, not a disallow policy. This is not blanket authorization for unrestricted scraping. Use modest sequential requests, descriptive user agent, retry/backoff for 429/5xx, halt on 401/403/CAPTCHA, and safe resume/reconciliation. No authentication or access-control bypass.
- Raw pages and cookie files are retained only in ignored `data/research/` for implementation inspection; never commit them or log their vehicle identifiers.

### Record types officially confirmed by form option values

| Code | Official label |
|---|---|
| LSTPLT | Lost Plates |
| PVTTOW | Private Tow |
| REPOSS | Repossession |
| STLPLT | Stolen Plates |
| STLVEH | Stolen Vehicle |
| TOW | Tow |

A direct request to `Results?page=27868` returned the final 12 rows with no Next link, verifying that the observed endpoint exposes deep pagination, not only the first few pages. Those rows contained **CTYTAG** and **SIRVEH**, neither offered in the six-option Search dropdown; their meanings remain unconfirmed. Later saved filtered-search research also observed **FLNYVEH** and **FRGNREC**, whose meanings remain unverified. These ten observed codes are not a proven exhaustive inventory. Unknown and future codes must be preserved, not dropped or assigned invented definitions. Plate reports are not vehicle thefts. Repossessions are not automatically police or private tow records. A theft record does not establish that the vehicle is still missing today.

## Historical thefts: Chicago Data Portal

Metadata: https://data.cityofchicago.org/api/views/ijzp-q8t2.json
Dataset: https://data.cityofchicago.org/Public-Safety/Crimes-2001-to-Present/ijzp-q8t2
API: https://data.cityofchicago.org/resource/ijzp-q8t2.json

Official **Crimes — 2001 to Present** dataset; documented daily refresh, latest seven days excluded, preliminary reported incidents and block-level privacy transformations. Filter `primary_type='MOTOR VEHICLE THEFT'`. The category can include attempts and associated descriptions; surface descriptions, do not claim all are completed thefts or exactly equivalent to CPD STLVEH operational status.

Live aggregate query for date >= 2021-09-20T00:00:00 returned **106,190** records, earliest **2021-09-20T00:00:00.000**, latest **2026-09-11T23:34:00.000**. These numbers are observations, not hard-coded UI data. Five years is feasible in roughly 22 requests at 5,000 records/request. Source fields include id, case_number, date, block, primary_type, description, latitude, longitude, updated_on; case number can support internal cross-source dedup, but is omitted from public API. Coordinates are approximate and can be absent. Preserve both coordinates as null when invalid; never drop entire records because unmapped.

A second aggregate over **all available MOTOR VEHICLE THEFT records** returned **447,609** reports spanning **2001-01-01T00:01:00.000 through 2026-09-11T23:34:00.000**. Full available theft history may therefore be practical at roughly 90 pages of 5,000 records, unlike the 27,868-request CPD search. After validating the five-year importer, consider extending it to 2001 rather than stopping at the minimum.

Use stable keyset pagination, transactional checkpoints and idempotent source IDs. Re-running from start reconciles corrections; a checkpoint resumes a interrupted initial load, not a general all-future-changes sync. Maintain source-specific imported counts, loaded date bounds and partial/complete state. City data is Chicago proper, NOT comprehensive coverage of surrounding suburbs.

## Municipal Towed Vehicles feed is NOT a tow-origin archive

Metadata: https://data.cityofchicago.org/api/views/ygr5-vcbg.json
Dataset: https://data.cityofchicago.org/Transportation/Towed-Vehicles/ygr5-vcbg

Description says towed and impounded by City of Chicago **within the last 90 days**. `Towed to Address` is a city pound destination, not occurrence location. This cannot honestly supply a 3-year tow-origin heatmap. Do not geocode pound addresses onto the event map. Retain as a documented supplementary option rather than silently substituting it for Find My Car.

## Location strategy

Map Find My Car Tow Block Occurence, NOT Pound Location. For historical crime rows use published coordinates. For CPD rows, normalize to hundred-block and match a locally derived block centroid from official crime coordinates; label as approximate `block-centroid`, keep unmatched records `unmapped`. Coordinate availability is a separate coverage metric. No bulk Nominatim calls. A licensed/local street-centerline geocoder can improve coverage later.

## Implemented import and data-quality observations

The validated local snapshot contains 447,609 official theft reports from 2001-01-01 through 2026-09-11, plus 174 normalized CPD sample records across eight codes represented in the local sample. Subsequent aggregate research observed two additional codes, FLNYVEH and FRGNREC, not loaded in that sample. The CPD sample is explicitly partial, not a three-year tow archive. A read-only database check on 2026-09-21 found only 54 dated CPD rows (36 TOW, 18 PVTTOW), **all dated 2026-09-20**; the other 120 CPD rows are undated. Old records accessible upstream do not establish old records loaded locally. Identical derived identities collapsed six of the 180 processed CPD rows; the source does not expose a verified unique row ID, so counts are not guaranteed unique vehicles/incidents. That was the first-release snapshot of 2026-09-21. The blank ascending traversal has since read the whole dated listing; the current figures are in *2026-09-30: where the dated pass ended, and what it still lacks* at the end of this file and in the README.

Five sampled TOW/PVTTOW rows reported future dates in 2032, 2091 and 2093. Those records are retained, but their event dates are treated as unverified/null; the exact reported date is preserved with a warning in the description. No historical replacement date was invented. `repair-future-dates` applies this policy idempotently to earlier imports (verified: 5 rows on first pass, 0 on second).

The crime feed also publishes ten-block masks such as `0000X`; these are normalized to a hundred block rather than discarded. A full refresh repaired earlier normalized labels. Exact-block centroids are derived from 33,081 locally loaded blocks; records lacking published coordinates, including some crime records, may use these explicitly approximate centroids. Unmatched records remain unmapped.

## 2026-09-21 source recheck

The user's concern about source counts is substantive: CPD Find My Car results and the city's historical crime reports describe different populations. The locally loaded crime count cannot stand in for the uncollected CPD results.

At 15:26 UTC, ordinary public requests freshly verified:
- The CPD Search form still offers the six official labels above.
- The blank CPD results search advertised **557,574** records. This is a count returned by the operational search, not a count of unique currently stolen cars.
- The official crime aggregate for `primary_type='MOTOR VEHICLE THEFT'` advertised **447,670** records, dated **2001-01-01 through 2026-09-13**. The local snapshot still has 447,609 through September 11. A net count difference does not identify individual additions/deletions or prove complete synchronization.
- Official metadata still describes crimes as preliminary, block-level reports excluding the newest seven days. The municipal tow feed still states a 90-day window and pound destinations.

Recovered last-session aggregate research (`data/research/cpd-source-count-audit.json`, ignored) advertised 557,490 CPD records and separately queried ten observed codes. It recorded FLNYVEH at 385 and FRGNREC at 13,057. The ten filtered counts sum to 556,080, leaving a **1,410 unexplained difference** from the blank query. The file lacks observation timestamps and complete query provenance; do not retroactively assign a time or call these fresh counts. Neither the difference nor equality of future sums can prove that the code inventory is exhaustive. Offset data changes and non-atomic requests also matter.

### Repeatable audit and a live source inconsistency

Implemented `python3 -B -m ingestion source-audit --since 2001-01-01 --until 2026-09-21 --timeout 90 --delay 2 --retries 2`. It plans 12 logical requests, never follows pagination, opens no database, and emits only sanitized aggregates with query/parser versions and UTC observation times. Failed checks retain their scope and reason; planned queries are not mislabeled as executed queries. A completion label would describe the audit requests, never historical completeness.

The first live run, **15:56:45–15:57:18 UTC**, correctly exited **3 / `schema_changed`** after **11 HTTP attempts, 10 successful checks and one skipped check**. There were no HTTP retries. Accepted CPD observations were:

| Scope | Advertised source records |
| --- | ---: |
| Blank / all types | 557,579 |
| TOW | 57,652 |
| PVTTOW | 184,837 |
| STLVEH | 178,520 |
| STLPLT | 21,887 |
| LSTPLT | 10,974 |
| REPOSS | 72,222 |
| CTYTAG | 16,408 |
| SIRVEH | 227 |
| FLNYVEH | 385 |
| FRGNREC | No count accepted; source response failed validation |

For FRGNREC, the collector-shaped request (all blank vehicle filters, `submit=Results`, `sort=TOW_DATE`, `sortdir=DESC`, page 1) returned an HTTP 200 results page containing **“No Results Found” but no results table or advertised count**. One separate repeat returned the same structure. The audit's blank sample nevertheless contained a FRGNREC row. Treating that response as zero would therefore be unsafe.

Four further, sequential public query-variant checks found:
- Type/page only, and type/page with sorting: **1,465** advertised FRGNREC rows at 15:59 UTC.
- Full query without `submit`, and sorted type/page with `submit` but without blank vehicle filters: **13,057** at 16:01 UTC.

These are separate observations, not a consistent snapshot. The cause of the differing responses remains unresolved; no deterministic filter rule or authoritative FRGNREC count is established. The next section records a later run in which the same failing query succeeded, so read both before concluding that any FRGNREC query shape is permanently broken. **The validation was not weakened, the query was not silently changed to obtain a successful result, and the table-less response was not imported or treated as zero.** No per-type sum/completeness comparison is reported for the failed audit.

The planned crime check was skipped after that failure. A separately labeled one-request check of the implemented crime aggregate succeeded at **16:02:19 UTC**, reporting **447,670** records for the requested inclusive 2001-01-01–2026-09-21 scope, with event dates 2001-01-01–2026-09-13. It does not retroactively make the full audit successful.

Raw diagnostic HTML and sanitized machine reports remain ignored under `data/research/`. No local events, checkpoints, or observations were changed. This inconsistency is an additional reason to verify source scope and seek authoritative archival data before claiming a comprehensive tow/stolen-vehicle archive.

### Second run: the FRGNREC failure is intermittent

A repeat of the identical command at **16:13:11–16:18:55 UTC**, with no code or query change between runs, **completed all 12 planned checks and exited 0**. It used 13 HTTP attempts for 12 requests, a single retry on TOW, against the 24-attempt upper bound. FRGNREC returned an ordinary results page advertising **13,057** records — the same figure as the `full_without_submit` and `sorted_with_submit` variants and as last session's saved research.

The FRGNREC fault is therefore **intermittent upstream behavior, not a permanent condition and not a collector defect**. Validation behaved correctly in both directions: it failed closed while the source misbehaved and passed once the source behaved. Operators should expect `source-audit` to exit non-zero occasionally and should re-run before drawing a conclusion. A table-less "No Results Found" must still never be recorded as zero.

| Scope | Run 1, 15:56 UTC | Run 2, 16:13–16:18 UTC |
| --- | ---: | ---: |
| Blank / all types | 557,579 | 557,590 |
| TOW | 57,652 | 57,652 |
| PVTTOW | 184,837 | 184,840 |
| STLVEH | 178,520 | 178,524 |
| STLPLT | 21,887 | 21,889 |
| LSTPLT | 10,974 | 10,974 |
| REPOSS | 72,222 | 72,224 |
| CTYTAG | 16,408 | 16,408 |
| SIRVEH | 227 | 227 |
| FLNYVEH | 385 | 385 |
| FRGNREC | failed validation | 13,057 |
| **Sum of ten type counts** | not comparable | **556,180** |
| **Blank minus type sum** | not comparable | **1,410** |

Small upward drift across sixteen minutes confirms these are live, non-atomic observations rather than a snapshot.

The 1,410 difference reproduces exactly: last session's independent research recorded 557,490 blank against a 556,080 ten-type sum, also a difference of 1,410. A difference that is stable across roughly sixteen hours is a real property of the source worth investigating, but it remains **unexplained**. It is not evidence of an eleventh record type, and an exactly equal sum would not have proven the inventory exhaustive either. Both the blank search and the per-type searches may apply filters this project has not verified.

The crime aggregate check, skipped by the first run's abort, succeeded in place at 16:18:55 UTC: **447,670** reports spanning 2001-01-01T00:01:00 to 2026-09-13T00:00:00, matching the separately observed value.

## Outstanding limits

Operational retention is unknown in the sense that no rule is published — but it is no longer unmeasured, and the measurement is unflattering: the 2026-09-24 audit below finds 252 TOW records held for 2023 against 80,976 City impoundments that year, so municipal-tow retention is demonstrably partial rather than merely unverified. Completeness likewise remains unproven. Offset pagination does shift during long collection, and the cause is now known rather than feared: the source rebuilds its listing about every 30 minutes and reorders rows that share a tow date, so a date whose pages are read across a rebuild loses some of its rows (see *2026-09-25: the re-serves come from a 30-minute rebuild* below). A live re-read of five such dates found 158 rows the traversal had missed; 97 dates in pages 1–5,252 were read across a rebuild and still need the same re-read. That 97 is a measurement taken at that depth, not a total: the candidate set grows with every further date the traversal passes, so quote the current figure and its frontier from *Targeted recheck* below. First-seen snapshots still cannot prove every past record. Missing event dates prevent exact 3-year selection of many CPD rows. Municipal/private towing backfill is incomplete until explicitly crawled and validated. An official archival export or records request is preferable to claiming that all historical tows are recoverable from today's public search. Where collection stands now (the dated boundary, the open dates, the skipped pages not yet re-read, the dated rows past the frontier and the uncollected undated tail) is in *2026-09-30: where the dated pass ended, and what it still lacks* and in *Reading past the frontier: `recheck --recent`* at the end of this file.

## 2026-09-21 — depth probe and the decision to traverse ascending

Eight read-only probe requests (`data/research/depth_probe.py`, ignored) fetched deep pages of the TOW and PVTTOW filters and reported **only** per-page row counts and date ranges. No identifier was read or printed.

| Query | Page | Dates on that page |
| --- | ---: | --- |
| `TOW` | 1 | Sep 21, 2026 (plus a future-dated Aug 2032 row sorting first) |
| `TOW` | 500 | Jul 08–09, 2026 |
| `TOW` | 1,500 | Oct 12, 2025 |
| `TOW` | 2,883 (last) | multi-date; **range unverified**, see note |
| `PVTTOW` | 4,000 | Dec 27, 2024 |
| `PVTTOW` | 9,242 (last) | multi-date; **range unverified**, see note |

**Two rows of that table were wrong, corrected in place 2026-09-24.** `data/research/depth_probe.py` (and `asc_probe.py`) computed each page's range by sorting `'Mon DD, YYYY'` strings alphabetically, so any page carrying more than one date reported alphabetical month order rather than chronology. Those two rows originally read `Aug 01, 2002 – Sep 22, 2007` and `Aug 05, 2020 – Sep 22, 2021`; both are artefacts of that sort, not observed extremes, and the true extremes on those pages remain unverified. The single-date anchors — `TOW` pages 1, 500 and 1,500, and `PVTTOW` page 4,000 — are unaffected. Separately, collected TOW event dates in the local database do reach back to **2000-01-06**.

**Find My Car is a historical archive, not only a list of vehicles currently held.** The blank search reaches back to **1991-08-29**. An earlier working note in this session described it as an operational snapshot of the current pound; that was wrong and contradicted this file's own first-session finding of tow dates in 2000 and 2002. A complete traversal therefore reaches back decades, but only thinly. **Corrected 2026-09-30:** the traversal of the whole dated listing holds 1,326 rows dated before 2022-11-12, on 1,021 of those 11,398 days, and its daily coverage is continuous only from 2022-11-12 for PVTTOW and from 2024-07-19 for TOW (measured 2026-10-01). The 1991-08-29 bound is one CTYTAG row; the earliest TOW is 2000-01-06 and the earliest PVTTOW 2013-12-28. This sentence first read "does yield decades of tow history".

Results are sorted `TOW_DATE DESC` by default, so page 1 is always the newest day. That alone explains why a two-page sample contained a single date, and it was mistaken for the archive having no history.

### Why collection now runs ascending

Offset pagination runs over a live table. Sorted **DESC**, every newly towed vehicle is inserted at page 1 and pushes every later row one position down, so a traversal lasting days continuously re-reads rows it already holds and steps over rows it never saw. Sorted **ASC**, new rows append past the end and pages already traversed keep their contents.

`sortdir=ASC` is the source's own documented sort link, verified working on the blank search: page 1 ascending returns the oldest rows and the advertised count is unchanged. (Corrected 2026-09-30: this first read "returns Aug 2002 rows", the same alphabetical-sort artefact as the depth table above; the traversal's own first page, read 2026-09-21T16:46:47Z, held 20 rows dated 1991-08-29 to 2008-08-14.) The collector now takes `--sortdir`, defaulting to `DESC` for short recent-activity samples, and records the direction in the run's query signature so resuming an ascending run as a descending one is a rejected `ResumeMismatch` (exit 2) rather than a silent hole in coverage. Neither order makes offset pagination a consistent snapshot; residual skips are still reported, not hidden.

**Corrected 2026-09-30: "new rows append past the end" holds only inside the dated range.** The source lists its undated rows after every dated one, so a new dated row goes in at the end of the *dated* rows, which is past an ascending traversal only while the traversal is still among them. In the undated tail every dated row the source adds lands ahead of the traversal and moves the tail on by one position, which re-serves a row and loses none. The database holds a median of 256 rows per tow date over 2026-08-01 to 2026-09-26 (10th-90th percentile 201-405), so if the source went on adding about that many a day the tail would move 10 to 20 pages a day. That is a forecast from rows held per tow date, not a measured rate of drift. A dated row the source drops moves the tail back one position instead, and the traversal never sees the undated row that slips behind it. Releases did the same inside the dated range, which is what the replay of the last committed page is for (see *2026-09-24* below).

**Not measured: whether the rebuild reorders the undated tail.** The 30-minute rebuild reorders the rows that share a tow date (see *2026-09-25* below), and every undated row shares a blank one. If the rebuild treats them as one group, the tail is a single group of about 15,700 pages (at the 2026-09-21 advertised counts), and no stable period comes close to holding it.

### Page size is fixed at 20

A structural probe of the Search form and a results page (`data/research/form_probe.py`, ignored) found **no page-size control**: no `pagesize`/`per_page`/`limit` parameter appears in the markup, and pager links carry only `page=N`. The form exposes `VIN`, `LCS_PLT`, `LCS_PLT_ST`, `YEAR`, `MAKE`, `RD_NUM`, `RECORD_TYPE`, `TOP_COLOR`, `BOTTOM_COLOR`. The `RECORD_TYPE` dropdown still offers only the six confirmed codes, while CTYTAG, SIRVEH, FLNYVEH and FRGNREC continue to return results without appearing in it.

So a full traversal is **27,880 requests** and cannot be reduced by asking for larger pages.

### Measured throughput

Ten sequential blank-search pages at a 1.5-second delay took 48.2 seconds — **4.82 s per request**, of which roughly 3.3 s is source time. At the project's default 2-second delay that is about **5.3 s per request, or ~41 hours** for the full traversal. Earlier audit runs saw per-request times between 3 s and 26 s, so treat this as an estimate, not a schedule.

**That ~41-hour figure is wrong, and so is the 94-hour revision that replaced it.** Both were measured near the start of the traversal, where pages are cheapest. Page cost grows with offset depth — see below — and the full traversal is 23–30 days.

### Page cost grows with offset depth (2026-09-23)

A bounded read-only probe fetched three consecutive pages at each of three depths, 3-second delay, aggregate output only. Medians, source time excluding the client delay:

| Depth | Median page time |
| ---: | ---: |
| page 10 | 8.24 s |
| page 900 | 14.31 s |
| page 5,000 | **38.39 s** |

**4.7x from page 10 to page 5,000.** Every page returned a full 20 rows and ~21 KB, so the source is not thinning out; this is ordinary `OFFSET n` cost, the server walking n rows to discard them before returning the twenty wanted. `t(p) ≈ 8.2 + 0.0060·p` fits all three points within 5%, putting the deepest page of a blank traversal near three minutes on its own.

Combined with the fixed page size of 20, this is the binding constraint on any full traversal, and it cannot be engineered around from the client side. Two consequences worth carrying into any future collection plan:

- **Shallow work is disproportionately cheap.** A filtered query whose whole result set is a few hundred pages costs far less per row than the same rows reached at depth in a blank search.
- **Estimates must name the depth they were taken at.** A per-page rate quoted without one is meaningless for projecting a long run; this project has now made that mistake twice.

#### `total_count` is unreliable on a single read (2026-09-23)

Two blank ASC searches minutes apart returned advertised totals of **350,886** and **558,198** — the low one understating by 37%. The saved audit page from 2026-09-21 (`data/research/audit-ALL.html`) parses to 557,490, and `audit-type-sort-27875.html` holds 10 rows, so ~27,875 pages was the genuine extent then and ~27,910 is the extent now. The dataset did not shrink; one response simply reported a bad count.

Nothing was lost, and the traversal is unaffected. Checked at the time: page 2,477 served `Nov 11, 2023` against a collected front of 2023-11-07, so the cursor is coherent and no records had been deleted behind it.

**Never rest a completeness claim on one `total_count` read.** Sample it several times, spread apart, and prefer the maximum; a single low read looks exactly like a source that has purged a third of its records. The collector itself is not exposed to this — it terminates on an empty page or a missing Next link, cross-checks each response's count against that same response's offset in `validate_page`, and records the figure only as `observed_total_count`. Its docstring already states that a live total legitimately moves between requests.

#### These are cold-client numbers, and a sustained collector beats them (2026-09-23)

The curve above was measured with short-lived probe clients, and it does **not** describe what a warm, sequentially paginating session pays. Measured against the live collector, whose per-page cost is recoverable exactly from `first_seen_at` (one distinct timestamp per 20-row page):

| | Probe, cold client | Collector, warm session |
| --- | ---: | ---: |
| page ~2,240, same minute | 28.85 s | **5.6 s** |
| distribution over 2,244 pages | — | mean 14.8 s, median 9.0 s |

Whether the source caches a sorted result set per session or the collector simply benefits from connection reuse is not established here, and a single fast window would be equally consistent with landing between throttle episodes — but 2,244 pages is the whole run, not a window. So the effect is real even though its mechanism is not pinned down.

The practical rule: **use probes to diagnose behaviour, never to estimate throughput.** Take throughput from the collector's own committed pages. The depth *slope* still applies — deeper pages cost more for warm and cold clients alike — but its intercept and scale must be re-anchored on measured collector output.

### Only TOW and PVTTOW carry event dates

Confirmed on the live traversal, not just the earlier 20-row samples: of 18,878 rows collected by the blank ascending run, **18,758 are dated**, and all but one of those are TOW or PVTTOW. Because the traversal sorts `TOW_DATE ASC`, the dated rows are collected first — the 242,509 TOW + PVTTOW rows occupy the first **12,126 pages**, and the remaining 15,755 pages hold only undated records.

Those undated records cannot be placed on a time axis, and the largest type among them, STLVEH at 178,530, is covered more fully by the 447,609 official motor-vehicle-theft rows already imported. Page 12,126 is therefore the point at which a tow-focused traversal has what it came for.

**Corrected 2026-09-30.** The 12,126 is the dated rows' advertised count divided by 20, a forecast made from the 2026-09-21 counts, not a place the traversal reached. The first page with no dated row was 12,184, and the dated rows ended on page 12,183; the traversal's "12,205" is the last page its chunk committed, after a 22-page overshoot into the tail, and the source had gone on listing dated rows for six more days. The undated tail is about 15,700 pages at the 2026-09-21 advertised counts, not a fixed 15,755, and it moves while it is read. Dated rows listed after that morning sort before the tail, so resuming the traversal does not read them; `recheck --recent` does (see *Reading past the frontier: `recheck --recent`* at the end of this file). See also *2026-09-30: where the dated pass ended, and what it still lacks*.

### The advertised total is not a reliable completion target (2026-09-21)

Mid-traversal probing found the blank search's advertised record count **changing within a single sequence of requests**, minutes apart, in both sort directions:

| Page probed | Advertised total |
| ---: | ---: |
| 1, 84, 85, 86, 17,515 | **350,306** |
| 17,516, 17,517, 20,000, 27,879, 27,880 | **557,618** |

Page 27,880 still returned a full 20 rows, so the archive itself is full size and the 350,306 figure was wrong — not a purge. Earlier the same day the count read 557,574, then 557,579, then 557,590. Treat it as a live, sometimes-degraded display, never as proof of how much exists.

**Consequence for collection:** completion is decided by reaching a page with no Next link, not by dividing the advertised count by 20. A run must not be reported complete because it collected "enough" rows, and a drop in the advertised count must not be read as records being deleted.

### Intermittent unparseable pages

At page 85 the collector halted with `results table headers not found` (exit 3). The same page, refetched minutes later with the identical URL, parsed normally and returned 20 rows dated Nov 16–17, 2022. Page 340 then failed the same way about half an hour later, and that one was characterised directly: HTTP 200, 5,324 bytes, title `Results - Find My Car`, no results table anywhere in the body, and the text **“Error: No Results Found”** where the table should be. A sweep of pages 338–500 minutes later returned 20 rows each, page 340 included. The bad window lasts minutes and moves around; this is the same fault recorded above for FRGNREC.

Failing closed is correct — the checkpoint must not advance past a page that was never parsed. But the source's own error page is a distinguishable thing, so the collector now names it instead of guessing:

- `parse_results` raises **`TransientSourceFault`** when a table-less page carries the source's `No Results Found` wording, and plain `ParseError` when the markup is broken in any other way.
- `TransientSourceFault` subclasses `ParseError`, so any caller that has never heard of it still fails closed.
- The CLI maps it to **exit 5** (`source_fault`), the existing transient code, rather than exit 3 (`schema_changed`). A supervisor waits and retries the same page instead of abandoning a multi-day traversal.
- One exception keeps an honest empty search honest: on **page 1 of a run that has never seen a row**, `No Results Found` is the correct answer to a search matching nothing, so the run finishes `complete` / `no_results`. Any deeper page was reached by following a Next link, so the same answer there contradicts that link and is the source faulting. Resumed runs carry `rows_seen > 0` and so are never misread as empty.

The supervising driver keeps its exit-3 retry (four attempts, five-minute intervals) as a backstop for table-less pages that lack the marker. Access denial (exit 4) remains an immediate, permanent stop.

**A bad window has more than one shape.** On 2026-09-22 the run halted at page 745 with a different message — `a page with no rows still offers a next page` (`ingestion/cpd.py:460`): headers parsed normally, the row set was empty, and pagination still offered page 746. A read-only probe of pages 745 and 746 minutes later returned the familiar 5,324-byte `No Results Found` page for both. So the same outage presents at least two ways:

| Shape | Detection | Exit | Handling |
| --- | --- | ---: | --- |
| No headers, `No Results Found` present | `TransientSourceFault` | 5 | Retried with capped backoff |
| Headers intact, zero rows, Next link offered | `ParseError` at the pagination guard | 3 | Four retries at five-minute intervals, then a hard stop |

The second shape is deliberately **not** reclassified as transient. A next link implies more data, so an empty row set alongside one is genuinely contradictory — and a schema change that broke only the row selector while pagination kept rendering would look exactly like this. Silently retrying it would violate the fail-visibly rule for schema changes. The bounded exit-3 retry is the right balance: a few-minute outage is ridden out, while a page that never recovers still stops the run visibly rather than being explained away.

**A third shape: the response is stalled, not refused.** On 2026-09-23, after six hours of sustained collection, chunks began running 4m42s ≈ 282 s and committing nothing — which is `--retries 3` × `--timeout 90` plus delays, i.e. every attempt timing out. No error page was involved.

This one is not a property of the page. Probed read-only at the same minute the driver was failing on them, with the collector's exact URL shape (blank search, `sortdir=ASC`):

| page | secs | rows | `active_page` |
| ---: | ---: | ---: | ---: |
| 12 | 4.31 | 20 | 12 |
| 1,437 | 22.32 | 20 | 1,437 |
| **1,438** | 15.38 | 20 | 1,438 |
| 1,439 | 10.93 | 20 | 1,439 |
| 1,440 | 8.45 | 20 | 1,440 |
| 1,460 | 12.38 | 20 | 1,460 |

Every page the sustained client could not get returned 20 rows with the correct `active_page` to a fresh one, at costs matching the depth model — and page 12 answered in 4.31 s against the 8.24 s shallow baseline, so the source was not slow in general. **The variable is the client's history, not the offset.** Treat this as the source throttling a long-running client by stalling its responses.

Two practical consequences:

- **Do not read it as a bad offset window and do not skip the page.** It recovers: after the failures at page 1,437 the run resumed unaided and advanced to 1,496 at 16.2 s per page, clean speed for that depth.
- **Depth makes it likelier.** A request at page 1,500 occupies the source ~17 s against ~8 s at page 300, so an unchanged request rate is roughly double the server-side work deeper in the traversal. Expect stall episodes to grow more frequent with depth even though the delay never changes.

### Advertised per-type counts, for expectation-setting

`TOW` is **not** the largest record type in this source:

| Record type | Advertised |
| --- | ---: |
| PVTTOW (private tow) | 184,837 |
| STLVEH (stolen vehicle) | 178,520 |
| TOW (municipal tow) | 57,652 |
| CTYTAG | 16,408 |

A completed traversal should therefore show private tows first, CPD stolen-vehicle rows second, and municipal tows a distant third. Separately, the dashboard's Stolen Vehicle figure also carries 447,609 official theft reports from the Chicago Data Portal, so stolen-vehicle records will outnumber municipal tows by roughly an order of magnitude once collection finishes.

### The two tow types occupy different eras, so counts fill in unevenly (2026-09-23)

Measured over the 27,480 rows collected by page 1,392, with the traversal front at event date 2023-06-04. The two dated types are not interleaved the way a single date-ordered stream suggests:

| Type | Before 2022 | 2022 | 2023 (to June) |
| --- | ---: | ---: | ---: |
| PVTTOW | 21 | 6,006 | 19,875 |
| TOW | ~1,100 | 182 | 95 |

**PVTTOW's archive effectively begins in 2022.** Twenty-one rows precede it across nine years, then the volume arrives all at once.

**TOW runs the other way**: thinly and continuously from 2000, never more than ~200 in a year, totalling about 1,375 across that entire period. Against an advertised 57,661, that puts roughly **97% of municipal tows in 2024 or later** — a part of the archive the traversal has not reached.

Two consequences for reading the dashboard mid-run:

- The municipal `TOW` count stays near 1,400 for most of the traversal and then climbs steeply. In the ~215,000 dated rows still to collect, TOW should be about **26%** of rows against the **0.4%** it yields at the 2023 front. A flat TOW count mid-run is the expected shape, not a collection fault.
- That 26% is inferred from the advertised 57,661, and advertised counts are recorded above as drifting. It was recorded as a **prediction with a checkpoint**: TOW should pick up sharply once the front crossed into 2024, near page 2,600, and if it did not, the advertised total was wrong.

**That checkpoint did not hold, and its second half was wrong too (2026-09-24).** The front crossed 2024-01-01 near pages 2,760–2,815 and TOW stayed at about 1/day through early April 2024. That does not show the advertised total is wrong; the steep rise simply comes later — TOW density climbs through 2024 and runs 60–115/day across 2025–26, and blank pages in mid-2025 are roughly 45% TOW. The forecast stands as written above because it was made; the measurement replaces it. See the 2026-09-24 audit below.

**The two shapes are sequential, not alternative.** Observed twice, at page 745 and page 800: the run halts on `a page with no rows still offers a next page`, and a read-only probe minutes later finds that page *and its successor* serving the 5,324-byte `No Results Found` document. The empty-table-with-intact-pagination is the **leading edge** of a bad window; the full error page is the same outage a little further in. That is why the stricter exit-3 handling on the first shape is worth keeping: it catches the degradation early, before the source stops answering at all.

Frequency is not yet characterised. Bursts of clean collection before a bad window have measured 84, 257, 45 and 54 pages — too variable to support any claim that sustained sequential requests provoke it, and no basis for lengthening the 2-second delay. Recorded as an open observation, not a cause.

## 2026-09-24: why municipal TOW is low (audit)

The dashboard shows far fewer municipal tows (`TOW`) than private tows (`PVTTOW`) or stolen vehicles (`STLVEH`). **Nothing is being dropped, remapped or miscounted.** Three separate things produce the gap:

1. The historical backfill runs oldest-first and has not reached the years where municipal tows actually are — about 97% of them are dated after the traversal's current front.
2. Find My Car itself keeps very little old municipal-tow history, and what it keeps behaves like a rolling operational list rather than an archive.
3. `STLVEH` is dominated by the official Crimes dataset, 2001–2026, which is a different population altogether.

Even when the traversal finishes, municipal tows stay a distant third: the source advertises about 57.7k TOW against about 185k PVTTOW.

### What has been collected is correct

Record types are stored exactly as the source's Record Type column gives them, trimmed and uppercased; nothing in the pipeline remaps or reclassifies TOW or PVTTOW. An upstream TOW-only probe counted **1,612** TOW records dated on or before 2024-02-29 where the database held **1,610** — 99.9%, a two-row difference well inside the drift these advertised counts show between reads. The TOW that has been collected is right; there is simply not much of it yet.

### Almost all municipal tows are dated after the front

Measured 2026-09-24T01:50Z. The blank ascending traversal (run `979e18b8`, started 2026-09-21T16:46:43Z) had committed page **3,472** of about **12,126** dated pages — about 27,881 in total — with its ascending front at event date **2024-04-09**. The database then held **TOW 1,692** and **PVTTOW 66,486**.

Estimated upstream TOW by year, from anchors in a TOW-filtered probe. Approximate, and resting on advertised counts that this file records as drifting:

| Dated | Upstream TOW, estimated |
| --- | ---: |
| up to 2023 | ~1,565 |
| 2024 | ~4.4k–4.6k |
| 2025 | ~27.8k |
| 2026 to late September | ~23.75k |

About **97%** of the ~57.7k advertised TOW is dated after the front. Upstream TOW density measures about 0.7/day in 2023 and about 1/day in early 2024, rises through 2024, runs 60–115/day across 2025–26 and reaches about 144/day in the most recent month. PVTTOW is dense from about 2022-11-13 onward at about 130/day. That is the whole shape of the complaint: an ascending traversal whose front sits in 2024 has passed through years that are thick with private tows and nearly empty of municipal ones.

### The source keeps very little old municipal-tow history

Find My Car holds **252** TOW records for 2023. The Inspector General's August 2026 audit of the Department of Streets and Sanitation's auto-pound administration counts **80,976** City impoundments that year (Central 22,964 + Doty 25,408 + Sacramento 32,604; O'Hare excluded). For 2023 the public search is not an archive of municipal tows, it is a residue of one.

No retention rule is published anywhere — not by CPD, not by the City, not in statute. **Unverified:** a TOW-filtered re-probe suggested a net loss of at least about 247 rows dated on or before 2026-09-21 over about 57 hours, with no comparable loss in PVTTOW, which is what a rolling operational list would look like. Those readings were not saved, so the direction is a hypothesis and the number indicative only.

### STLVEH is a different population

The site's 447,609 STLVEH rows are the official Chicago Crimes dataset, 2001-01-01 through 2026-09-11: reported motor-vehicle thefts over 25 years, not Find My Car operational records. Setting that figure beside a tow count compares two unrelated populations.

### The official Towed Vehicles dataset adds nothing here

`ygr5-vcbg` is a rolling 90-day window — **7,326** rows dated 2026-06-26 to 2026-09-23, about 81/day — listing pound destinations only and excluding private tows. Its copies `q2wg-bxsg` and `jw6v-43r9` add no history. Under this project's rule (map occurrence blocks, never pound or storage addresses) it cannot be mapped at all. It stays documented and is not ingested.

### Offset pagination re-serves rows, and therefore skips them

`TOW_DATE` carries no time part, and in 2022–2024 roughly 84–174 PVTTOW rows share each day, so a date-only sort leaves same-date rows in an order the source does not hold stable across requests. Over pages 1–3,397 the traversal read **67,940** positions and obtained **66,634** distinct new rows: **1,306** positions re-served a row already held, which implies roughly the same number never served at all, mostly 2023 PVTTOW. About 2%. Pre-2022 pages, where few rows share a date, show none of it. **Corrected 2026-09-25, below:** the inference holds only in part. Some re-served positions are the source listing one record twice, which loses nothing; the ones that do cost rows are dates read across the source's 30-minute rebuild, and those rows can be read back.

This is separate from the deliberate replay of the last committed page on resume. The collector now counts the effect instead of leaving it inferred: each committed page records in its private cursor how many of its rows this run wrote itself and was served again at a later offset (`repeats`) and how many were written by something else (`already_held`), and logs both per page. "Something else" is an earlier sample **or another scope's pass that ran between two chunks of this run** — the documented TOW workflow. A row counts as re-served only if it was first seen while this run, and not another, held the source; without that distinction a TOW pass writing tens of thousands of rows ahead of the blank front would be counted as re-serves and swamp the ~2% the measurement exists to take. The probe for a second sort key or an event-date filter found neither; the recovery route it found instead is below.

### Defects found, and what changed

- The site's backfill explanation vanished whenever a chunk ended `failed`/`source_fault` or the heartbeat went stale, which is exactly when a reader most needs it. The warning is now emitted whenever the CPD backfill is in progress, whatever the run's momentary status.
- Two run reasons, `source_fault` and `no_results`, published as `null`. Both are now in the public reason allowlist.
- Nothing showed how far the traversal had got. The private cursor now carries a `frontier_date` per committed page, `/api/meta` publishes it as `backfill.frontierDate`, coverage text reads "collected oldest first, up to {date}", and the monthly chart shades later months as not yet collected.
- Status was derived from the source's latest run of any scope, so a short filtered run could flip CPD to `ready` mid-backfill. Status now comes from the **coverage run** — the latest broad-scope run — while `latestRun` keeps its existing meaning.
- Resume only ever considered a source's single latest run, so a TOW-only traversal would have destroyed the blank run's resumable cursor. Resume is now **by scope**: a TOW-only DESC run and the blank ASC run coexist, and a later blank ASC pass still continues run `979e18b8` from its cursor, whichever supervisor runs it — resume is a property of the collector, not of the driver above it.
- Scope isolation opened a hole in `--reset`, which deletes **every** row of the source: the other scopes' runs stayed resumable and would have carried on from a cursor pointing into pages that no longer existed, with the site still reporting the coverage they represented. A reset now retires every run of that source, so each scope starts again from its first page.
- `ingestion traverse` ignored SIGINT and SIGTERM: it printed the collector's stop message and launched the next chunk anyway, so stopping it took a second signal that killed a collector mid-page and left its run `running`. The driver now starts no further chunk once a stop is requested — checked before each chunk and before each backoff — and exits 130. Its stop message no longer claims a page or a run it does not own.
- The driver announced `TRAVERSAL COMPLETE` on a chunk that collected nothing, whenever a completed run of the same scope and direction was already in the database: re-running a finished TOW pass while the blank traversal held the lock exited 6, and the driver reported success and exit 0. Fatal exits and unparseable pages are now judged before the run's status.

That last change makes a targeted pass practical. At about 2,884 pages a TOW-only DESC pass needs about 3.4–9.1 awake hours: 4.3 s/page over its first 50 pages, 11.4 s/page at the blank run's long-run clean rate. Compare that with the days the blank traversal still needs to reach page 12,126. Row identity does not depend on query scope, so the two passes dedupe against each other, and the filtered pass recovers some of the rows the blank one skipped in the TOW range.

**Start that pass with `--refresh`, or it will not start at all.** Resume is by scope, and a TOW/DESC run already exists: the 2026-09-20 sample `fcd03a08`, `partial`/`budget_reached`, schema version 1, cursor `{"committed_page": 2}`, signature identical to the one a TOW/DESC pass builds today. Without `--refresh` the driver resumes that sample at page 2 — it replays page 2 and never requests page 1, silently dropping the ~20 newest municipal tows as of the moment it starts, while the pass still ends `traversal_complete`, `/api/meta` still lists `TOW` in `backfill.coveredTypes`, and the site still tells readers that a separate pass has read Tow records across every date.

```bash
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
python3 -B -s -m ingestion traverse --type TOW --sortdir DESC --refresh
```

`--refresh` is passed to the first chunk only: it starts a fresh TOW/DESC run at page 1, and every chunk after it resumes *that* run. Never pass it for the blank historical traversal — there it would discard run `979e18b8`'s cursor and begin again at page 1.

**Only one CPD collector may hold the source at a time.** `ingestion/locks.py` takes a single exclusive advisory lock per (database, source), and both passes are the same source, so a TOW pass can only run while no other CPD collector is collecting. A second collector exits 6, which `traverse` treats as fatal and stops on at once. Stop the blank traversal first, or wait for it to finish.

**The boundary pause belongs to `ingestion traverse`, not to the run in flight.** The live traversal is supervised by `data/research/crawl_driver.py`, the standalone driver that `docs/PROGRESS.md` still gives as the restart command. That driver has no dated/undated check, so it will cross page 12,126 and keep going into the undated tail; it reads the source's latest run of *any* scope rather than the one it is supervising; and it treats exit 6 as transient rather than fatal. The pause at the boundary and the scope-filtered progress line apply only once that driver is stopped and collection is restarted from the project root with `python3 -B -s -m ingestion traverse`, which supersedes it.

## 2026-09-24: one record the source will not render, and the page that carries it

Probed read-only with a fresh client, aggregate observations only. Find My Car answers **HTTP
500 in about a second** for any results page that happens to contain one particular record,
while the pages on either side return 200 with 20 rows each:

| Pass | Failing page | Neighbours checked | All 200, 20 rows |
| --- | ---: | --- | --- |
| TOW, `sortdir=DESC` | 386 | 385, 387, 388, 389 | yes |
| TOW, `sortdir=ASC` | 2,502 | 2,499, 2,500, 2,501 | yes |

Both failing pages sit inside the dense tow date **2026-08-03**, and the two passes read that
date from opposite ends, which is what makes this one record rather than one offset. The
failure follows the row: the list shifts as tows are added and released, so the page that
fails moves over time. Nothing about the record itself was captured or is needed — the page
never renders, so there is nothing to read.

This is a fourth shape of bad page, distinct from the three above. It is not the table-less
`No Results Found` page, not the headers-intact-but-empty contradiction, and not a stalled
response: the status line is an honest 500, it is immediate rather than slow, it does not
recover on a later refetch, and it is reproducible from a client with no history.

**It stopped a traversal outright.** The collector re-fetches its last committed page at the
start of every invocation, so a page it cannot read is a wall. The TOW DESC pass (run
`61e59c40`) crept 383 → 384 → 386 and then **stalled for 1.7 hours across 25 chunks**: each
chunk replayed page 386, took three HTTP 500s in about 20 s, exited 5 (`request_failed`), and
the supervisor backed off. At twelve strikes it would have abandoned the run. The blank
ascending traversal will reach the same record near 2026-08-03 and stop the same way.

### How the collector handles it now

`RequestFailed` now carries the HTTP status of every attempt, so a caller can tell "every
attempt was a 500" from a timeout, a connection error or a mixed failure. Only the first case
is treated as a page the source will not render, and even then only with page-specific
evidence:

- **Replay tolerance.** If the *replay* of the already-committed page fails with all-500, the
  run logs the fact and continues at the next page; refusing to is what the stall above was.
  The rows that page was committed with are held, so the run can resume from it — but this is
  **not** loss-free, as the first version of this section claimed. A page that answers 500
  cannot have been the page that was committed, so the unrenderable record has shifted onto it
  since, and rows shifting with it are exactly what the replay exists to catch: ascending, a
  release ahead of the frontier moves rows up onto the replayed page and nothing serves them
  again. A counter in the private cursor records how often this happened, and `/api/meta`
  discloses it alongside the skipped pages.
- **Neighbour-checked skip.** A *forward* page that fails with all-500 is never skipped at
  once; a transient 500 must not cost rows. The collector fetches the next page as a probe.
  If that also fails, or is not a valid results page with rows, the original failure is
  raised exactly as before and the existing retry policy handles what is then an outage. Only
  if the neighbour reads normally does the collector wait 60 s and try the page once more, and
  only if it is still all-500 is the page recorded as skipped and the traversal continued.
- **Allowed by depth, capped within a window.** Two bounds, both checked before a page is
  skipped, either one ending the run `failed`/`source_fault` rather than skipping its way
  through an outage. *Across the run:* one skip per 50 pages reached, never fewer than 10 —
  `skip_allowance(page) = max(10, page // 50)`. *Locally:* at most 10 skips in any 200
  consecutive pages — `recent_skips` counts the skips already recorded within 200 pages of the
  page in hand, from the page numbers the cursor already carries — so a burst cannot spend at
  once the allowance a deep run has not used. The evidence above is what rules one skip in;
  these bounds only catch a source failing *broadly*, which is a rate, and a rate has two
  readings: the average since page 1 and the recent one. The fault message says which bound
  was reached and with what numbers. Unreadable replays are counted separately and never
  against either.
- **Disclosed.** Each skip is recorded in the private cursor with the frontier date it sat
  near (no date when the last committed page was all undated: past the dated range the
  frontier stays on the last dated day, which the skipped records are not near), and an
  unreadable replay in its own counter. A run that finishes without committing
  another page writes both into its cursor before it ends, since a complete run is never
  resumed to rebuild them. `/api/meta` sums them per scope — over that scope's latest run
  *and* its last finished traversal, so a one-page sample run afterwards cannot erase what a
  completed pass could not read — and publishes one aggregate warning: how many pages, up to
  how many records, and the dates they sat near. The site shows it with the other coverage
  notes. Page numbers stay internal, and the warning persists after a traversal completes,
  which is precisely when nothing else would still say records are missing.

A skipped page never advances the frontier date, so the front still means what it meant. The
loss is real and bounded: up to 20 records per unreadable page, minus whatever the live offset
pagination happens to serve again at another position.

### 2026-09-24, evening: these records are common enough that a flat cap of ten runs out

The TOW DESC pass (run `61e59c40`, 2,883 pages, ~57.7k rows) spent a flat allowance of ten by
page 1357 — at pages 461, 611, 874, 1058, 1118, 1180, 1284, 1309, 1323 and 1357, each on its
own neighbour read and 60 s recheck — and then stalled at five further points (tow dates
2025-10-16, 2025-10-06, 2025-08-12, 2025-05-13, 2025-01-02), one of them reaching 11 of the
supervisor's 12 strikes. Two of those five it got past by drift: the unrenderable record
shifted *onto* the page being replayed, which the replay rule passes, and the run's
`replay_unreadable` counter rose to 3 (the first of the three was the morning's wall at page
386, before the cap was spent). The other three eventually read, for a reason the logs do not
show: `traverse` records a failed chunk's exit code, not its error text, so it is not known
that those stalls were all-500 pages at all. A fresh read-only probe confirmed two of the
skipped points are records the source will not render rather than intermittent errors:

| Pass | Failing page | Tow date | Requests | Neighbours checked |
| --- | ---: | --- | --- | --- |
| TOW, `sortdir=DESC` | 458 | 2026-07-18 | 500 on 5 of 5 | 455–457, 459–462 all read |
| TOW, `sortdir=DESC` | 1,354 | 2025-11-23 | 500 | 1,353, 1,355–1,359 all read |

The probe drift also matches the record: page 458 and page 1,354 are the pages skipped at 461
and 1,357, the record having moved back three pages as tows were released. So the pass met
**between 11 and 16 such records in 2,883 pages — one per 180 to 260**: eleven are evidenced
(the ten skips and the morning's page-386 wall), and the five stalls may or may not have been
five more (a second pass a day later says four of them probably were; see below). The blank
ascending pass is at page ~4,440 of 12,000+ with every record type still ahead, so a flat ten
runs out partway through and leaves the rest of that pass relying on
drift or luck to stay under twelve strikes. Hence the depth-scaled allowance: one per 50 pages
is several times the observed rate, while past page 500 a run more than 2% of whose pages are
unreadable still stops visibly (below that the floor of ten applies, so a 200-page run can skip
ten and finish). Its densest 200-page stretch, pages 1158–1357, held five skips; the 10-in-200 window is set
at twice that. The supervisor's progress line prints
`skipped_pages=<skipped>/<allowance>`, which is headroom against the whole-run allowance only —
the window is not shown there, and the fault message is where that bound shows up.

Three limits remain, recorded rather than engineered away:

- **The last page is still a wall.** The skip needs a readable next page as evidence, so an
  unrenderable record on the final page of a traversal fails the run as before. The TOW record
  sits hundreds of pages from either end.
- **The evidence is strong, not proof.** A skip needs six consecutive 500s on one page across
  about a minute, bracketing a clean read of the next page. Stalls that meet it do happen: the
  morning's page-386 stall was three 500s per chunk, and two of the evening's five stalls were
  passed as unreadable replays, which only happens when every attempt on the page answers 500.
  The other three stalls read in the end, and the collection logs do not record which error
  they gave — `traverse` keeps a failed chunk's exit code, not its error text — so they may
  have been intermittent 500s too. An intermittent 500 that passes the evidence rule therefore
  cannot be ruled out. If a period of heavy intermittent 500s ever produced false skips, the
  two bounds and the public warning bound what it can cost and say so — subject to the limit
  below.
- **False skips are bounded by rate, not by a small total.** Neither bound stops an episode at
  the first sign of one, and the window is a cap on density, not on the total. *A tight burst*
  runs into the window: up to 10 pages — up to 200 records — lost in any 200 consecutive pages,
  and the next skip ends the run. *A steady episode at or below that local rate* never trips
  the window at all; the whole-run allowance is what stops it, and only once the skips catch up
  with it. Simulated on the real `skip_allowance` and `recent_skips`: a run at page 4,437
  carrying 14 skips and then skipping one page in 20 keeps 9 inside the window throughout, and
  runs to page ~6,900 and ~123 further skipped pages before the allowance stops it (that
  allowance is about 88 at page 4,436 and grows by one per 50 pages deeper). Each of those
  skips still needs its own neighbour read and 60 s recheck, and each is recorded in the cursor
  and disclosed in the public warning, so the loss stays evidenced and visible.

**Note, 2026-09-26 (written, not yet deployed):** the statements above that `traverse` keeps a
failed chunk's exit code and not its error text describe every stall recorded so far and stand
as written. From this change onward the transient-failure line also carries the collector's own
one-line reason, appended after the unchanged `transient failure {n} (exit {code}), sleeping
{s}s` prefix. That names the fault: the source's own "No Results Found" page, the skip bound, a
non-retried HTTP status, an exhausted retry budget with the class of the last error
(`HTTPError` against `URLError` or a timeout), an operator stop, or an unhandled crash's
exception type — never its message. What it does **not** name are the statuses behind an
exhausted budget. A status that is never retried — a 404, a 400, an unfollowed 308 — is named
on its own, because `RequestFailed` is raised there as `request failed with status {code}`;
no 5xx reaches that branch, since every 500 is retried. The exhausted-budget message instead
carries the attempt count and that class name only, never its `statuses`, so a page answering
500 on every attempt reads exactly like a mix of 500s, 503s and 429s; a stall of the kind
above still would not be evidenced as an all-500 page by this line alone. The sanitization is
this line's: the fatal, schema-fault and abandoned paths echo a raw tail of the chunk's stderr
(or of its stdout when stderr is empty, as for a SIGKILLed chunk) as before.

### 2026-09-25, evening: the blank pass skips on four of the five stall dates

The blank ascending pass (run `979e18b8`, every record type) reached the same dates about a
day after the TOW pass and recorded its own skips. Each skip carries `after_date`, the newest
tow date committed before the unreadable page, so the page it skipped begins on that date or
later. Four of the TOW pass's five stall dates reappear there:

| TOW pass stall (DESC) | What the TOW pass did | Blank pass skip (ASC) |
| --- | --- | --- |
| pages 1495–1496, 2025-10-16 | unreadable replay (drift) | page 8566, after 2025-10-16 |
| pages 1516–1517, 2025-10-06/07 | unreadable replay, 11 of 12 strikes | page 8478, after 2025-10-06 |
| pages 1753–1754, 2025-08-12/13 | eventually read | pages 7901 and 7910, after 2025-08-12 and 2025-08-13 |
| page 2171, 2025-05-13 | eventually read | page 6870, after 2025-05-13 |
| page 2571, 2025-01-02 | eventually read | no skip; the blank pass read through |

A blank-pass skip meets the full evidence rule: six consecutive 500s on one page across about
a minute, bracketing a clean read of the next page. Two independent passes, a day apart, in
opposite sort orders and with different page alignments, failing on the same tow date is
hard to explain by intermittent errors. So the two "eventually read" stalls on 2025-08-12/13
and 2025-05-13 were most likely unrenderable TOW records as well. The TOW pass got past them
most likely because the record drifted onto a page already committed, not because it
rendered. If so, the record itself was never collected. The fifth, 2025-01-02, is still
unexplained. That puts the TOW pass near the top of its range: about 15 of the 16 candidate
records.

This is inference from dates, not a record-level match. Neither pass can see the unreadable
record, and no probe was run, because probes need the collector stopped.

The blank pass's other eight skips fall on dates where the TOW pass logged no failed chunk
at all: 2025-05-10, 05-18, 06-08, 06-15, 08-09, 08-30, 10-09 and 10-15. With its allowance
spent, the TOW pass would have stalled visibly on any unrenderable TOW record in its path. So
those eight are either records of other types or records that became unrenderable after the
TOW pass read those dates. The logs cannot say which.

Density, for the window bound:

- The blank pass has recorded 13 skips so far, the first at page 6,836 (2025-05-10).
- 4 in pages 8,397–8,596, against the window's 10 in 200.
- The pass covers about 9 pages per tow day here (pages 8,468 → 8,596 for 2025-10-05 → 10-19),
  against about 2 for the TOW pass. So each TOW record the TOW pass met is spread over about
  four times as many blank-pass pages.

## 2026-09-25: the re-serves come from a 30-minute rebuild, and the lost rows can be read back

Task F asked whether the D1 loss (offset paging over a date-only sort) could be recovered. The
crawl was paused for this work (03:35–04:10Z) so the source saw one client. All work was
read-only: the scripts `data/research/d1_refresh.py`, `d1_probe.py` and `d1_collide.py`
(ignored) open the database `mode=ro` and print dates, counts, positions and column names only.

### No second sort key, no date filter

The results page offers one sort column at a time: `TOW_DATE`, `HDVEHICLE_TYPE_CODE_CD`,
`INVENTORY_NO`, `RD_NO`, `LDVIN`, `LDLIC`, `LDLIS`, `LDVYR`, `LDVMA`. The search filters are VIN,
plate, plate state, model year, make, RD number, record type and the two colours. There is no
date filter and no page-size parameter. `INVENTORY_NO`, the one column that might order rows
uniquely, was blank on every sampled row. Crafted or compound sort values were not tried, since
that goes beyond the site's ordinary controls. So the route the plan named is closed.

### The source rebuilds its listing about every 30 minutes

The collection logs hold 151 chunks that failed with exit 5, which means the source faulted.
Seventy of them failed in four clock minutes:

| Clock minute | :27 | :28 | :57 | :58 | each other minute |
| --- | ---: | ---: | ---: | ---: | ---: |
| Failed chunks | 20 | 11 | 25 | 14 | 1–5 |

The re-served rows follow the same clock. Taking each rebuild instant that fell while the
traversal was inside one tow date's pages:

- In 18 of 21 such instants, the date most re-served afterwards was that same date.
- About 82% of the re-serves attributed to one instant fell on a single date.
- The two passes cross-check each other. The TOW-only pass found 5 TOW rows on dates the
  ascending pass had already read. Three of the five lay on dates an ascending rebuild had
  straddled. Those straddled dates hold 1.15% of the TOW rows on passed dates, so the chance
  of three or more landing there is about 1.5 × 10⁻⁵.

The model this supports:

- At each rebuild, the source reorders rows that share a tow date.
- Between rebuilds, the order is stable.
- A date whose pages are all read within one period loses nothing.
- A date whose pages straddle a rebuild is served partly twice, and partly never.
- With a pure reshuffle, the rows never served equal the rows served twice. When the chunk
  that met the rebuild failed and restarted, the collector replayed its last committed page
  first, so the loss is one page (20 rows) fewer than the re-serves.

### A live re-read confirms it (predictions pre-registered)

`d1_probe.py` located each date's first page, then read all of its pages within one period. It
waited out the :26:30–:31:30 and :56:30–:01:30 bands, then re-read the first page to check the
order had held. The predictions were written down before the probe ran: band dates would show
rows not held, and short-only dates and controls would show about none.

The column groups are:

- **Kind, Date, Re-served in the crawl:** which date was probed, and how many rows the crawl was
  served twice there.
- **Served, Distinct, Repeats in one read:** what the probe's single read returned.
- **Held, Served but not held, Held but not served:** that read compared with the database.

| Kind | Date | Re-served in the crawl | Served | Distinct | Repeats in one read | Held | Served but not held | Held but not served |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| band | 2023-05-13 | 67 | 189 | 187 | 2 | 142 | **45** | 0 |
| band | 2023-09-02 | 67 | 193 | 186 | 7 | 138 | **48** | 0 |
| band | 2023-06-10 | 48 | 183 | 181 | 2 | 153 | **28** | 0 |
| band | 2023-05-25 | 39 | 139 | 136 | 3 | 117 | **19** | 0 |
| band | 2024-04-19 | 38 | 162 | 162 | 0 | 144 | **18** | 0 |
| short only | 2023-08-22 | 3 | 107 | 99 | 8 | 99 | 0 | 0 |
| short only | 2023-09-01 | 2 | 165 | 159 | 6 | 159 | 0 | 0 |
| short only | 2023-08-25 | 2 | 134 | 128 | 6 | 128 | 0 | 0 |
| control | 2023-01-07 | 0 | 194 | 192 | 2 | 192 | 0 | 0 |
| control | 2023-02-11 | 0 | 189 | 186 | 3 | 186 | 0 | 0 |
| control | 2023-02-18 | 0 | 204 | 203 | 1 | 203 | 0 | 0 |

Every read stayed inside one period, and in every read the first page came back in the same
order.

- **Band dates held a lot of missed rows.** The five band dates had 158 rows the traversal had
  never been served, 19% of their 852 records. On each date the missing count is 19–22 below
  its re-serve count, which is the one replayed page.
- **The other six dates missed nothing.** The short-only dates and the controls showed no
  missing rows.
- **Nothing was dropped.** No held row was absent from its date, so the source had not removed
  or altered any of these records.
- **Rows are not being back-filled.** Nothing new was added to these 2023 dates, which is why
  the controls read 0 and not a small positive number.

One prediction failed: that a stable read would repeat nothing. Ten of the eleven reads did
repeat rows, 40 in 1,859 positions. The next check explains it.

### Some records are listed more than once, and that loses nothing

`d1_collide.py` read 2023-08-22 and 2023-09-01 twice, back to back, within one period. For each
row identity served more than once, it compared all 13 columns of the copies. Both reads
returned the same order.

- All 11 repeated identities were identical in every column.
- Each sat at the same positions in both reads.
- Most were adjacent. Some were 10–88 positions apart. One record appeared five times.
- Ten of the eleven carry only a plate, with no VIN and no RD number. The other carries only a
  VIN.

The source's listing simply contains these records more than once. The collector's identity
counts each such record once, which is correct.

This also explains the short-gap re-serves: a duplicate pair split across a page boundary shows
up as a re-serve on the next page. Such re-serves are not skips. The page census cannot see a
pair inside one page, because it checks before the page is written.

### What it costs, and how to get the rows back

The earlier reading, that 1,306 re-served positions implied about as many skipped rows, is
superseded:

- **Duplicates cost nothing.** Duplicate listings account for some of those re-serves.
- **Replays offset part of it.** Each rebuild-time restart's replayed page makes up 20.
- **All the real loss is on dates read across a rebuild.** Up to page 5,252, run `979e18b8`
  read 97 dates whose span overlaps a rebuild band. A date's span runs from its first row
  first seen to the first row of the next date. All five band dates are among the 97; the
  controls and two of the three short-only dates are not.
- **Re-reading them is cheap.** Re-reading those 97 costs about 820 pages plus a few locating
  reads per date, roughly three hours of awake time at the probe's pace. The five worst
  yielded 158 rows. The total across the 97 is measured by re-reading them, not estimated
  here. The 97 belongs to page 5,252, and the candidate set grows as the frontier advances, so
  take the current date count with its frontier from *Targeted recheck* below. The 820 is a
  rough pre-tool estimate arrived at a different way, and it is not that subsection's page
  count: the tool costs a date at `held // 20 + 1` pages and puts all 108 candidate dates at
  frontier 2025-02-09 at 825, so any 97 of those dates come to less than 825, not more. Plan
  from the tool's page counts and read this 820 only as the first order of magnitude.
- **The rest of the traversal will lose rows the same way.** 2025–26 dates are denser than 2023:
  TOW alone runs 60–144 a day there. So each rebuild met there will cost rows until the same
  re-read runs over those dates.

Rows read back this way are ordinary Find My Car rows, with the same identity and provenance.
They are the source's own records, missed only by how offset paging met its rebuild.

### Targeted recheck: `python3 -B -s -m ingestion recheck`

The tool that reads those dates back. It re-reads whole tow-date groups of the blank ascending
listing, each inside one stable period, and stores what the traversal was never served.

**Which dates.** `--auto` derives them from the coverage run — the latest blank ascending run —
and its own timestamps. A date's span runs from the moment that run first wrote a row of the
date to the moment it first wrote a row of the next date it reached, which is the stretch in
which the date's pages were being read; a date whose span contains a rebuild instant is a
candidate. Rows written while the run lay dormant belong to whatever pass was collecting then,
so the dormant gaps recorded in its cursor decide, not a bare timestamp comparison. So does
the stretch a stopped run is dormant in now: it begins at the run's last heartbeat and no
resume has closed it yet, so no cursor holds it, and without it a recheck would credit the
paused traversal with rows another pass wrote since. A run still marked `running` gets no
such stretch, because a collector may be advancing it as the dry run reads. Only dates
behind the recorded frontier are offered (the frontier date itself may be half read), and a
date an earlier recheck verified is not offered again, which is what makes re-invocation the
way to continue. `--dates` reads an explicit list instead, always. The count grows as the
traversal advances, because every further date it passes is one more date a rebuild could have
torn: on the live database the derivation yielded 99 dates, 13,747 held rows and about 737
pages at frontier 2024-12-03; 103 dates, 14,462 held rows and about 775 pages at frontier
2024-12-30; 108 dates (2022-11-15 to 2025-02-01), 15,401 held rows, about 825 pages and 1,365
requests at frontier 2025-02-09, an estimated 5.7 hours at the pessimistic 15 s seed pace; and,
in the latest `--auto` dry run recorded (2026-10-01), after recheck runs had verified 192 of
the 209 dates offered, **17 dates, 3,645 held rows, about 190 pages and 275 requests at
frontier 2026-09-27**, an estimated 4,125 s (1.1 hours) at that pace. Those page and request counts are a lower bound: they are
derived from the rows this database already holds, and the rows a band date is missing are
exactly the point. The hours are awake time, so a machine that sleeps takes longer by however
long it slept. Quote any of these with the frontier it was taken at, never on its own.

**Band constants.** `s = int(epoch_seconds) % 1800`; in band when `s >= 1590 or s < 90`, that
is :26:30–:31:30 and :56:30–:01:30 every hour. Chicago's offset from UTC is a whole number of
hours, so the clock minutes agree in either zone. The evidence is above: 70 of the 151 failed
chunks fall in minutes :27, :28, :57 and :58 against one to five in every other minute, and the
live probe of eleven dates found 158 of 852 rows missing on the five band dates and none on the
three short and three control dates, with every read's first page coming back in the same
order. A read is estimated at `(held rows // 20 + 4 + 2) × the mean of the last five request
durations × 1.25`, seeded at 15 s, and scheduled into a clear window wide enough for it; a date
whose estimate exceeds the 25 minutes between two rebuilds is skipped rather than torn.

**The locating search is scheduled the same way**, and it has to be: a request made inside a
band can be answered with the source's own "No Results Found" page, and so can the neighbour
read that tells one broken page from a source serving nothing, so an unscheduled probe can end
the whole invocation at exit 5 instead of costing its own date. Run 3dd90591 did exactly that on
2026-09-27T07:57:37Z — it started inside the :57 band, began locating its first date at once,
and exited 5 with zero pages read; a group read scheduled to end shortly before a band leaves
the next date's locate in the same place. The locate window is `16 × the mean of the last five
request durations × 1.25`: the full probe bound, 300 s at the 15 s seed and about 120 s at the
six seconds a request the live probe measured. A locate takes a handful of probes in practice,
but the bound is the only number a search cannot exceed, and a locate that overruns its window
meets no verification — it risks the error page, and that ends the invocation. A client slow
enough for the bound to outrun a whole window waits for the opening of the next one, which is
the most clear time there is to give it. A stop is answered in these waits as in any other: a
date stopped before its first group read — in the wait before its locating search, before that
read, before locating again, or inside a search that has absorbed an unreadable probe — was
never attempted and leaves no record, though any page its probes read stays stored; one stopped
after a read keeps that attempt's record.

**A probe says nothing about the date it is looking for**, which is why a page it cannot read
no longer decides one. Run 09cb1149 recorded 2026-06-29 `unreadable` on page 10,931 — a page of
the 2026-06-18 area, and exactly the first guess, which over that run's 52 verified dates fell
73 to 113 pages short of the date's own first page (median 105), for a reason not yet
established (see *What the first guess misses* at the end of this file). No page of 2026-06-29
itself was ever read. A probe that meets an
unrenderable page now carries on from another page inside its bracket: page + 1 first, which
the neighbour read has just shown renders, page − 1 where the bracket has no room for it, and
where nothing unread is left between the two bounds the search hands the upper bound on rather
than guessing. Short of a third such probe in one search, only the group read — the step-back
search, the read and the verification — reports a date `unreadable`; where the unrenderable
page really is a page of the date, that is still exactly what happens, because the step-back
search cannot claim a group begins where it does without reading the page before it. A page
absorbed this way is never probed again in the same search: it would say no more the second
time and would cost another 60 s recheck, and where the bracket closes around it the search
hands the upper bound on instead. Each absorbed probe still counts against the 16, and at most
two are absorbed in one search: each costs the client's bounded retries, a neighbour read and a
60 s wait, so a stretch of broken pages would otherwise hold one locate open for minutes. A
third gives the date up the way every unreadable page used to — on a page that may well belong
to another date, which is why that case says so in a line of its own.

Each absorbed probe also earns the rest of the search a clear window of its own, since it costs
far more than the window reserved for one probe. That is 167a3df's reasoning applied inside a
search: runs ca7a3ce9 (21:57Z, 2026-09-25) and 74d38c9e (10:57Z, 2026-09-28) each halted at
exit 5 when a locating probe of the next date, sent straight after a date given up as
unreadable, landed in a band — PROGRESS.md records it as the *first* probe for 74d38c9e and
says only "a probe" for ca7a3ce9. The window is waited for ahead of the probe it protects, so a
search whose last allowed probe was the absorbed one waits for nothing it could use. And where
a corner settles on the page after one the search has just failed on, and the group read's
step-back can reach it, what that probe cost is added to that read's own estimate: the page has
to be paid for a second time, in retries and another 60 s recheck, and `read_estimate` is built
from reads that succeeded. The read the second locating search schedules is estimated afresh
and refused as `too_large` on the same test as the first, since the wait can only clamp a
reservation wider than a whole window, never find it one to fit in.

**A probe that lands inside a group steps back by that whole group.** A step back is measured
from the rows this database holds between the date and the date the probe's page begins on, and
that count says nothing about the rows of the page's own date lying ahead of the probe. Where
the probe lands inside the date itself there are no rows between at all, so the step is one
page: 2026-09-06 — 355 rows, about 18 pages — was reported `unlocated` because fourteen probes
in a row each held only that date, walking back a page apiece from near its end until the bound
ran out. The same walk happens one group further on, where a probe lands deep inside a later
date and few rows lie between the two — the shape a listing takes when this database holds rows
between them that the source has since released. So the first probe to land in a group steps
back by the rows held between the date and that group, `held // 20 + 1`, which settles a guess
that landed on the group's own first page in a single probe and costs only one probe where it
did not; a second probe beginning on that same date adds the group's own held rows to the step.
That wider step is measured from the page the search *met* the group on rather than from the
probe — counted from the probe it charges every page already walked down the group twice over,
rows the search itself committed included, and lands below the group's own first page — and it
is never shorter than twice the stretch already walked, because a held count that puts the
group's end inside pages already read is one that undercounts it. The bracket is bisected
whenever that leaves it, including where the wider step aims past page 1, which says the date
lies near the head of the listing. The undated tail is the one group with no held size to step
by at all: undated rows are stored with no date, and so is a page past the end of the listing,
so a second probe there bisects outright. What is left of the page-at-a-time walk is on the
other side of the date: a probe whose page ends short of it steps forward by the rows this
database holds between the two, which is a page at a time where it holds few of them, and the
bracket is bisected only once that step would leave it.

This changes what `locate` asks for on any date where two probes land on pages beginning on the
same date, not only on the 2026-09-06 shape. Measured against HEAD 0799b5a over 1,200 random
synthetic listings, 623 searches ask for something different: 301 are shorter, 244 longer, 78
the same length, and 57 dates that ran the probe bound out are now located and verified, none
the other way about. On 750 listings with broken pages and band-timed requests the same
comparison leaves no date `unlocated` at all (HEAD: 6), verifies 452 where HEAD verified 427,
and ends 7 invocations on the source's error page where HEAD ended 18. It is not a gain on every
date. More reads are refused as `too_large` — 63 against 45, eleven of them dates HEAD gave up
`unreadable` on a probe and that are now located and then found too wide for a window — and more
end `failed`, 45 against 37, ten of them dates HEAD gave up `unreadable`: a search that now
carries on past a broken probe goes on to meet a broken page whose neighbour will not read
either — a second broken page beside it (eight of the ten) or the end of the listing (two) — and
the neighbour read that tells one broken page from a source that is down then reports the source
down. Two dates HEAD verified are lost: one to `failed` that way, and one to `too_large`,
because the absorbed page the step-back could reach is paid for in the estimate although the
read never had to return to it, which took that read to exactly the 1,500 s limit. A second set
of 750 gives the same shape — no date `unlocated` (HEAD: 21), 477 verified against 442, 12
invocations ended against 19, `too_large` 57 against 45 — and three dates HEAD verified lost:
two to `failed`, and one to the error page. That one is a 70 s-per-request client on a group
that begins exactly on a page boundary: the whole-group step from the page the search met it on
overshoots the group's head, the bisection back to it took eight probes where HEAD took three,
and a first search sized from the 15 s seed ran into a rebuild. Every group size in those
fixtures is a multiple of the four-row fixture page, so every group there begins on a page
boundary; on the source, at twenty rows a page, about one group in twenty would be expected to.
The fixtures also break up to three pages of listings three to ninety pages long, far more
densely than the source does: the last recheck met fifteen unreadable dates across the more than
12,000 pages of the dated range.

**Verification is the real guard.** The band schedules the requests and says nothing about what
they returned. Immediately after a group is read, its first page and the first page lying wholly
inside the date are re-read: the row identities must come back in the same order, and no rebuild
instant may have fallen between the read's first request and that last response. The group also
has to still begin where the read began, which is confirmed inside that same window — a release
ahead of the date between the step-back search and the read would leave some of the date's rows
on a page nothing reads, and every page that *was* read would agree with every re-read of it.
Repeats inside one read do not fail it: the source lists some records more than once,
identically in all thirteen columns. A failed verification waits for the next clear window and
reads the group again — up to three reads in all by default, the first included. So if the
rebuild ever drifts, the tool waits in the wrong place and re-reads; it never claims a date it
did not read cleanly.

**Statuses**, recorded per date in the run's private cursor with page and row counts only:

| Status | Meaning |
| --- | --- |
| `verified` | read whole inside one period, and the re-read agreed |
| `unverified` | read, but not shown to be complete after `--max-attempts`. The rows are kept — they are genuine source rows — and only the completeness claim is withheld |
| `unlocated` | the group's first page was not found within 16 probes, unreadable ones included |
| `too_large` | the estimated read does not fit between two rebuilds |
| `unreadable` | a page the group read needed could not be rendered twice, 60 s apart — every attempt HTTP 500, or the source's own "No Results Found" page — while the page after it read normally. A page is never skipped inside a date: that would lose the rows the read exists to recover. A locating probe that meets such a page does not give the date up; it carries on from another page, and only a third one in the same search raises it |
| `failed` | requests failed after the client's bounded retries, or a page answered HTTP 500 on every attempt and so did its neighbour, which is a source that is down rather than one broken page. The log line names what each attempt answered (`(500, 502, no response)`; no response is a timeout, a reset or a DNS failure), a fresh client is built (the source throttles sustained clients) and, after three such dates in a row, the run stops |

**One fault ends the whole invocation rather than one date.** A page inside a group that
answers the source's own "No Results Found" document while the page after it will not read
either is not one page the source cannot render: it is the source serving nothing. That
failure is re-raised as it came, the run finishes `failed` / `source_fault`, and the operator
sees **exit 5** with every date read so far stored in the run's cursor. The same page failing
HTTP 500 on every attempt, with the same failed neighbour, is a request failure instead and
costs only its own date (`failed`); three such dates in a row also end the invocation, also at
exit 5.

**Exit codes.** 0 is a recheck in which every requested date verified. **1 covers both partial
outcomes**: a run stopped by SIGINT or SIGTERM (`partial` / `interrupted`) and a run that read
every date but could not verify all of them (`partial` / `dates_unverified`). The two are not
distinguished by the exit code — read the printed summary's `reason`, and re-invoking `--auto`
is the right response to either, since a verified date is not offered again. Then 2 for no
usable coverage run, 3 for a changed page layout, 4 for an access refusal, 5 as above, and 6
for the source lock.

**Operating rule: only while no collector runs.** The recheck takes the same source lock as a
collection run, so stop the traverse driver and then its collector first; with the lock held it
exits 6 and says so. Its runs carry `"mode": "recheck"` in their query signature, which scopes
to a reserved name no record type can spell, so the blank traversal goes on resuming its own
cursor, `traverse` still reports that run as its state, and the public API never reports a
recheck as a coverage or latest run. When the traversal resumes afterwards it records the
recheck's stretch as a dormant gap, so the rows the recheck wrote count as already held rather
than as re-serves. The gap is stored by the same statement that resumes the run, so a chunk
that fails before its first commit keeps it. Until 2026-09-25 it reached the cursor only with
the first committed page, and the resume after the first full recheck lost one that way (see
PROGRESS.md). `--dry-run` prints the dates and the estimate from a read-only connection: no
lock, no HTTP client, nothing written. A WAL database needs its `-shm` sidecar for that
read-only open and a read-only connection may not create one, so a bare `sqlite3` backup copy —
which has no sidecar — cannot be dry-run against until something opens it read-write once. The
command says exactly that instead of reporting the file as unopenable. A recheck assigns no map
positions unless it is run with `--geocode`; otherwise run `python3 -B -s -m ingestion geocode`
after it (see *A recheck's rows have no map position until a geocode pass* at the end of this
file).

**Precondition: deploy this code before the first real recheck.** `--dry-run` is safe against
any checkout, but before the first non-`--dry-run` run the recheck code must be merged, the
main checkout fast-forwarded onto it, and *both* the traverse driver with its collector *and*
the API server restarted on that code. The reserved scope and the ledger filter are what keep
a recheck run apart, and neither exists in the code running before them: a recheck signature
carries a blank `record_type` and `sortdir: "ASC"`, so the older `db.signature_scope` reads it
as the blank scope and the recheck run becomes the blank ascending traversal's latest run. A
`complete` recheck is then not resumable, so the next collector chunk starts the blank
traversal again at page 1; a `partial`, `failed` or `unavailable` one is resumable, but its
stored signature carries the extra `mode` key and so does not match the one the collector asks
to resume, which raises `ResumeMismatch` and exits 2 — fatal to the driver. On the API side
the older `runLedger` keeps the run, so `coverageEntry` takes the recheck as the blank-scope
coverage run and `latestRun` publishes it: a complete recheck would report Find My Car as
`ready`.

## 2026-09-30: where the dated pass ended, and what it still lacks

Measured read-only on 2026-10-01: the database opened `mode=ro` with aggregate queries only (an
immutable copy of the database taken after that day's crimes re-import and geocode pass), and
`recheck --auto --dry-run`. Every figure in this section is a measurement from that date. It
describes the traversal's frontier, which a later `recheck --recent` leaves where it is, so it
stays true after a refresh; only the lines that say what the database holds can move, and they
say "as measured".

### The dated boundary is a stop condition

The blank ascending run (`979e18b8`) stopped on 2026-09-27 with `DATED BOUNDARY REACHED at page
12205`. That number is the last page its chunk committed, not the boundary. The first page with
no dated row was **12,184** (first seen 07:51:45Z); the chunk then committed 22 undated pages
(435 rows) before it met the next rebuild band, the overshoot the driver allows because it
checks the boundary only between chunks. Page 12,183 held 8 rows of 2026-09-27, 7 undated rows
and the 5 future-dated rows already held, so the dated rows ended on page 12,183 and the tail's
loaded head is 442 rows. The forecast of 12,126 dated pages came from the 2026-09-21 advertised
counts, and the source went on listing new dated rows for six more days.

The stop says the dated listing lies behind the run. It does not say every dated record was
served. The recheck runs of 2026-09-28 then added 710 rows dated 2025-06-14 to 2026-09-21, and
the dated range still has the open dates and skipped pages listed below. The driver's line used
to say "every dated record is collected"; it now says it is a stop condition.

### Coverage by day

Measured 2026-10-01: from each start date below through 2026-09-27, every day has at least one
row of that type. Earlier days are sparse. A day with rows is not a day with all of its rows.

| Type | Continuous from | Days with rows | Rows from then on | Rows before |
| --- | --- | ---: | ---: | --- |
| PVTTOW | 2022-11-12 | 1,416 of 1,416 | 183,610 | 35, on 35 days from 2013-12-28 |
| TOW | 2024-07-19 | 801 of 801 | 56,006 | 1,824, on 1,321 days from 2000-01-06 |

Over all types, 1,326 rows are dated before 2022-11-12, on 1,021 of those 11,398 days. The
1991-08-29 lower bound is one CTYTAG row. In 2024 up to 07-18, TOW has rows on 133 of the 200
days.

### What is not collected

- **Dated records after the frontier, by the traversal.** The traversal read dated rows oldest
  first through 2026-09-27, and that day's 64 rows were all read 07:50:37-07:51:27Z, about 02:51
  CDT, so it was partial too. As measured 2026-10-01 no row was dated after 2026-09-27. The
  source lists its undated rows after every dated one, so each dated record it lists from then
  on sorts before the tail. `traverse --continue-undated` resumes at the last committed page and
  does not read them, and `recheck --auto` offers only dates before the recorded frontier
  (`candidate_dates`). Whole-date refresh reads of those dates are `recheck --recent`, described
  in the next section; before one has run, nothing past the frontier is held.

- **The undated tail.** The six other record types hold 558 rows, all undated but one CTYTAG
  row: REPOSS 325, STLPLT 101, STLVEH 76, SIRVEH 20, LSTPLT 20 and CTYTAG 16; FLNYVEH and
  FRGNREC hold none. On 2026-09-21 the source advertised about 313,688 rows for the eight
  undated types, about 15,700 pages. That is the advertised count then, not what the source
  holds now, and the tail also moves while it is read; see *Why collection now runs ascending*
  above. The loaded rows are a sample, not holdings.

### Repair status of the dated range

- **Dates read across a rebuild.** Recheck runs offered 209 dates and verified 192. 17 are open:
  15 `unreadable`, 2025-11-23 `failed` and 2026-09-06 `unlocated`. The dry run puts them at
  3,645 held rows, about 190 pages, 275 requests and 4,125 s. 14 of the 15 unreadable dates
  failed on a page of their own date, and 2025-05-10 and 2025-06-14 failed in all 3 runs that
  reached them. `88d86f2` changes the locating search, not the reading of a date's own pages, so
  a re-run is expected to verify few of those 14. That is a prediction, not a measurement.
- **Pages the blank pass skipped: 49**, from its cursor. 2 were read in full inside a verified
  re-read: page 7,224 within 2025-06-15's pages 7,212-7,224, and page 9,358 within 2026-01-02's
  pages 9,347-9,358. 14 are near the 17 open dates. 33 are near 33 dates that `recheck --auto`
  never offers, because a date is offered only if its read span held a rebuild instant, and
  theirs did not; they include 2025-05-13, 2025-08-09, 2025-12-11, 2026-02-25, 2026-07-18 and
  2026-09-26. So 47 skipped pages are not yet re-read. Only `recheck --dates` would read the 33,
  and the record that will not render is probably still on them, as on the 14.
- **Unreadable replays.** The blank pass counted 1 and the TOW pass (`61e59c40`) 3. The counter
  records no date.
- **Pages the TOW pass skipped: 10.** The blank pass read those dates later, so their TOW rows
  are held, except where the same record would not render for it either (see *the blank pass
  skips on four of the five stall dates* above).
- **The public warning's figure.** "Up to 1260 records" is 63 pages x 20: 49 + 1 + 10 + 3. It
  still holds as an upper bound on what those pages cost, and it overstates that cost: two of
  the pages were later read in full, and the TOW pass's pages lie on dates the blank pass read
  again. It does not cover rows lost to rebuilds on the open dates.
- **An estimate of the cost.** TOW is 39.5% of the rows held on 2025-26 dates, and the TOW pass
  read those dates before the blank pass did. So a blank-pass page skipped there lost about 12
  rows net: roughly 400 near the 33 dates and 570 over the 47 pages. This is an estimate from
  shares, not a count.

### What the first guess misses

A locating search begins at `held_before(date) // 20 + 1`. Over run `09cb1149`'s 52 verified
dates, that page fell 73 to 113 pages short of the date's first page (median 105). The cause is
not established. The likeliest one is duplicate listings, which this database stores once:

- The 192 verified recheck reads served 246 repeated positions: 2.0 a date in 2023 and 1.0-1.1 a
  date in 2024-26. A verified read met no rebuild, so these are the source's own duplicates, not
  re-serves.
- At those rates, the dates before each of the 52 hold roughly 69 to 91 pages of duplicates.
- The shortfall grows with the date the same way: 73 pages at 2025-08-14 and 110 at 2026-09-22,
  a correlation of 0.9 between a date's order and its shortfall.
- Rows this database lacks, from skipped pages and rebuilds not yet re-read, add to it. Rows the
  source has released since they were collected take away from it.

These are estimates from the dates that were read, not a count.

### A recheck's rows have no map position until a geocode pass

`recheck` stores rows and never maps them by itself: `upsert_event` assigns no block centroid.
Since `e7913ea` a real run (`--auto`, `--dates` or `--recent`) accepts `--geocode`, which runs
the local geocode pass inside the source lock after the summary prints; it is skipped if the run
raises, and a dry run refuses it. Without it, the rows stay unmapped until `python3 -B -s -m
ingestion geocode` runs. That pass is local SQL and asks no source for anything, but it writes
the database, so run it while nothing collects. The traverse driver's own pass after each chunk
that advanced is the only automatic one.

- Measured 2026-10-01: the first geocode pass of that day assigned 706 Find My Car rows, which
  took the unmapped Find My Car rows from 4,990 to 4,284. The crimes re-import later that day
  created four more block centroids (33,081 to 33,085), and the second pass mapped four more
  Find My Car rows (4,284 to 4,280). After both, the copy held 4,280 unmapped Find My Car rows:
  3,792 with a block and no centroid, 488 with no usable block, and none waiting only on a pass.
  A pass maps neither of those two kinds. How many of the 706 were rows the 2026-09-28 rechecks
  added (they added 710 rows in all) was not measured separately.

### The crimes re-import of 2026-10-01

Official crimes were re-imported in full on 2026-10-01 (`--since 2001-01-01`): 90 pages, 448,171
rows seen, loaded dates 2001-01-01 to 2026-09-21. Three previously held rows were not served
that time; they are kept, because a partial or complete run never expires a row. The importer is
not incremental: a new run reads its whole `--since`..`--until` range again from the first page,
so there is no cheap refresh of a recent window. A re-import also clears the derived block
centroids of the rows that have no published coordinates (3,391 rows when measured), and the
geocode pass puts them back, so `crimes --geocode` (or `geocode` afterwards) must follow it. The
publisher says it withholds its latest seven days; this copy's loaded maximum was 2026-09-21
when measured, which is a measurement of this copy and not the publisher's rule.

## Reading past the frontier: `recheck --recent`

Written 2026-10-01 from the design and review of the frontier pass and the behaviour notes of
its implementation (`e7913ea`). Figures marked measured come from read-only queries on
2026-09-30 and 2026-10-01; anything not marked is unmeasured and says so.

### Why resuming never reads the new dated rows

The traversal's first all-undated page was **12,184**. Its recorded "12,205" is the last page
committed after a 22-page overshoot into the tail (see *The dated boundary is a stop condition*
above); the 12,126 in *The advertised total is not a reliable completion target* is a separate,
stale forecast. The source lists its undated rows after every dated one, so a dated row it adds
later is inserted at the end of the dated rows, at about page 12,184, and pushes the tail
further on. Resuming the run replays page 12,205 and reads forward from there. It would skip the
pages between about 12,184 and 12,205 that the new dated rows now occupy, and read the newest
dated pages that landed beyond 12,205 as if they were the frontier. That leaves a silent hole
and mislabels coverage, which is why run `979e18b8` must not be resumed to collect them. How
many pages the new rows occupy was not measured.

Measured 2026-09-30: new dated rows arrive at a median of 265.5 a day over 2026-09-13 to 09-26
(range 177-404, mean 273.6), about 13 pages a day (8.9-20.2).

### What the pass does

`python3 -B -s -m ingestion recheck --recent [--lookback N] [--geocode]` re-reads whole tow
dates from the coverage run's frontier through today's Chicago date, oldest first, with the
machinery a rebuild repair uses: each date is located from the rows held before it, read whole
inside one clear window between rebuilds, and verified by re-reading its edges. It writes a
private run of mode `recheck`, which the API never reports, so the coverage run's cursor, its
resumability and the public frontier stay as they are. The frontier comes from the latest blank
ascending run, whose last committed page must be all undated; otherwise the command exits 2. If
a later blank ascending run replaces that run, `--recent` follows the new run's frontier.

If run `979e18b8` were ever resumed after a refresh, the stretch the refresh filled is recorded
as a dormant gap, and the resume counts those rows as already held rather than as repeats
(tested on synthetic data).

### The settled rule, the lookback and the floor

- **Settled.** A date is settled when a recheck verified it in a run that started at least
  `--lookback` Chicago days after the date. Every date inside the lookback is read again by each
  refresh, and so is every older date that is not settled. A date read while it was still
  gaining rows is therefore never final.
- **Lookback.** The default is 7 days and the command accepts 0 to 60. Seven is a judgement, not
  a measurement: how long a tow date goes on gaining rows after its own day has not been
  measured. The first run's new-row counts for 2026-09-24 and 2026-09-25 are the intended
  measurement; 2026-09-22 and 09-23 mix late listing with possible loss and 2026-09-26 will
  probably end unreadable, so they say little.
- **Floor.** Past the frontier the held count says nothing about a date's size, and an estimate
  that runs short schedules a read into a rebuild. Each read is therefore sized from at least
  the largest per-date row count in the 90 days before the first target. Measured 2026-09-30, a
  14-day window gave 380 against dates of 404 and 484 rows, which is why the window is 90 days.
  The 2026-09-30 dry run reported a floor of 484 rows, 8 dates, 200 pages, 240 requests and
  3,600 s at the 15 s seed; that is an estimate, not a pace measurement.
- **Pace.** A recheck launch measured about 10.3 dates an hour. The first refresh is expected to
  take under an hour awake; that figure is a forecast from that pace, and a recurring daily or
  weekly refresh is the operator's call.
- **Always partial.** The newest date, today, is partial whenever it is read, and the pass says
  nothing different. A refresh moves the loaded range past the frontier and leaves
  `backfill.frontierDate` where it is.

### The retire rule

A date after the frontier that is older than the lookback and has ended without a verification
in 3 distinct recheck runs is no longer offered by `--recent`. The count includes only verdicts
on the date: `unverified`, `unlocated`, `too_large` and `unreadable`. A run whose date ended
`failed`, a transient outage or throttling after bounded retries, counts as nothing and neither
adds to the count nor resets it, and neither does a record with no status. A verified read
starts the count again. The dry run and the run summary report the number retired and the
retired dates are logged; `--dates` still reads them. `RECENT_RETIRE_AFTER_ATTEMPTS = 3` is a
judgement, not a measurement. Without it, a date that can never verify (2026-09-26 is the
expected first case) would be offered by every later refresh.

### The undated tail is declined, for now

`--continue-undated` is not recommended yet, and run `979e18b8` is left resumable and untouched.
Estimated cost, from the 2026-09-21 advertised counts: about 15,700 pages, which at a measured
224 pages per awake hour is about 70 awake hours, a week or more of wall time. Nothing has been
measured past page 12,205. The advertised total is a single unreliable read. The value is small:
among the 562 loaded undated rows (measured 2026-10-01) only 81 carry a block: the 76 STLVEH rows
and five tow rows whose future dates were set to unknown. 61 of the STLVEH rows match an official
theft case and are suppressed in the default analytics view; the other types add counts
and table rows and cannot be placed in time or on the map.

The decisive risk is unmeasured: every tail row shares one blank sort key, and the rebuild
reorders rows that share a key. If it reorders the tail, an offset pass reads a fresh random
slice each period, and coverage would approach 1 - e^(-pages read / tail pages), about 63% for
the full read, with no way to verify it. Against that, the tail's first 435 rows were REPOSS
302, STLPLT 80 and STLVEH 53 while STLVEH is about 57% of the advertised mix, which a uniform
shuffle cannot produce; so whether a rebuild preserves the tail's order is unknown, not settled.
Two probes could reopen the question:

- **The first `--recent` run** (built). It measures late arrivals on dates read days after their
  own, the boundary page B from the newest date's last page, and the net change ahead of the
  tail since 2026-09-27, whose difference from the new dated rows counted gives removals. If
  2026-09-23 gains at least 2% of its held rows the lookback should rise to 14; if B moves far
  less than the additions imply, purges ahead of the tail are real and the claim that the dated
  range is continuous needs re-checking.
- **`tail-probe`** (PROPOSED, NOT BUILT). A read-only command of at most 15 requests, about 35
  minutes, that reads tail pages B to B+2 and a deep page B+2,000 in one clear period and again
  after the next rebuild, and compares the rows. Only a verdict of `stable` (at least 90%
  overlap at both places and at least 90% of matches sharing one shift), with the head's order
  kept since 2026-09-27 and removals ahead of the tail under about 400 a day, would make
  `--continue-undated` coherent as it stands. `reshuffled` would mean declining the tail
  permanently for tow-date paging, and `inconclusive` means one repeat at another hour. Nothing
  here has been run, and the thresholds are proposals.

### Restart commands

Nothing here starts on its own. Run only on mains power with the lid open, while no collector
holds the Find My Car lock (a held lock exits 6). The dry run opens the database read-only and
writes nothing. `recheck --recent` exists only on branch `feat/d1-recheck` until it is
fast-forwarded into the checkout that holds the database (`git fetch origin && git merge
--ff-only origin/feat/d1-recheck` from the main checkout, only while nothing collects). Until
then run these from the sibling worktree `/Users/qaxlaptop567423/Documents/chicago_stolen_car-frontier`
and add `--db /Users/qaxlaptop567423/Documents/chicago_stolen_car/data/vehicles.sqlite` to each.

    cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
    python3 -B -s -m ingestion recheck --recent --dry-run
    caffeinate -is python3 -u -B -s -m ingestion recheck --recent --geocode >> data/research/recheck.log 2>&1


Exit 0 is complete and exit 1 partial, which is the expected outcome if 2026-09-26 ends
unreadable. `--geocode` runs after the summary and is skipped if the run raises, so after any
other exit run `python3 -B -s -m ingestion geocode`. Rows stay unmapped until a geocode pass.
The open dates from the `--auto` list are a separate run (`recheck --auto --dry-run`, then
`recheck --auto --geocode`).

## 2026-10-08: local coverage and collection gate

These are observations of the retained local copy, not new upstream counts or a completeness certification. The October 1 deployment recorded in PROGRESS.md already brought `recheck --recent` into the main checkout on `build/initial-platform`; the earlier branch/worktree prerequisite above is historical and no longer required here.

The local API/SQLite inspection still holds 690,212 raw records and 690,151 analytics records (61 exact-case overlaps suppressed). Crime reports: 448,174, dated 2001-01-01 through 2026-09-21. Find My Car: 242,038, dated 1991-08-29 through 2026-09-27, with 562 raw undated rows. Analytics has 685,611 mapped, 4,540 unmapped and 501 undated records. All retained Find My Car observations are past the 48-hour freshness window as of this inspection; that describes observation age, not current vehicle status.

Find My Car's 4,280 unmapped rows have no simple assignment backlog: 3,792 have no matching supported local centroid and 488 have no usable occurrence block. No rows were found merely awaiting geocode. A geocode rerun without new verified support would therefore not improve coverage. Unknown/unsupported blocks remain unmapped; do not guess coordinates or use storage/pound addresses. Read-only consistency aggregates found no incomplete coordinate pairs, contradictory mapping-method states or future event dates. A reproducible local quality command is the implementation target for this milestone, not a new external geocoder.

Read-only dry-run estimates, using the current code and copy:
- `python3 -m ingestion recheck --recent --dry-run`: 12 dates 2026-09-27..2026-10-08; 300 estimated pages, 360 requests, 5,400 seconds; 64 held records, none retired.
- `python3 -m ingestion recheck --auto --dry-run`: 17 outstanding dates; 190 estimated pages, 275 requests, 4,125 seconds; 3,645 held records.

These are estimates, not hard request/time ceilings. Locating reads, retries, rebuild waits and verification can increase cost. Neither command made an upstream request or modified the database. The initial power check reported battery 8%, so neither long collection was launched. Mains power with the lid open remains the collection gate; `caffeinate` is not a substitute. The 17 unresolved dates, 47 unrecovered skipped pages, newer dated records and the undated tail remain disclosed gaps. No loaded bounds or passing local consistency check proves that the archive is complete.

### Bounded recent-period crime refresh after the power gate cleared

A subsequent check reported AC charging and an open lid, with no collector active. The 2026-10-08 run queried 2026-09-14..2026-10-08 using a five-page maximum, 5,000-row page size, two-second delay, 30-second timeout and two attempts; it used `--refresh --geocode`, never `--reset` or unbounded `--all-pages`. The requested date scope completed with one committed page and 805 upserted rows at `2026-10-08T21:19:36Z`.

The actual retained crime count rose 448,174 → **448,547**, a net **373** rows, and its latest event date moved 2026-09-21 → **2026-09-29**. Processing 805 rows does not mean 805 new records; older rows in the requested recent period were also refreshed. Dates older than 2026-09-14 were not reconciled by this run, so it must not be called a full-history refresh. The publisher's seven-day withholding description does not guarantee that this copy reaches exactly seven days before today; its measured bound is September 29.

The following local geocode pass reported 4,385 assignments and zero invalidations; those assignments include reassignment of existing rows and are not 4,385 newly mapped locations. API totals after the pass: 690,585 raw / 690,524 analytics / 61 suppressed, 685,984 mapped, 4,540 unmapped and 501 undated analytics records. Find My Car counts and bounds remain unchanged, and the unresolved CPD gaps above remain. No new public endpoint, geocoding service, deletion inference or completeness/current-status claim was introduced.

### Reproducible local quality findings

The new read-only `python3 -B -s -m ingestion quality --db data/vehicles.sqlite` report observed all nine implemented structural invariants passing on the refreshed copy, while separately warning about unsupported locations, incomplete source coverage and expired observations. Fixed-as-of audits of the unchanged pre-refresh backup produced byte-identical output without changing its hash. A passing local invariant check is not a source audit, a reconciliation, a completeness certification or a statement that any vehicle is currently missing/held.

Measured whole-copy unmapped reasons: **4,052** rows without supported centroids (**260** crimes + **3,792** Find My Car), **488** Find My Car rows without usable blocks, and **zero** awaiting a supported assignment. No source-backed method contradictions, unsupported derived coordinates or future event dates were reported; five retained future-date repair notes remain descriptions rather than fabricated event dates. Find My Car still has **242,038 stale observations** under its 48-hour window. These diagnostics identify gaps conservatively; no new reference geocoder or guessed position was added.

## 2026-10-11: bounded source comparison and recent crime refresh

The existing fixed-scope source audit completed at 10:24:30Z with exactly 12 sequential requests/12 attempts, all successful. Find My Car advertised **563,000** blank-search rows; the ten observed type counts summed to **561,590**, leaving the same unexplained **1,410** difference. TOW advertised 59,064, PVTTOW 187,512 and STLVEH 178,344. These are non-atomic live listing observations, not unique vehicles, a stable snapshot, an exhaustive code inventory or a completeness denominator for retained historical records. The undated populations remain only partly collected.

The official crime aggregate for 2001-01-01..2026-10-11 reported **448,632** motor-vehicle-theft reports through **2026-10-02**. This copy initially held 448,547 through September 29. A backed-up recent-period refresh (2026-09-08..10-11, at most five pages of 5,000 rows, two attempts per request, two-second delay, 30-second timeout) completed at **2026-10-11T10:25:27Z** with one page/**1,178 upserts**. Stored crime rows rose to **448,638** (net **91**), now through October 2. The source's earlier aggregate and the retained count differ by six: historical corrections/removals, changing observations or other causes require comparison; the difference does not authorize deleting rows or certify synchronization. This refresh did not reconcile dates before September 8.

The required follow-up geocode reported 33,092 centroids, 4,748 assignments, zero invalidations and 4,540 unmapped rows; assignments include updates to existing derived positions, not 4,748 newly mapped records. Default analytics now has **690,615** records (raw **690,676**, **61** matched overlaps suppressed). Find My Car remains **242,038** raw rows through September 27 with expired observations. A read-only recent dry run offers 15 dates through October 11, estimated 450 requests/6,750 seconds; these estimates are not hard ceilings. No Find My Car crawl/undated continuation or deletion ran in this step. Machine was verified on AC with lid open and no competing collector before the crime refresh.

A one-request year-grouped comparison at **10:53Z** covered all **26 years**, using the same category and inclusive date scope as a read-only local snapshot. Of those years, **23 had exactly equal aggregate counts**. Differences (retained minus upstream): **2024 -1** (21,712 vs 21,713), **2025 +1** (17,259 vs 17,258), **2026 +6** (13,787 vs 13,781). The overall upstream sum remained 448,632. Two preceding ad-hoc query probes returned HTTP 400; the corrected request succeeded, and no schema/completeness claim was made from either failure. This isolates the count drift economically, but equal counts do not establish record identity/field accuracy and differing counts neither locate missing rows nor authorize deletion. Bounded normalized sampling is a separate new-tool verification gate.

### Normalized source sampling and moving publication window

The new guarded comparator completed at **11:31:13Z** in43.3seconds with exactly8logical requests/8attempts (16attempt/360second maximum), without local writes. Its deterministic history-stratified **60crime records all matched** normalized dates/times, hundred-blocks, descriptions, private case linkage, classification and available publisher coordinates. No missing/reclassified IDs were observed in this bounded sample; that is not a statistical all-record accuracy estimate. Derived centroid coordinates are not treated as publisher coordinates.

The two newest TOW/PVTTOW pages supplied40rows: **5held identities matched every compared safe field**, while35were not held. Those unmatched source observations do not establish35unique new vehicles, and historical identity corrections/retention/listing duplicates remain limitations. Source advertised TOW59117/PVTTOW187516 at the first comparison; those are non-atomic listing observations, not completeness denominators.

During the session the publisher moved: source crimes now448678 through**October3**, versus retained448638 throughOctober2. Recent matching window September11..October11: source1091/local1048; yearly aggregates match24of26years, with retained-minus-source2024-1 and2026-39. A second actual comparator using the hardened strict-framing/deadline/pacing transport completed at **18:53:27Z**, exactly8requests/8attempts in27.6seconds, reproducing all60crime/shared-five-CPD matches and the same count/date differences (TOW59147/PVTTOW187544 on that later observation). These timed snapshots explain why a one-time refresh is not continuing currency; no deletion, fabricated date or current-vehicle-status inference was made.

### Backed-up bounded combined refresh and final comparison

The real `refresh --sources both --interval-days 1 --max-dates 5 --max-requests 252 --max-seconds 1800` finished at **19:29:46Z**, **exit1 / partial / budget_reached**, with an actual52HTTP attempts. Elapsed1,810.5seconds includes mandatory local geocode/quality after the1,800-second upstream deadline; no source requests continued after exhaustion. The automatic private online backup is `data/backups/cva-backup-20261011T185936Z-9cbff91e.sqlite`, independently verified ok. Data/backup directories0700, live/backup/private state0600; no deletion, reset, unbounded/undated traversal or live companion removal occurred.

Crime requested scope **September6..October11** completed:2attempts including preflight, one committed page / **1,338upserts**, net52 retained rows. Crimes now **448,690**, dates **2001-01-01..2026-10-03**, load completion18:59:41Z. This was recent overlap, not an older-history reconciliation. Geocode reassigned1,413rows, invalidated0, and left4,546unmapped; assignment counts are not net new mappings.

CPD requested five dates: September27, May10 2025, September28, June14 2025 and October11. It used50attempts/44committed pages/**880upserts**, net405 retained rows. **September27 verified; May10 was unreadable; the other three have no completed verdict.** Bounds now reach **September30**, but retained observations alone do not establish verification of every intervening day or of the newest date. The historical frontier remains September27/undated stage. CPD is **242,443raw**, **241,881dated +562undated**; no CPD or whole-job success timestamp advanced. FIFO/cooldown state remains private and maintenance_pending is false only after passing maintenance.

At **19:30:21Z**, a separate read-only quality run passed **9/9 invariants**, zero failures, three active location/coverage/staleness warnings. Raw **691,133**; analytics **691,072**; **61suppressed**; analytics **686,526mapped +4,546unmapped**, **501undated**. Crime unmapped260; CPD unmapped4,286 (3,798without supported centroids,488unusable blocks); zero waiting merely on assignment. CPD has **241,826stale /617recently observed** rows. Recent observation is not current missing/held status. Current API warnings disclose **63unreadable pages** (up to1,260missing rows) and **17unverified re-read dates**, plus the incomplete undated tail. Earlier47-page notes are historical observations, not the current aggregate warning.

Post-refresh read-only comparator observed at **19:30:49Z**: **8logical requests/8attempts/19.6seconds**, max16attempts/360seconds. **60/60stratified crimes matched**, with derived centroids excluded from publisher-coordinate comparisons; **5/5shared CPD matches**,35of40newest sampled rows unheld. Source448678/local448690 (local+12), recent source1091/local1100 (local+9), both latest dateOctober3;24of26years match, with local-minus-source2024-1 and2026+13. These non-atomic aggregate differences and bounded samples cannot certify completeness or identify deletion candidates. Older corrections, sparse early tows, missing dates/pages and the undated tail remain genuine gaps.

Restart from this checkout on mains/open lid with no other collector: first `python3 -B -s -m ingestion refresh --db data/vehicles.sqlite --sources both --interval-days 1 --dry-run`, then omit `--dry-run` for the daily eligible bounded refresh; use `--interval-days 3` for a true72-hour cadence. Defaults cap252attempts/3780upstream seconds; tighter `--max-dates`, `--max-requests`, `--max-seconds` apply. Verify `python3 -B -s -m ingestion quality --db data/vehicles.sqlite` after any partial attempt, and independently verify backups with `python3 -B -s scripts/backup.py --verify <backup>`. No timer is installed and no restored data is required for an application-only rollback.

## 2026-10-11: official boundaries for administrative-area exploration

Bounded ordinary public requests independently verified the City's boundary publications for the seasonal UI milestone. Downloaded original responses remain in separate ignored `data/geo-*/` folders; only allowlisted normalized public geometry/attribution may be vendored. No vehicle-source request, geocoder, event import or database repair ran.

- Police portal: https://data.cityofchicago.org/Public-Safety/Boundaries-Police-Districts-current-/fthy-xz3r . This is a visualization, not the usable feature table. Its metadata names `modifyingViewUid` and the map's `datasetUid` as **24zt-jpfn**. An ordinary GeoJSON request to fthy-xz3r produced 25 empty-geometry/empty-property features and was rejected, not silently rendered.
- Actual police geometry: https://data.cityofchicago.org/resource/24zt-jpfn.geojson?$limit=100 ; metadata https://data.cityofchicago.org/api/views/24zt-jpfn.json . Title PoliceDistrictDec2012, City of Chicago attribution, publisher geometry update **2013-02-13**. Returned **25 valid MultiPolygon features**, fields `dist_num`/`dist_label`: 22 numbered districts (1–12,14–20,22,24,25) plus **three distinct components with dist_num31 and label31ST**. Combine those three under one extra Source area31 group without dropping any polygon. The source label does not verify the group's administrative meaning; do not invent an airport label. Metadata `Time Period`: updated when police district boundaries are revised and implemented (frequency as needed); `rowsUpdatedAt` 2013-02-13 is the geometry update, while the later `viewLastModified` 2024-12-02 is a view-metadata edit, not a geometry revision. The community `rowsUpdatedAt` is 2025-04-22. One component lies far south near41.695/-87.693. There are23displaygroups, not25districts or only22polygons.
- Community geometry: https://data.cityofchicago.org/resource/igwz-8jzy.geojson?$limit=100 ; metadata https://data.cityofchicago.org/api/views/igwz-8jzy.json . Title Boundaries - Community Areas, City of Chicago attribution, See Terms of Use license marker, publisher geometry update **2025-04-22 (UTC)**. Returned **77 valid MultiPolygons**, numeric `area_numbe`1–77 and source `community` names. These are community planning/statistical areas, not electoral wards.

All received rings were closed and paired coordinates finite/in Chicago's broad geographic envelope. Police:27,564vertices/28rings/3holes, rawresponse1,079,769bytes, SHA2568e6e70087936f59bfce4d0596c72ff247d00746d8c3ae9541e4a6427884f9d81. Community:52,641vertices/80rings/1hole, rawresponse2,072,102bytes, SHA2563468ac30bd813fa17d755b12a911a43c44f251465604bbe8e1ca1b1b540dca66. This structural check is not a universal GIS topology certification.

The acquisition date is Chicago calendar **2026-10-11**, distinct from each publisher's geometry-update date. Historical retained records are assigned by their public approximate occurrence coordinates to this acquired boundary snapshot; that is not reconstruction of the police district recorded at the historical event date. Unsupported/unmapped/outside locations remain explicitly accounted for, never snapped into a zone. Counts are selected source records, not population/parking-adjusted crime rates, unique incidents or current vehicle locations. Source attribution and these caveats remain public in the geography endpoint/UI; no police branding or official affiliation is implied.

## 2026-10-14: fixed upstream audit before scheduled recent CPD views

The user authorized continued bounded CPD recent reads and gap verification, plus scheduled reads and inclusive Chicago last-7/30/60-day grid/official-zone views. No full/undated traversal or deletion is implied.

A first `source-audit --delay 2 --timeout 10 --retries 1 --until 2026-10-14` stopped with request_failed/exit5 after the first blank-results request exceeded its approximately10second response window;11of12planned checks were skipped. A separate public search-form GET returned HTTP200 in0.184seconds. The same fixed audit with a30second timeout and one attempt per request then **completed2026-10-14T22:56:00Z,12logical requests/12attempts/12successes**, sequentially and without pagination, database access, import or response-file retention.

Observed advertised CPD blank total **563625**, ten queried type totals **562215**, unexplained difference **1410**. TOW59166/PVTTOW187882/STLVEH178359. These are non-atomic source observations, not a completeness denominator, unique-vehicle counts or evidence of deletion. Crime aggregate2001-01-01..2026-10-14 reported **448806**, earliest2001-01-01T00:01:00 and latest**2026-10-05T23:30:00**. No crimes refresh was run in this CPD-only feature scope.

The isolated online candidate snapshot still contains **691133raw** records; live analytics remains691072, CPD242443throughSeptember30 and crimes448690throughOctober3. The source audit does not change those bounds or resolve the63unreadable pages/17unverified dates/undated-tail gap. A last7day window onOctober14 is **October8..14**, not September24..30: an empty retained result must disclose lag/partial coverage rather than imply no events. Longer collection remains gated on measured mains/open lid; charging intent alone is not an AC measurement.

### Late October14 continuation: bounded manual attempt stopped before source requests

On the user's explicit continuation, measured AC74%charging/open lid and no collector were confirmed. The installed launch agent still failed before opening its script under Documents (exit2/Operation not permitted); its privacy permission was not changed or worked around with another persistent service. One transparent manual invocation from the existing authorized terminal used the reviewed wrapper, CPD-only, interval1day, max1date/80attempts/480seconds. This was a one-off collection attempt, not proof that scheduled execution works.

It ran **2026-10-15T03:52:20Z..04:00:21Z** (October14Chicago), elapsed481.1seconds including wrapper/reporting, and ended **partial/budget_reached**. The child budget ledger reports **0HTTP attempts,0pages committed,0rows seen/written,0dates completed/verified**, writes_performed=false. Backup succeeded; geocode/quality were not run by the child because no event writes occurred. A separate post-attempt read-only quality check at04:00:45Z passed9/9invariants,0failures/3warnings. The pre-run backup `data/backups/cva-backup-20261015T035220Z-b2231280.sqlite` independently verifies quick_check/foreign_key_check/schema/salt,398053376bytes,0600.

Code/timing inspection explains the zero-attempt result: locating reserves300seconds inside the1500second clear interval; near22:52Chicago there was insufficient time before the :56:30..:01:30 safety band. The next opening was **23:01:30Chicago**, while this deliberately short attempt's480second deadline was **23:00:20**. Its initial wait therefore exhausted the budget before any locating request. This is not evidence of an upstream empty result or outage; the coordinator-selected8minute pilot was insufficient and must not be repeated as an effective refresh.

Event counts and loaded bounds remain691133raw/691072analytics/61suppressed, CPD242443throughSeptember30partial, crimes448690throughOctober3; mapped686526/unmapped4546/undated501. Only the run ledger/state changed (import_runs23→24); no event was imported or refreshed. A subsequent dry run reports not_due under the normal24hour attempt cadence. No --force, timestamp reset, deletion, source-completeness claim or fabricated recent heatmap data was introduced. The launch agent still exits2; its wrapper's fresh partial status came from the manual invocation, not from functioning automation.

## 2026-10-15: authorized longer retry — real imports, still partial

The user explicitly requested the longer retry and one immediate manual override of the pilot's24hour attempt interval. Source operator-review/access/schema latches were confirmed clear; the override did not change the installed scheduler or grant macOS access. The supervised CPD-only run used max5dates/252HTTPattempts/3780combined source-and-wait seconds, with the existing power gate, locks, backup and cleanup limits.

Actual run **05:10:32..05:36:05Z October15** (00:10:32..00:36:05Chicago),1533.3seconds overall. It made **99HTTP attempts**, committed **89pages**, and processed/wrote **1780row upserts**. Those upserts include repeated or existing rows: the measured net retained increase is **899**, not1780unique new incidents/vehicles. All five selected date attempts ended, but only two verified, so the result is **exit1/partial/dates_unverified**, not a time-budget exhaustion or a completed archive.

Per-date outcomes: **2026-09-28 and2026-09-29 verified**; **2025-06-14 unreadable**; **2026-10-11 and2026-10-15 unlocated**. An unreadable locating search does not prove the whole date is unreadable, and an unlocated target does not prove that no source records/events exist for it. Records observed on locating/verification pages can advance loaded bounds without completing every intervening date.

CPD raw count **242443→243342(net+899)**; latest retained event date **September30→October6**. All-source raw **691133→692032**, default analytics **691072→691971**, suppression61unchanged; crimes448690throughOctober3unchanged. Mapped analytics **686526→687398(net+872)** and unmapped4546→4573(net+27), undated501unchanged. Geocode reports873assignments/0invalidations, not873net new mapped records. There are zero rows merely awaiting supported assignment;4085lack verified local centroid support and488lack usable blocks.

Child maintenance/quality completed, maintenance_pending=false, and a separate read-only quality report passes **9/9invariants/0failures/3warnings**. The pre-run private backup `data/backups/cva-backup-20261015T051033Z-42a7aa34.sqlite` verifies quick_check/foreign_key_check/schema1/salt,398053376bytes/0600,691133events/24importruns. No data restoration/deletion or schema change occurred. Recent CPD observations are1285;242057remain stale, and neither state means currently missing/held.

Post-import actual API checks for Chicago windows endingOctober15 agree across summary, full grid, all23police groups/all77community areas, analysis and records: **7daysOctober9..15:0records**; **30daysSeptember16..October15:4496total/4379mapped/117unmapped**; **60daysAugust17..October15:12586total/12307mapped/279unmapped**. Grid weights and zone assigned/outside/unmapped accounting reconcile, public identifier/block allowlists and no-store pass. Near7days remains empty because no held dated row is later thanOctober6, not evidence of no events. All figures remain partial retained source records, not risk rates or guaranteed unique crimes/vehicles.

The fair queue reports33eligible unresolved/recent dates (16recent/17repair), plus the existing undated-tail and wider history limitations. No second automatic force/retry was started after the selected scope finished. The launch agent still exits2before opening its Documents script; the fresh wrapper outcome is from the manually authorized run. Persistent background execution still requires the owner's macOS file-access approval.

## 2026-10-15: default-listing head order verified before incremental collection

Eight ordinary sequential read-only HTTP requests, each bounded to one attempt/30seconds with the existing polite client, compared ordering without importing or saving response bodies. Only aggregate types/dates/counts were retained:

- Two blank `TOW_DATE DESC` page1 reads each returned20rows with **zero raw tow dates**. This is an undated prefix, not twenty future dates; using this sort for a bounded daily all-type crawl would not reliably reach recent tows.
- Two default-listing page1 reads omitted the **entire** `sort` and `sortdir` parameters while restating all blank search filters and explicit page number. Each returned20rows:10PVTTOW,8TOW,1STLVEH,1FRGNREC; all18dated rows were October15. Default page2 returned4PVTTOW,10TOW,2REPOSS,1STLVEH,2STLPLT,1FRGNREC; its14dated rows were also October15. Pagination links contain page numbers without sort parameters; sortable column-header links are distinct and must not be followed as pagination.
- Default page11 returned20rows (8REPOSS,9TOW,3PVTTOW), accepted dates October14..15, and **zero identities held** in a read-only comparison with the existing local database. This directly supports extending past11pages for this copy; it does not certify a unique-vehicle count or complete date coverage.
- One TOW DESC and one PVTTOW DESC page1 each had20dated rows, ranging October15..2093-09-07 and October15..2091-12-31 respectively. Future dates retain the existing quarantine/identity semantics; narrowing the daily update to those types would also omit other newly listed categories.

The new daily collector therefore uses the source-default ALL-TYPE listing, explicitly omitting both ordering parameters on every request. Its observed recent-first head is not documented as a stable chronological insertion order. Offset shifts, late corrections and old gaps remain possible. The 11/+5 batch rule (`batch_any_baseline_v2`: any pre-baseline row in a completed batch ends the run; the two-old-page proposal was superseded) completes only a private incremental scope, not the historical archive; exact mode isolation keeps historical traversal/recheck evidence intact. No source completeness or deletion inference follows from overlap.

The same-session local SQL/API baseline remains243342CPD rows throughOctober6, last write2026-10-15T05:35:55Z; near7daysOctober9..15 retains0rows despite the newly observed upstream head. The old recheck's unlocated October11/15 targets did not establish source absence. These eight probes made no event/ledger/state writes, did not advance cadence and did not fix launchd's Documents access denial.

A further LOCAL read-only type aggregate explains why demanding full old pages would be inappropriate for this partial archive: PVTTOW184329(2undated),TOW58455(3undated),REPOSS325(allundated),STLPLT101,STLVEH76,SIRVEH20,LSTPLT20,CTYTAG16(15undated),243342total/562undated. The October14 upstream audit advertised178359STLVEH alone. A default page mixing retained old tows with never-collected undated rows may never become entirely old. The daily rule is therefore the user's literal completed-batch overlap heuristic (first11, then+5 only while no original-baseline identity is found), not two all-old pages and not an implicit undated-archive crawl.

## 2026-10-16: first live incremental head run (unplanned, launchd-origin) — source evidence

This run was not an authorized release step. The owned macOS launchd job's first AC-powered due tick executed the then-unreviewed staged incremental collector (details and the isolation that followed are in PROGRESS.md). Its source-side observations are still genuine ordinary-access evidence, recorded here aggregate-only; no raw responses were retained.

- Run e0d815ba started 2026-10-16T15:12:11Z on the source-default all-type listing (complete blank filters, both sort parameters omitted). It committed 101 pages (2,020 rows, 2,015 distinct after within-run page shifts) in about 284 s, roughly 2.8 s per page, far faster than the deep historical pages measured on 2026-09-23. It then ended **failed/request_failed** when one request failed after its 2 bounded attempts. No access challenge or schema change was observed. One failed request after a fast burst is consistent with the sustained-client stalls seen before; it is not evidence of a source limit.
- Every dated row was TOW (694) or PVTTOW (718) and fell between October 10 and October 16. Undated rows were interleaved throughout: REPOSS 286, STLPLT 155, STLVEH 134, FRGNREC 24, FLNYVEH 4, which is 603 of 2,015 (30%). The default listing therefore mixes undated categories into its recent-first head. That supports keeping the all-type listing, which a TOW/PVTTOW-only query would miss, and it confirms the head is not a pure date order.
- No row the database already held was re-seen. That was expected: the local copy held nothing dated after October 6 and nothing for October 7..9 before the run. The overlap rule correctly did not fire on self-written rows, and the run stopped honestly short of overlap. The saved baseline and walk state make it resumable; a read-only plan reports a resume, not a block.
- Retained CPD holdings after the run: 245,357 raw / 245,296 analytics, loaded range through 2026-10-16, 1,165 undated. Mapping after the post-write geocode: 1,504 of the new rows have block-centroid positions; 511 are unmapped (no supported centroid or unusable block). These are retained source records, not unique vehicles or crimes, and the newest day is always partial.
