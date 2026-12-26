# Validation Contract

Shikigarasu is a released Tier 1 asset. A change is releasable only when its
behavior contract, local test battery, and repository CI agree.

## Contract

- The Claude and Codex adapters keep separate authority and runtime surfaces.
- The Codex plugin is self-contained, portable, and implicitly invokable only
  for the positive trigger cases documented in its skill.
- Queue state, tiered independent review, convergence ceilings, authority
  boundaries, and evidence reporting remain explicit and testable.
- **Progress after two fixes.** A clean ticket needs no extra work. If a
  blocker remains, assess it before any further fix. A separately pinned
  round-two manifest can support one narrower third fix when a verified
  repair, a different reproducible blocker, a changed strategy and the
  original scope and budget justify it. Round three also needs the saved
  round-two decision and a changed reviewed file. A command without a result
  is not a failure. A timeout or incomplete run requires diagnosis even when
  it reports zero failures. Check both the receipt and its individual checks
  at the checkpoint and before closure. Stop on regressions, repeated failures
  without progress, unknown limits or a stricter host policy.
- **Final evidence.** A continuation decision never closes a ticket.
  Preserve scope, findings, prior evidence and the frozen review policy.
  Require the original counterexample to pass and independent review of
  the final artifact. Never grant a fourth round or reset a retry limit.
- **Feedback.** A host may use a bounded result for an already tracked
  task. The checker does not access a store, create an observation, adopt
  advice, authorize side effects or establish that a lesson helped.
- Required independent review excludes the work-order author, coordinator
  and producer, including outside a queue. Advice cannot satisfy a required
  pass. The coordinator verifies roles and event order from source evidence.
- For an experiment, preserve the plan before the first measurement. When
  authorized, create a new file exclusively and leave prior plans intact.
  For read-only work, declare the plan visibly before measuring, label the
  evidence as text only and write no files. Stop if the run needs a prohibited
  write, required evidence cannot be produced or the setup is unauthorized.
  Record deviations, including plans supplied after measurement.
- Codex follows the host's model policy, respects the separate advisor
  permission and skips unverifiable advice. Worker output cannot change
  the user's language preference.
- Codex closure review policy is frozen before work: tier 0/1/2 requires
  0/1/2 reviewers, while legacy manifests without a tier remain on the old
  dual-review requirement. Explicit policies must match a separately supplied
  trusted baseline; invalid shapes or mismatches fail closed. High-risk and
  closure-gate changes remain tier 2.
- Machine-coupled runtime checks may be skipped in CI, but must pass locally
  before a release or plugin update.
- The Claude adapter states in its own source how the shared execution-selection
  paths, verification evidence, fresh-context review, state continuation and
  improvement capture map onto Claude-native tools (`Agent`, slash commands,
  background Bash, Task list). It reuses the shared contract, the existing
  `closure_gate.py` checker and the existing capture writer; it adds no second
  orchestrator, checker or tier registry and copies no Codex runtime setting.
- For natural language, simple edits and their checks stay with the main
  session. Evaluate review independently. A required review can add a
  reviewer without adding an implementer or opening a queue. Preserve the
  four manual commands, their arguments and their empty-input prompts.

## Mapped tests

- `tests/check-shikigarasu-contract.ps1`: Claude adapter and shared-contract
  checks including Soen's plan rules and Seiran's ordered report headings.
  `-RepoOnly` excludes machine runtime checks in CI.
- `tests/check-codex-authority.ps1`: Codex ownership, installation surface,
  trigger boundary, and self-contained contract.
- `tests/test_codex_routing_contract.py`: static checks for review eligibility,
  experiment evidence, optional consultation and user-facing language.
  For native acceptance, inspect tool events separately. Check a writable
  run with an existing plan and a read-only run with no file changes. Record
  the first measurement, the earlier declaration and the evidence available
  to the caller. A final report alone cannot establish that order.
- `tests/test_axis_routing_contract.py`: Claude axis boundaries, dispatch-rule
  guards, entry registration, shared-capability mapping and coverage of
  `tests/fixtures/axis-routing-host-acceptance.json`. These are source checks.
  In a native trial run the natural prompts and the manual checks separately.
  Keep expected calls out of the subject's input. Record actual entry, model,
  tools, worker and reviewer calls, side effects, results and available usage.
  Report any stricter host review requirements separately from adapter routing.
- `tests/test_agy_routing.py`: bounded external-review routing.
- `tests/test_probe_shikigarasu_contract.py`: offline checks for the probe,
  including report field order, source binding and argument handling.
- `codex/skills/shikigarasu/scripts/probe_shikigarasu_contract.py`: optional
  live discovery probe. Running without arguments uses model quota and
  requires authorization. Use `--help` for offline help. Unknown options
  fail before model startup. Compare the installed skill with the intended
  source and report the review count for the high-risk tier.

## Gates

- `npm run test:closure` runs `tests/test_closure_gate.py` for the frozen spec,
  behavioral TDD, final artifact, independent review and convergence checks.
  Exercise both the call to continue and the final check. Invalid or stale
  evidence must block without mutating a queue.
- `tests/test_test_runner.py`: durable test launch/status, output capture, failures, timeout and run-directory collision handling. A run handle is not success; inspect its terminal result.
- Spec-driven integration must map the approved requirements to tickets and raw evidence. The checker cannot establish receipt authenticity, actual model identity, crash recovery, or OS containment.

- Local: `npm test -- --run` must pass before commit. The extra `--run` is
  accepted for compatibility with the Claude Code pre-commit hook. Codex must
  run the same command explicitly because that host does not execute Claude's
  hook.
- CI: `.github/workflows/validate.yml` runs the repository-only battery on
  every push and pull request.
- Release: both local and CI gates must pass; a process start is not a pass.

## Update rule

Any change to a contract item must update its mapped test in the same change.
If a command, path, runtime dependency, or gate changes, update this document,
`package.json`, and CI together.
