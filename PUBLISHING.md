# Publishing checklist (maintainers)

The qBraid project `agent-arena` exists as a **private draft** (definition: `project.json`). It links this repo at tag
`v0.1.0` and three skills uploaded privately: arena-coordinator `arenac_nkyixo`, arena-player `arenap_l4cmba`,
arena-referee `arenar_jpd2q7`. No environment: the framework is standard-library Python.

To go public, in order:

1. Choose a LICENSE (none yet; the bundled three.js keeps its MIT licence) and review the repo for a public audience.
2. Make the GitHub repo public.
3. `qbraid projects get agent-arena --setup --inspect-repository --json`, then a test install into a scratch dir with
   `--reviewed-revision`, and follow the README "On qBraid" section word for word.
4. `qbraid skills request-publish` for each of the three skills; wait for approval.
5. `qbraid projects publish request agent-arena --json`, then `publish status`.

Moving the tag or re-uploading a skill after approval resets review: bump to a new tag/version and `configure` instead.
