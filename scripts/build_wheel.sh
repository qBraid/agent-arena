#!/bin/sh
# Build the qbraid-agent-arena wheel with the kit bundled inside (arena/_kit = every tracked file except arena/).
# Output: dist/qbraid_agent_arena-<version>-py3-none-any.whl
set -eu
cd "$(dirname "$0")/.."
B=$(mktemp -d)
git archive HEAD | tar -x -C "$B"
mkdir -p "$B/arena/_kit"
for d in examples problems docs skills templates tests README.md; do
  [ -e "$B/$d" ] && cp -r "$B/$d" "$B/arena/_kit/"
done
python3 -m pip wheel --no-deps --no-build-isolation -q -w dist "$B"
rm -rf "$B"
ls -la dist/*.whl
