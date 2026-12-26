// @vitest-environment node
import { resolve } from 'node:path'
import { build } from 'vite'
import { describe, expect, it } from 'vitest'
import { isAdBlockedName } from '../../scripts/ad-blocked-names.mjs'

const root = resolve(import.meta.dirname, '../..')

// The repo's own vite.config.js, without writing to (or emptying) dist/.
const buildApp = (output = {}) =>
  build({
    root,
    configFile: resolve(root, 'vite.config.js'),
    logLevel: 'silent',
    build: { write: false, rolldownOptions: { output } },
  })

describe('isAdBlockedName', () => {
  it.each([
    'index-AD-K5pe4.css',
    'assets/index-AD-K5pe4.css',
    'ads.js',
    'my_ad.js',
    'ads/index.js',
    'vendor.Ads.mjs',
  ])('refuses %s', (name) => {
    expect(isAdBlockedName(name)).toBe(true)
  })

  it.each([
    'index-0fe2b9a5.css',
    'heic-to-ae3f6425.js',
    'upload-ad12cd34.js',
    'loads.css',
    'assets/ad-0fe2b9a5.png',
  ])('accepts %s', (name) => {
    expect(isAdBlockedName(name)).toBe(false)
  })
})

describe('the production build', { timeout: 60_000 }, () => {
  it('names every built script and stylesheet with a hex hash', async () => {
    const { output } = await buildApp()
    const names = output.map((file) => file.fileName).filter((name) => /\.(js|css)$/.test(name))

    expect(names.length).toBeGreaterThanOrEqual(3)
    for (const name of names) {
      expect(name).toMatch(/-[0-9a-f]{8}\.(js|css)$/)
    }
  })

  it('fails on a refused stylesheet name and gives it', async () => {
    await expect(
      buildApp({ assetFileNames: 'assets/index-AD-K5pe4[extname]' }),
    ).rejects.toThrow('assets/index-AD-K5pe4.css')
  })

  it('fails on a refused script name and gives it', async () => {
    await expect(buildApp({ entryFileNames: 'assets/ads-[hash].js' })).rejects.toThrow(
      /assets\/ads-[0-9a-f]{8}\.js/,
    )
  })

  it('gives the name of every refused file', async () => {
    await expect(
      buildApp({
        entryFileNames: 'assets/my_ad.js',
        assetFileNames: 'assets/index-AD-K5pe4[extname]',
      }),
    ).rejects.toThrow(/(?=[\s\S]*assets\/my_ad\.js)(?=[\s\S]*assets\/index-AD-K5pe4\.css)/)
  })
})
