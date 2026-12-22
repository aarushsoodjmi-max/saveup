## What and why

<!-- One or two sentences. Link the Dev_Map item / DEF-xx this closes. -->

## How it was tested

- [ ] `make check` (backend)
- [ ] `flutter analyze` / `flutter test` (if `app/` changed)
- [ ] `npm run lint && npm run build` (if `web/` changed)

## Checklist

- [ ] Money paths use `Decimal` (never float) and go through `LedgerService`
- [ ] New migration applies to an empty DB and `alembic check` is clean
- [ ] Dev_Map.md and docs updated where behaviour changed
- [ ] PR title follows Conventional Commits (`feat:`, `fix:`, `chore:` ...)
