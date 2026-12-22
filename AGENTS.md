# Shikigarasu

Use [VALIDATION.md](VALIDATION.md) for the behavior contract, mapped tests
and release checks. Run `npm test -- --run` at the repository root before
committing. The repository-only CI run skips checks against the local host.

- Claude definitions live in `agents/`. Keep explicit commands in `commands/`
  and automatic entries in `skills/` compatible. The host loads the optional
  dispatch rule in `rules/common/` separately.
- The Codex plugin ships from `codex/`. Keep its skill self-contained and
  leave model selection and permissions with the host.
- Check the affected plugin manifests in `.claude-plugin/` and
  `codex/.codex-plugin/` when preparing an update. The root `package.json`
  belongs to the private test runner.

Keep personal settings, raw sessions and machine-specific receipts outside
the repository. Report source checks, installation, discovery and observed
model behavior separately.
