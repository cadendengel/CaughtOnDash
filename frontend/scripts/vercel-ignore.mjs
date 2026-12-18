// Vercel "Ignored Build Step": exit 0 skips the build, exit 1 runs it.
//
// A Production build is never skipped: a release fast-forwards main over many
// commits, so the last commit alone says nothing about frontend/. Previews are
// skipped only when their last commit leaves frontend/ unchanged. Anything
// unclear (a git error, a missing VERCEL_ENV) builds.
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

export function shouldSkipBuild(env, gitDiffStatus) {
  if (env && env.VERCEL_ENV === 'production') return false
  return gitDiffStatus === 0
}

function main() {
  if (process.env.VERCEL_ENV === 'production') {
    console.log('vercel-ignore: production, building')
    return 1
  }
  const diff = spawnSync('git', ['diff', '--quiet', 'HEAD^', 'HEAD', '--', '.'], {
    stdio: 'ignore',
  })
  const skip = shouldSkipBuild(process.env, diff.status)
  console.log(
    skip
      ? 'vercel-ignore: frontend/ unchanged in the last commit, skipping'
      : 'vercel-ignore: frontend/ changed or git failed, building',
  )
  return skip ? 0 : 1
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  process.exit(main())
}
