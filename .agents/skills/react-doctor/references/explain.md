# Explaining React Doctor findings

9Drive's Doctor scripts use Bun's native linter. Start with the exact rule ID
in the diagnostic (for example, `react/no-array-index-key`). From
`9drive/frontend/`, run one wrapped command at a time:

```sh
# Show documentation and examples for a built-in rule.
../scripts/safe-check.sh bun lint --no-script --explain=react/no-array-index-key
# Discover built-in rule IDs (not the project's active rules).
../scripts/safe-check.sh bun lint --no-script --rules
```

Read `doctor.config.json` for the project's enabled rules, severities, and
file overrides. Bun's documentation describes built-in defaults, not local
policy. For a custom `react-policy/*` rule, read its implementation in
`doctor.policy.mjs`; it is not part of Bun's built-in rule catalog.

Explain what triggered the diagnostic, what can go wrong, and how to fix it.
Do not change rule settings as part of fixing findings. To recheck working
changes, use `../scripts/safe-check.sh bun run doctor:local` from the same
directory. See `9drive/docs/linting.md` for the project's lint policy.
