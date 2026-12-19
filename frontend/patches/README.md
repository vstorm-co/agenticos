# Next.js 16.4.6 initial route cache

`next@16.4.6.patch` corrects the canonical URL used when the browser's initial route is learned. Next keeps the current fragment in its router state, but its shared route cache must omit that fragment: cached navigation appends the requested fragment. Seeding the cache with the initial full URL duplicates an anchor when returning to the initial page.

The patch changes only the initial `discoverKnownRoute` argument in the CommonJS and ESM builds to the existing `createHrefFromUrl(location, false)` helper. Initial router state, history, query strings and fragment contents are preserved. No package version changes.

Bun applies the pinned patch through `patchedDependencies` during `bun install --frozen-lockfile`. The frontend Docker dependency stage copies this directory before installation.

`src/lib/next-initial-route-cache.test.ts` exercises the installed initializer, transport tree and route cache. It covers initial history, ordinary anchors, a valid second `#`, Unicode fragments and server initialization. The real browser regression also checks returning from another locale without a reload.

Remove this patch after an upstream release satisfies the same cache contract, and rerun the focused tests and browser regression when updating Next.js.
