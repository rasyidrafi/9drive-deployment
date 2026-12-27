#!/bin/sh
set -eu
exec bun "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/check.cjs" "$@"
