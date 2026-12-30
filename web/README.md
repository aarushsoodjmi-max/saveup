# SaveUp — web (Next.js)

Marketing site for SaveUp. **Today it is one landing page** (`app/page.tsx`); there is no user app,
admin panel, login page, or legal pages yet. See `../Dev_Map.md` Phase 8.

## Stack

Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS 4, shadcn-style UI primitives in
`components/ui/` (button, card, dialog, input, badge, avatar, progress, sonner toasts), `lucide-react`
icons. `package.json` also lists `@tanstack/react-query`, `axios`, `react-hook-form`, `zod`,
`recharts`, `framer-motion` and `next-themes`, which nothing uses yet.

## Run

```bash
cd web
npm install
npm run dev        # http://localhost:3000
npm run build      # production build
npm run lint
```

Node.js version: use one supported by Next.js 16 (check `package.json`/the Next docs).
No environment variables are required today. When the site starts calling the API, add the base
URL as `NEXT_PUBLIC_API_BASE_URL` (the backend's CORS allow-list is `CORS_ORIGINS`, which defaults to
`http://localhost:3000`).

## Known issues

- The "Start Saving" button links to `/login`, which does not exist (404).
- "Watch Demo" has no action.
- Copy advertises "Locked Savings" and "Emergency Access" — confirm against product decisions D1–D3
  in `../Dev_Map.md` before launch.
- There is no privacy policy, terms, support page or account-deletion page (required for the Play Store listing).
- `AGENTS.md` / `CLAUDE.md` contain tool-generated notes for AI coding agents; they are not project documentation.

## Planned

Public site with Play Store link and legal pages; hosted **emergency-contact approval page** (the
contact must be able to enter the SMS code without an account — DEF-27); admin panel for KYC,
transactions and withdrawal review.
