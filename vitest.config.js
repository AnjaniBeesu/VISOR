import { defineConfig } from 'vitest/config';

export default defineConfig({
  test: {
    environment: 'jsdom',
    include: ['tests/frontend/**/*.test.js'],
    // A fixed address, so a local .env file cannot change the results.
    env: { VITE_API_BASE_URL: 'http://api.test' },
    restoreMocks: true
  }
});
