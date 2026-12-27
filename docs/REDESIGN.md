# GIS redesign: audit and plan

Started 2026-12-27 on `develop`, from v1.6.0. Website only (`web/`): no backend, API, database,
bot or deployment change is planned.

## What is there today

| Area | How it works |
|---|---|
| Frontend | Next.js 16 App Router, React 19, TypeScript, Tailwind 4, TanStack Query, next-intl (en, ko, ru, uz), lightweight-charts, react-hook-form + zod |
| Backend | FastAPI + arq worker, PostgreSQL/TimescaleDB, Redis. Finnhub and Massive for delayed market data |
| Sessions | The browser never holds a token. Next.js route handlers keep them in httpOnly cookies and refresh them |
| API access | The browser calls `/api/bff/*` only, limited to the list in `web/lib/server/allowlist.ts` |
| Page access | `web/proxy.ts` checks the session before any private page renders. The backend checks the user again on every request |
| Browser protection | CSP with a new nonce per request, CSRF Origin check, no framing, HSTS in production |
| Design | Tailwind classes on shared parts in `web/components/ui.tsx`. System fonts, slate greys, almost no motion |

32 page files, counting home, legal, sign-in, app and admin pages.

## Rules for the redesign

- Data, queries, forms, validation, routes and permissions stay as they are.
- Market data needs a login (the free data plans don't allow public use), so the public home page
  shows no prices. Its chart demo is drawn from made-up numbers and says so.
- No new packages. The motion is CSS, the browser's View Transitions and one small canvas scene.
- All new text exists in the four languages.
- Everything works with the keyboard, on a phone, in the light theme and with reduced motion.

## Phases

1. **Foundation:** tokens (colour, type, depth, timing), fonts, background, motion helpers, logo.
2. **Shell:** navbar, menus, mobile menu, footer, page transitions, loading, empty and error states.
3. **Home page:** hero with the GIS core, market overview, capabilities, chart demo, simulator,
   assistant, security, final call to action.
4. **App pages:** dashboard, stock, search, watchlists, alerts, dividends, compare, paper trading,
   community, notifications, settings, admin, sign-in pages, legal pages.
5. **AI assistant:** same API and same answers in a new interface.
6. **Checks:** unit tests, lint, types, production build, browser tests against a real backend,
   phone and tablet sizes, reduced motion, access control.

# Report (2026-12-27)

Prepared for v1.7.0. The API, database schema and production settings are
unchanged. `backend/app/scripts/seed_demo.py` was added later: it fills a local account with demo data
and refuses production.

## 1. Summary of changes

The whole website has one new look: graphite and electric blue, cut-corner panels, a technical
typeface and a moving "GIS core" on the home and sign-in pages. Every page was restyled in all four
languages, for dark and light themes, phones, tablets and desktops. Dark is now the default for
visitors who haven't chosen a theme.

## 2. New components and features

- Home page: hero, market section, capabilities, chart demo, simulator, assistant, security, call to action
- Dashboard: movers tape with a pause button, market overview cards, paper-trading overview
- Stock page: day-range bar, and the order, watchlist and alert forms beside the chart
- AI assistant: status light, questions left, chat bubbles, "What it can look up". Same API and answers
- Navbar that reacts to scrolling, new menus and mobile menu, page transitions, new logo, footer
- Shared parts: `Segments`, `Tabs`, `Stat`, `DayRange`, `chart-controls`, `components/fx/`, `lib/fx/`

## 3. Files modified

68 existing files, all in `web/`, plus the new files listed by `git status`. The proxy, CSP, route
handlers, API allowlist and session code are not among them.

## 4. Dependencies added

None.

## 5. Tests executed

| Check | Result |
|---|---|
| Unit tests | 313 passed (7 new) |
| ESLint, TypeScript, production build | No errors |
| Browser tests on the production build with a local backend | 15 passed, 1 skipped (`client-ip`, needs a proxy setup) |
| Sideways scroll, 18 pages x 6 widths x 4 languages | Clean. The one failure (dashboard, reduced motion) was fixed; dashboard and stock pages were then rechecked |
| Accessibility (axe), 20 pages dark and 18 light | Clean after fixing green/red contrast in the light theme and the chart's role |
| Real AI question in the browser | Answered in 11 seconds |
| Backend tests | 474 passed (2 new, for the demo-data script) |

The language browser test was already out of date (the switcher had moved into the account menu), so
the test was corrected.

Not tested: real phones, Safari and Firefox (all checks used Chromium), a full screen-reader pass,
and frame rate on slow devices.

## 6. Known issues

- The home page shows no market prices, because the free data plans don't allow public display. Its
  chart uses invented numbers and says so.
- The assistant's API doesn't stream, so an answer appears all at once.
- Asking for many charts quickly can hit the data provider's limit; the page then says the data is unavailable.
- Uzbek dates read "2026 M12 25", because the browser has no Uzbek month names.
- The console shows one old warning about `interest-cohort` in the Permissions-Policy header.

## 7. Security findings

No hole was found in these checks, made with real requests:

- 17 private page addresses, including `/dividends`, redirect to login when logged out. `/admin` answers 404.
- 17 API routes, including the three dividend ones, refuse logged-out requests at the website and at the backend.
- A forged token is refused.
- One user can't read another's watchlist, or change or delete their alert (404).
- Normal users get 404 for the admin page and admin API.
- A change request with a foreign or missing Origin is refused (403).
- Session cookies are httpOnly. CSP, no-framing and no-sniff headers are present.

This was a check of access rules, not a full penetration test.

## 8. Deployment

No migration and no new environment variable.

1. Commit on `develop`, push, open a pull request to `master`, wait for CI.
2. Merge, tag the next version (for example `v1.7.0`) and wait for the Release workflow.
3. From the Mac, run `scripts/deploy.sh v1.7.0` as described in `docs/DEPLOY.md`.
4. Check home, login, dashboard and `/dividends`. To go back, deploy the previous tag.
