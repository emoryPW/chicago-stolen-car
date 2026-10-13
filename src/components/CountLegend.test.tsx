import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import CountLegend from './CountLegend';

describe('CountLegend', () => {
  it('renders continuous logarithmic count reference axis (min, geometric midpoint, max) and separate observed readout for [9, 99]', () => {
    // The ramp runs from the smallest to the largest positive count; t = 0.5 is sqrt(9 * 99) ≈ 30.
    const html = renderToStaticMarkup(
      <CountLegend
        maxCount={99}
        theme="light"
        continuousScale="log"
        positiveCounts={[9, 99]}
        zeroCount={1}
        caption="Records per police boundary area"
      />,
    );

    expect(html).toContain('Records per police boundary area');
    expect(html).toContain('Logarithmic count');
    expect(html).toContain('0 (no records: 1)');
    // Reference axis: 9 at t=0, 30 at t=0.5, 99 records at t=1
    expect(html).toContain('<span class="continuous-ramp__end">9</span>');
    expect(html).toMatch(/<span class="continuous-ramp__mid" style="left:50%">30<\/span>/);
    expect(html).toContain('<span class="continuous-ramp__end">99 records</span>');
    // Observed readout below
    expect(html).toContain('Observed range: min <strong>9</strong>');
    expect(html).toContain('max <strong>99</strong> records');
  });

  it('does not place observed median at t=0.5 on logarithmic ramp when median differs from the geometric midpoint', () => {
    // [10, 50, 99]: observed median is 50, but the log midpoint at t=0.5 is sqrt(10 * 99) ≈ 31.
    const html = renderToStaticMarkup(
      <CountLegend
        maxCount={99}
        theme="light"
        continuousScale="log"
        positiveCounts={[10, 50, 99]}
        caption="Records per cell"
      />,
    );

    // Axis shows 10 -> 31 -> 99 records, NOT 10 -> 50 -> 99
    expect(html).toContain('<span class="continuous-ramp__end">10</span>');
    expect(html).toMatch(/<span class="continuous-ramp__mid" style="left:50%">31<\/span>/);
    // The midpoint span always carries a style attribute, so match any mid span
    // whose text is the observed median rather than an attribute-less literal.
    expect(html).not.toMatch(/<span class="continuous-ramp__mid"[^>]*>50<\/span>/);
    expect(html).toContain('<span class="continuous-ramp__end">99 records</span>');
    // Observed median is reported in the separate observed readout
    expect(html).toContain('Observed range: min <strong>10</strong> · median <strong>50</strong> · max <strong>99</strong> records');
  });

  it('renders singleton domain [42] on logarithmic scale at t=1 without labeling both ends as 42', () => {
    const html = renderToStaticMarkup(
      <CountLegend
        maxCount={42}
        theme="dark"
        continuousScale="log"
        positiveCounts={[42]}
        zeroCount={0}
        caption="Records per police boundary area"
      />,
    );

    expect(html).toContain('<span class="continuous-ramp__end">0</span>');
    expect(html).toContain('<span class="continuous-ramp__end">42 records</span>');
    expect(html).not.toContain('<span class="continuous-ramp__end">42</span>');
    expect(html).toContain('Observed: <strong>42</strong> records (singleton domain)');
  });

  it('renders tied domain [10, 10, 10] and empty domain [] on logarithmic scale', () => {
    const tiedHtml = renderToStaticMarkup(
      <CountLegend
        maxCount={10}
        theme="light"
        continuousScale="log"
        positiveCounts={[10, 10, 10]}
        caption="Records per area"
      />,
    );

    expect(tiedHtml).toContain('<span class="continuous-ramp__end">0</span>');
    expect(tiedHtml).toContain('<span class="continuous-ramp__end">10 records</span>');
    expect(tiedHtml).toContain('Observed: all 3 positive areas tied at <strong>10</strong> records');

    const emptyHtml = renderToStaticMarkup(
      <CountLegend
        maxCount={0}
        theme="light"
        continuousScale="log"
        positiveCounts={[]}
        zeroCount={23}
        caption="Records per area"
      />,
    );

    expect(emptyHtml).toContain('0 (no records: 23)');
    expect(emptyHtml).toContain('No positive record counts in selection');
  });

  it('preserves discrete range bins for legacy calendar matrix and grid bubbles when continuousScale is omitted', () => {
    const html = renderToStaticMarkup(
      <CountLegend
        maxCount={100}
        theme="light"
        showZero
        showUncollected
        caption="Records per month"
      />,
    );

    expect(html).toContain('Records per month');
    expect(html).toContain('Not collected');
    expect(html).toContain('legend--ramp');
    expect(html).not.toContain('continuous-ramp');
  });

  it('renders concise note preserving mathematical and limitation explanations for log and percentile scales', () => {
    const logHtml = renderToStaticMarkup(
      <CountLegend
        maxCount={50}
        theme="light"
        continuousScale="log"
        positiveCounts={[1, 50]}
      />,
    );
    expect(logHtml).toContain('Logarithmic count, scaled from the smallest to the largest positive count in the active selection.');
    expect(logHtml).toContain('Colors rescale with filters or years—not cross-year levels, population/parking rates, unique incidents, or current locations.');

    const percentileHtml = renderToStaticMarkup(
      <CountLegend
        maxCount={50}
        theme="light"
        continuousScale="percentile"
        positiveCounts={[1, 50]}
      />,
    );
    expect(percentileHtml).toContain('Empirical mid-rank percentile of positive counts (rank order, not share of total).');
    expect(percentileHtml).toContain('Colors rescale with filters or years—not cross-year levels, population/parking rates, unique incidents, or current locations.');
  });
});
