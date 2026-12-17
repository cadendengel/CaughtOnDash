# Revision history

## 2026-12-16 · FAC-50 · round 1
**Found:** Merged with current main, `test_public_profile_still_returns_first_user` (tests_username.py, from #71) failed: it expected the first user's Clerk id in GET /api/auth/profiles/johnsmith/.
**Root cause:** The branch was cut before #71 merged, and that test used the Clerk id, which this card removes from the public profile, to identify the profile.
**Fix:** Rebased onto origin/main. The test now identifies the first user by username and display_name, and checks that neither Clerk id appears in the body.
