import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MarkdownContent } from '../src/components/markdown-content';

afterEach(cleanup);
describe('semantic documentation', () => {
  it('renders actual anchors, lists, tables and code without a duplicate title', () => {
    render(
      <MarkdownContent
        title="Guide"
        body={
          '# Guide\n\n## Read **this**\n\n- First\n- Second\n\n| Input | Output |\n|---|---|\n| a | b |\n\n```python\nprint("hello")\n```'
        }
      />,
    );
    expect(screen.queryByRole('heading', { name: 'Guide' })).toBeNull();
    expect(screen.getByRole('heading', { name: 'Read this', level: 2 }).id).toBe('read-this');
    expect(screen.getByRole('link', { name: 'Read this' }).getAttribute('href')).toBe('#read-this');
    expect(screen.getByRole('list').children.length).toBe(2);
    expect(screen.getByRole('table', { name: 'Reference table' })).not.toBeNull();
    expect(screen.getByRole('button', { name: 'Copy python example' })).not.toBeNull();
  });
  it('keeps scripts and active links inert', () => {
    const { container } = render(
      <MarkdownContent
        body={'<script>alert(1)</script>\n\n[bad](javascript:alert%281%29)\n\n[good](/docs)'}
      />,
    );
    expect(container.querySelector('script')).toBeNull();
    expect(screen.getByText('<script>alert(1)</script>')).not.toBeNull();
    expect(screen.queryByRole('link', { name: 'bad' })).toBeNull();
    expect(screen.getByRole('link', { name: 'good' }).getAttribute('href')).toBe('/docs');
  });
});
