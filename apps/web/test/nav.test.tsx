import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { SiteChrome } from '../src/components/site-chrome';

afterEach(cleanup);

beforeAll(() => {
  // jsdom has no matchMedia; ThemeToggle reads it after mount.
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      addListener: () => undefined,
      removeListener: () => undefined,
      dispatchEvent: () => false,
    })),
  });
});

describe('public shell', () => {
  it('exposes labelled primary and footer navigation with real destinations', () => {
    render(
      <SiteChrome>
        <p>content</p>
      </SiteChrome>,
    );
    const primary = screen.getByRole('navigation', { name: 'Primary' });
    for (const label of ['Product', 'Models', 'Docs', 'Self-host']) {
      expect(within(primary).getAllByRole('link', { name: label }).length).toBeGreaterThan(0);
    }
    const footer = screen.getByRole('navigation', { name: 'Footer' });
    for (const label of ['Documentation', 'Support', 'Status', 'Changelog', 'Privacy', 'Terms']) {
      expect(within(footer).getByRole('link', { name: label })).not.toBeNull();
    }
    expect(screen.getByRole('link', { name: 'Sign in' }).getAttribute('href')).toBe('/workspaces');
    expect(screen.getByRole('link', { name: 'Start building' }).getAttribute('href')).toBe(
      '/docs/getting-started',
    );
  });

  it('provides a no-JS responsive menu that is keyboard reachable', () => {
    render(
      <SiteChrome>
        <p>content</p>
      </SiteChrome>,
    );
    // <details>/<summary> keeps focus on the summary and needs no JavaScript.
    const summary = screen.getByText('Menu');
    expect(summary.tagName).toBe('SUMMARY');
    summary.focus();
    expect(document.activeElement).toBe(summary);
  });

  it('offers a labelled theme control that stores only a preference', () => {
    render(
      <SiteChrome>
        <p>content</p>
      </SiteChrome>,
    );
    const toggle = screen.getByRole('button', { name: /theme/i });
    fireEvent.click(toggle);
    expect(document.documentElement.dataset['theme']).toBe('dark');
    expect(window.localStorage.getItem('heimdall.theme')).toBe('dark');
  });

  it('renders the skip link first for keyboard users', () => {
    render(
      <SiteChrome>
        <p>content</p>
      </SiteChrome>,
    );
    expect(screen.getByRole('link', { name: 'Skip to content' }).getAttribute('href')).toBe(
      '#main',
    );
    expect(screen.getByRole('main')).not.toBeNull();
  });
});
