import { defineConfig } from '@playwright/test';

const baseURL = process.env.E2E_BASE_URL || 'http://127.0.0.1:8000';

export default defineConfig({
  testDir: './e2e',
  timeout: 45_000,
  use: {
    baseURL,
    headless: true,
    bypassCSP: true,
  },
});
