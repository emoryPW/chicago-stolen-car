import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { DEFAULT_FILTERS } from '../lib/filters';
import PeriodNavigator from './PeriodNavigator';

describe('PeriodNavigator', () => {
  it('renders all years, season select and disabled stepper for all dates default', () => {
    const html = renderToStaticMarkup(
      <PeriodNavigator
        filters={DEFAULT_FILTERS}
        onChange={() => {}}
        dateRangeFrom="2001-01-01"
        dateRangeTo="2026-10-11"
        referenceYear={2026}
      />,
    );

    expect(html).toContain('Period:');
    expect(html).toContain('All years');
    expect(html).toContain('All dates &amp; seasons');
    expect(html).toContain('All dates &amp; seasons');
    // Prev / Next year should be disabled for all dates
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*aria-label="Previous year"/);
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*aria-label="Next year"/);
  });

  it('renders active season label and enabled year steppers for 2026 Autumn', () => {
    const html = renderToStaticMarkup(
      <PeriodNavigator
        filters={{
          ...DEFAULT_FILTERS,
          from: '2026-09-01',
          to: '2026-11-30',
          dated: 'known',
        }}
        onChange={() => {}}
        referenceYear={2026}
      />,
    );

    expect(html).toContain('2026 Autumn');
    expect(html).toContain('<option value="2026" selected="">2026</option>');
    expect(html).toContain('<option value="autumn" selected="">Autumn (Sep–Nov)</option>');
    // Prev / Next year should be enabled for 2026 Autumn
    expect(html).not.toMatch(/<button[^>]*disabled=""[^>]*aria-label="Previous year"/);
    expect(html).not.toMatch(/<button[^>]*disabled=""[^>]*aria-label="Next year"/);
  });

  it('includes a native Year option for recognized periods stepped outside the current meta range (2027 Autumn and earlier Prev)', () => {
    const html2027 = renderToStaticMarkup(
      <PeriodNavigator
        filters={{
          ...DEFAULT_FILTERS,
          from: '2027-09-01',
          to: '2027-11-30',
          dated: 'known',
        }}
        onChange={() => {}}
        dateRangeFrom="2001-01-01"
        dateRangeTo="2026-10-11"
        referenceYear={2026}
      />,
    );

    expect(html2027).toContain('2027 Autumn');
    expect(html2027).toContain('<option value="2027" selected="">2027</option>');

    const html1999 = renderToStaticMarkup(
      <PeriodNavigator
        filters={{
          ...DEFAULT_FILTERS,
          from: '1999-09-01',
          to: '1999-11-30',
          dated: 'known',
        }}
        onChange={() => {}}
        dateRangeFrom="2001-01-01"
        dateRangeTo="2026-10-11"
        referenceYear={2026}
      />,
    );

    expect(html1999).toContain('1999 Autumn');
    expect(html1999).toContain('<option value="1999" selected="">1999</option>');
  });
  it('offers rolling CPD windows as an optgroup in the existing Season or month select', () => {
    const html = renderToStaticMarkup(
      <PeriodNavigator filters={DEFAULT_FILTERS} onChange={() => {}} referenceYear={2026} />,
    );
    expect(html).toContain('aria-label="Season or month"');
    expect(html).toContain('<optgroup label="Recent police search (rolling)">');
    expect(html).toContain('<option value="recent-7">Last 7 days (Find My Car)</option>');
    expect(html).toContain('<option value="recent-30">Last 30 days (Find My Car)</option>');
    expect(html).toContain('<option value="recent-60">Last 60 days (Find My Car)</option>');
    expect(html).not.toContain('period-nav__badge--recent');
  });

  it('selects the active rolling option, shows an honest badge and no stale year', () => {
    const html = renderToStaticMarkup(
      <PeriodNavigator
        filters={{
          ...DEFAULT_FILTERS,
          from: '2026-10-08',
          to: '2026-10-14',
          dated: 'known',
          sources: ['cpd-find-my-car'],
        }}
        onChange={() => {}}
        referenceYear={2026}
        recentDays={7}
      />,
    );
    expect(html).toContain('<option value="recent-7" selected="">Last 7 days (Find My Car)</option>');
    expect(html).toContain('Last 7 days · Find My Car only');
    expect(html).toContain('period-nav__badge--recent');
    expect(html).toContain('<option value="recent" selected="">Rolling window</option>');
    expect(html).not.toContain('Custom year');
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*aria-label="Previous year"/);
  });
});
