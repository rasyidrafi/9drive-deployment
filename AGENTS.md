# 9Drive deployment checkout

- This repo owns deployment, nginx, and operational configuration. The `9drive/` application is a separate Git submodule. Read [its coding rules](9drive/AGENTS.md) before changing it. Check both Git statuses; publish the application commit before advancing the deployment pointer.
- Never run deploy, update, restore, or live-provider operations as validation. Keep credentials, private data, and local environment files out of commits and logs.
- Run application commands inside the appropriate service. The local [React Doctor skill](.agents/skills/react-doctor/SKILL.md) uses `9drive/frontend`.

## Local memory safety

- On this T3 host all agents and wrapped checks share `app-t3code-agents.slice`. Before heavy work verify `systemctl --user show app-t3code-agents.slice -p MemoryMax -p MemoryHigh -p MemorySwapMax` reports 1073741824, 805306368 and 0 respectively. If the shared cap is missing, stop and report it. This account-level setting is not installed by Git.
- Work solo unless explicitly asked otherwise. Run one check at a time. From `9drive/frontend` or `9drive/backend`, prefix local tests, lint, builds and diagnostics with `../scripts/safe-check.sh` (Linux user systemd + cgroup v2). Example: `../scripts/safe-check.sh node --test --test-concurrency=1 tests/ai/people-header-layout.test.mjs` in the frontend.
- Budget: 768 MiB soft, 1 GiB hard, no swap, one CPU, 64 tasks, 60 seconds per check. On OOM, timeout or missing controls, stop and report. Never bypass limits, raise them or retry the same job. Node heap flags are not a memory cap. Use smaller targeted checks, not parallel suites. The wrapper cannot constrain jobs launched by a separate daemon (e.g. Docker); do not use that as a fallback.
- Never pass DOM nodes to equality assertions. Use `assert.ok(actual === expected)` or compare scalar properties. Check with `../scripts/safe-check.sh npm run lint:dom` in the frontend.
