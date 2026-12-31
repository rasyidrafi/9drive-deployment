# 9Drive deployment checkout

- This repo owns deployment, nginx, and operational configuration. The `9drive/` application is a separate Git submodule. Read [its coding rules](9drive/AGENTS.md) before changing it. Check both Git statuses; publish the application commit before advancing the deployment pointer.
- Never run deploy, update, restore, or live-provider operations as validation. Keep credentials, private data, and local environment files out of commits and logs.
- Run application commands inside the appropriate service. The local [React Doctor skill](.agents/skills/react-doctor/SKILL.md) uses `9drive/frontend`.
- Push back on materially unsafe, incorrect, or unscalable designs, even if already in production. Explain the concrete failure mode and propose a safer design; do not present a timeout increase or other mitigation as a structural fix.

## Local memory safety

- Test only affected behavior. From `9drive/backend` run `../scripts/safe-check.sh bun run test -- tests/<name>.test.ts`; from `9drive/frontend` use `tests/<name>.test.mjs`. Use `tests/ai/` only for affected optional AI behavior. `bun run test` without a file fails intentionally. No globs, all shards or full suites unless explicitly requested or running CI.
- Work solo unless explicitly asked otherwise. Run one check at a time per agent. Prefix service tests, lint, builds and diagnostics with `../scripts/safe-check.sh`. The user systemd manager shares four admission slots across checkouts: focused single-file tests and Biome/DOM lint use one slot (1 GiB soft, 1.5 GiB hard, 1.5 CPUs); full/typed lint, either Doctor script and recognized service typechecks use two slots (2 GiB soft, 3 GiB hard, two CPUs); builds, installs, fixes and other commands take all four at the heavier limits. Wrapped typechecks targeting the same incremental cache wait for one another before claiming slots.
- Wrapped checks run in `app-9drive.slice`, separate from agents in `app-t3code-agents.slice`. Each check has no swap, at most 128 tasks and 300 seconds after admission; startup (including queueing) is limited to 900 seconds. Diagnose timeouts or OOMs before retrying with a fix or narrower scope. If user systemd or cgroup v2 limits are missing, report and restore them before checking; never bypass with uncapped commands or a separate daemon such as Docker.
- Never pass DOM nodes to equality assertions. Use `assert.ok(actual === expected)` or compare scalar properties. Check with `../scripts/safe-check.sh bun run lint:dom` in the frontend.
