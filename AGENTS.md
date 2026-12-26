# 9Drive deployment checkout

- This repo owns deployment, nginx, and operational configuration. The `9drive/` application is a separate Git submodule. Read [its coding rules](9drive/AGENTS.md) before changing it. Check both Git statuses; publish the application commit before advancing the deployment pointer.
- Never run deploy, update, restore, or live-provider operations as validation. Keep credentials, private data, and local environment files out of commits and logs.
- Run application commands inside the appropriate service. The local [React Doctor skill](.agents/skills/react-doctor/SKILL.md) uses `9drive/frontend`.

## Local memory safety

- Test only the behavior affected by the change. From the affected service run `../scripts/safe-check.sh npm test -- tests/<name>.test.<ext>` (backend: `ts`, frontend: `mjs`; AI: `tests/ai/`). Bare `npm test` fails intentionally. Do not use globs, all shards or full suites unless explicitly requested or running CI.

- On this host, T3 agents use `app-t3code-agents.slice`. Wrapped checks run separately in `app-9drive.slice` so the shared agent memory cap does not reduce the check budget. The wrapper sets limits on the validation service.
- Work solo unless explicitly asked otherwise. Run one check at a time. From `9drive/frontend` or `9drive/backend`, prefix local tests, lint, builds and diagnostics with `../scripts/safe-check.sh` (Linux user systemd + cgroup v2). Example: `../scripts/safe-check.sh node --test --test-concurrency=1 tests/ai/people-header-layout.test.mjs` in the frontend.
- Budget: 2 GiB soft, 3 GiB hard, no swap, two CPUs, 128 tasks, 300 seconds per check. After a timeout or OOM, diagnose the failure and retry with a fix or narrower scope. If controls are missing, report the issue and restore them before running checks. Node heap flags are not a memory cap. Use smaller targeted checks, not parallel suites. The wrapper cannot constrain jobs launched by a separate daemon (e.g. Docker); do not use that as a fallback.
- Never pass DOM nodes to equality assertions. Use `assert.ok(actual === expected)` or compare scalar properties. Check with `../scripts/safe-check.sh npm run lint:dom` in the frontend.
