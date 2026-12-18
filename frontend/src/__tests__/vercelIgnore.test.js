import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { shouldSkipBuild } from '../../scripts/vercel-ignore.mjs'

const frontendFile = (name) => resolve(import.meta.dirname, '../..', name)

describe('shouldSkipBuild', () => {
  it.each([0, 1, null])('never skips a production build (git status %s)', (status) => {
    expect(shouldSkipBuild({ VERCEL_ENV: 'production' }, status)).toBe(false)
  })

  it('skips a preview whose last commit leaves frontend/ unchanged', () => {
    expect(shouldSkipBuild({ VERCEL_ENV: 'preview' }, 0)).toBe(true)
  })

  it.each([1, 128, null])('builds a preview on git status %s', (status) => {
    expect(shouldSkipBuild({ VERCEL_ENV: 'preview' }, status)).toBe(false)
  })

  it('treats a missing VERCEL_ENV as non-production', () => {
    expect(shouldSkipBuild({}, 0)).toBe(true)
    expect(shouldSkipBuild({}, 1)).toBe(false)
    expect(shouldSkipBuild({}, 128)).toBe(false)
  })
})

describe('vercel.json', () => {
  const config = JSON.parse(readFileSync(frontendFile('vercel.json'), 'utf8'))

  it('runs the script and keeps the card-* rule', () => {
    expect(config.ignoreCommand).toBe('node scripts/vercel-ignore.mjs')
    expect(config.git.deploymentEnabled).toEqual({ 'card-*': false })
  })

  it('points at a script that exists', () => {
    expect(existsSync(frontendFile('scripts/vercel-ignore.mjs'))).toBe(true)
  })
})
