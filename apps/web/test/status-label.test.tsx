import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { StatusLabel } from '@/components/status-label';

describe('StatusLabel', () => {
  it('renders its text so status never depends on colour alone', () => {
    const html = renderToStaticMarkup(<StatusLabel tone="caution">estimated</StatusLabel>);
    expect(html).toContain('estimated');
    expect(html).toContain('data-tone="caution"');
  });

  it('uses neutral tone by default', () => {
    const html = renderToStaticMarkup(<StatusLabel>unknown</StatusLabel>);
    expect(html).toContain('data-tone="neutral"');
  });
});
