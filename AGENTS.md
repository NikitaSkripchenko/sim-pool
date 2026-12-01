# Working on Sim Pool

## Scope and project map

Sim Pool is a local macOS CLI that coordinates disposable iOS simulators
across XCTest jobs and interactive agent sessions. It uses Python 3.9+ and
the standard library. There is no web app, backend service, package manager,
or separate build step.

- `sim-pool`: command parsing, file-locked JSON state, simulator inventory,
  admission, worker lifecycle, cleanup, recovery, and temporary-device approval.
- `install-sim-pool`: pool creation, CLI symlink, user-level Codex/Claude
  instructions, and opt-in hook configuration.
- `sim-pool-hook`: filters supported shell and simulator MCP calls; checks
  interactive reservations in the shared state.
- `tests/test_cli.py`: process-level CLI tests with fake `xcrun`/`xcodebuild`.
- `tests/test_install.py`: installer tests with isolated homes and fake inventory.
- `tests/test_hooks.py`: hook allow/deny decisions.
- `README.md`: installation, commands, integration paths, and troubleshooting.
- `features.json`: feature inventory and test evidence.
- `handoff.json`: dated project snapshot, validation, and follow-up work.

Read the relevant script and its tests before editing. Treat code and fresh
verification as the source of truth when the JSON snapshots are stale.

## Development workflow

1. Inspect the working tree and relevant files. Preserve unrelated changes.
2. Describe the intended change and how it will be checked.
3. Keep diffs small and consistent with the existing scripts. Prefer the
   standard library; preserve command names, flags, exit codes, and state compatibility.
4. Add or extend fixture-based tests for behavior changes, especially admission,
   cancellation, cleanup, installer preservation, and hook decisions.
5. Run the relevant tests and the full suite before reporting completion.
   Report commands, results, changed files, and any unverified behavior.

Do not swallow errors: report failures explicitly and keep failed cleanup
recoverable. Keep functions focused; add types where they clarify a change.
Update README and the JSON context files when public behavior changes. Do
not mark a feature verified without running its supporting checks.

## Verification commands

Run from the repository root:

```sh
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s tests -p 'test_install.py' -v
python3 -m json.tool features.json > /dev/null
python3 -m json.tool handoff.json > /dev/null
git diff --check
```

Tests use temporary homes, state directories, and fake Xcode commands. Use
these fixtures for routine development; do not run the real installer as a
test. No linter or type checker is configured. Do not claim real-Xcode
validation from the fixture suite.

## Runtime invariants

- All cooperating processes share `SIM_POOL_HOME` (default:
  `~/Library/Application Support/sim-pool`). Lock state changes and preserve
  atomic state replacement. Keep long-running Xcode work outside the lock.
- Count visible active devices and reservations against capacity. Do not
  bypass admission when the pool is full; strict FIFO is not promised.
- Record a worker process group before permitting it to start external work.
  Recovery must refuse cleanup while the recorded owner or worker is alive.
- Erase reusable pool devices after use. Preserve external device data and
  starting boot state. Delete temporary devices on release.
- Failed cleanup must leave a blocked, recoverable reservation.
- Temporary-device approval is one-use and expires after 30 minutes. The
  user runs `sim-pool approve REQUEST_ID` in their own Terminal. Never approve
  on their behalf.
- Hooks are cooperative guards for known tool paths, not a security boundary
  or a system-wide limit. Do not describe them as authenticating lease holders.

## Agent configuration boundaries

This file guides work in this repository. The installer generates its own
instruction blocks; it does not copy this file into a user's configuration.
It appends missing exact-heading sections to `$CODEX_HOME/AGENTS.override.md`
if that file exists, otherwise `$CODEX_HOME/AGENTS.md` (`~/.codex` by default),
and to `$CLAUDE_CONFIG_DIR/CLAUDE.md` (`~/.claude` by default).

Preserve unrelated user instructions, hooks, and settings. Existing Sim Pool
sections are not rewritten on reinstall. Test any changes to this contract
with temporary configuration directories, never the real user files.

## Real simulator work

For actual iOS XCTest jobs, use `./sim-pool test -scheme <scheme>` with the
required project, workspace, or prebuilt options. Check `./sim-pool status`
and wait for capacity. Leave externally started simulators to their owners.

For interactive work, keep `./sim-pool hold [UDID]` running and pass the printed
UDID explicitly to supported tools. Save artifacts on the Mac before release.
If existing devices cannot meet a concrete device/runtime requirement, use
`./sim-pool request --device TYPE --runtime RUNTIME --reason PURPOSE --why-not-pool MISMATCH`,
show the request to the user, and wait for their Terminal approval. Then run
`./sim-pool temporary REQUEST_ID` and release it after the task. Do not create,
erase, delete, or shut down unmanaged devices as a development shortcut.
