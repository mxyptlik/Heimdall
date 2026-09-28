import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { ThemeToggle } from '../src/components/theme-toggle';
let systemChange: () => void;
let dark = false;
beforeEach(() => {
  localStorage.clear();
  dark = false;
  vi.stubGlobal('matchMedia', () => ({
    get matches() {
      return dark;
    },
    addEventListener: (_name: string, listener: () => void) => {
      systemChange = listener;
    },
    removeEventListener: vi.fn(),
  }));
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  delete document.documentElement.dataset['theme'];
});
describe('theme preference lifecycle', () => {
  it('follows changes to the system preference until the user selects a theme', () => {
    render(<ThemeToggle />);
    expect(document.documentElement.dataset['theme']).toBe('light');
    dark = true;
    fireEvent(window, new Event('noop'));
    act(() => systemChange());
    expect(document.documentElement.dataset['theme']).toBe('dark');
    fireEvent.click(screen.getByRole('button', { name: 'Switch to light theme' }));
    expect(localStorage.getItem('heimdall.theme')).toBe('light');
    act(() => systemChange());
    expect(document.documentElement.dataset['theme']).toBe('light');
  });
  it('loads a stored choice and synchronizes an explicit change from another tab', () => {
    localStorage.setItem('heimdall.theme', 'dark');
    render(<ThemeToggle />);
    expect(document.documentElement.dataset['theme']).toBe('dark');
    localStorage.setItem('heimdall.theme', 'light');
    fireEvent(window, new StorageEvent('storage', { key: 'heimdall.theme', newValue: 'light' }));
    expect(document.documentElement.dataset['theme']).toBe('light');
  });
  it('remains usable when storage access is denied', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('denied');
    });
    render(<ThemeToggle />);
    fireEvent.click(screen.getByRole('button', { name: 'Switch to dark theme' }));
    expect(document.documentElement.dataset['theme']).toBe('dark');
  });
});
