# Branch protection and commit conventions

Branch protection lives in GitHub settings, not in the repository, so it has to be switched on by a repo admin.

**Settings → Branches → Add rule** for `main`:

- Require a pull request before merging (1 approval); dismiss stale approvals on new commits
- Require review from Code Owners (after filling in `.github/CODEOWNERS`)
- Require status checks to pass, and select: `backend`, `docker`, `flutter`, `web`
- Require branches to be up to date before merging
- Require linear history; block force pushes and deletions

Commits and PR titles follow [Conventional Commits](https://www.conventionalcommits.org/):
`feat:`, `fix:`, `chore:`, `docs:`, `test:`, `refactor:`, optionally scoped, e.g. `fix(ledger): ...`.
`pre-commit install` enforces it locally on commit messages.
