import { defineConfig } from 'vitest/config'

export default defineConfig({
  // The automatic JSX runtime, as the Vite build uses through the React
  // plugin, so component and test files need no `import React`.
  oxc: {
    jsx: { runtime: 'automatic' },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    reporters: ['dot'],
  },
})
