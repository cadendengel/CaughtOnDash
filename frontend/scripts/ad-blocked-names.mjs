// Ad blockers refuse to load a script or stylesheet with "ad" or "ads" as a
// word in its address, such as assets/index-AD-K5pe4.css, so the build fails
// on such a name. A name that only contains the letters (loads.css) is fine.
const SCRIPT_OR_STYLESHEET = /\.(js|mjs|css)$/i
const AD_WORD = /(^|[-._/])ads?([-._/]|$)/i

export function isAdBlockedName(fileName) {
  return SCRIPT_OR_STYLESHEET.test(fileName) && AD_WORD.test(fileName)
}

// "post" twice, to run after Vite's own plugins: they can add files in
// generateBundle too (the stylesheet, when build.cssCodeSplit is off).
export const failOnAdBlockedNames = {
  name: 'fail-on-ad-blocked-names',
  apply: 'build',
  enforce: 'post',
  generateBundle: {
    order: 'post',
    handler(_options, bundle) {
      const refused = Object.keys(bundle).filter(isAdBlockedName)
      if (refused.length > 0) {
        this.error(`Ad blockers would block these built files: ${refused.join(', ')}`)
      }
    },
  },
}
