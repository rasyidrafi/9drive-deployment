# 9Drive deployment checkout

- This repo owns deployment, nginx, and operational configuration. The `9drive/` application is a separate Git submodule. Read [its coding rules](9drive/AGENTS.md) before changing it. Check both Git statuses; publish the application commit before advancing the deployment pointer.
- Never run deploy, update, restore, or live-provider operations as validation. Keep credentials, private data, and local environment files out of commits and logs.
- Run application commands inside the appropriate service. The local [React Doctor skill](.agents/skills/react-doctor/SKILL.md) uses `9drive/frontend`.
