import { defineConfig } from 'vite'
import react, { reactCompilerPreset } from '@vitejs/plugin-react'
import babel from '@rolldown/plugin-babel'
import tailwindcss from '@tailwindcss/vite'
import { failOnAdBlockedNames } from './scripts/ad-blocked-names.mjs'

// VITE_DEV_AUTH_USER_ID is for the dev server only (src/devAuth.js). A
// dependency reads import.meta.env[name] dynamically, which makes a build
// inline every VITE_ variable into the bundle, so builds drop this one.
const dropDevAuthFromBuild = {
  name: 'drop-dev-auth-from-build',
  apply: 'build',
  configResolved(config) {
    delete config.env.VITE_DEV_AUTH_USER_ID
  },
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    dropDevAuthFromBuild,
    react(),
    babel({ presets: [reactCompilerPreset()] }),
    tailwindcss(),
    failOnAdBlockedNames,
  ],
  build: {
    // The default hash has letters and dashes, so it can spell "-AD-", which
    // ad blockers refuse to load. Hex cannot make "ad" a word of its own.
    rolldownOptions: { output: { hashCharacters: 'hex' } },
  },
})
