# Sim Pool

Sim Pool coordinates local iOS simulators when several terminal sessions or AI
agents run tests on the same Mac. Instead of each session starting its own
simulator, jobs share a pool with a fixed capacity (two devices by default).
When capacity is full, the next job waits.

Run `sim-pool test -scheme MyApp` in your app directory. Sim Pool reserves a
device, boots it, streams `xcodebuild` output, and shuts down and erases the
device afterward. Test results and build caches stay on the Mac. Interactive
work such as screenshots uses a reservation kept open with `sim-pool hold`.

The project includes a Python CLI, an installer that adds user-level Codex and
Claude Code instructions, and optional tool-call guards. It runs locally
without a daemon, service, or third-party Python packages.

- [Install and run your first test](#install)
- [What the installer changes, including AGENTS.md](#what-the-installer-changes)
- [Command reference](#command-reference)
- [Guard agent tool calls](#guard-agent-tool-calls)
- [Request a temporary device](#request-a-temporary-device)
- [Develop](#develop)

## Requirements

- macOS with Xcode selected as the active developer directory.
- Python 3.9 or later available as `python3`.
- An installed iOS Simulator runtime. The default setup uses an iPhone 17
  device type and the iOS 27.0 runtime.

Check the local tools and available Simulator identifiers:

```sh
xcodebuild -version
python3 --version
xcrun simctl list devicetypes
xcrun simctl list runtimes
```

## Install

```sh
git clone https://github.com/NikitaSkripchenko/sim-pool.git
cd sim-pool
./install-sim-pool
export PATH="$HOME/.local/bin:$PATH"
sim-pool status
```

Expect two available devices, `Sim Pool A` and `Sim Pool B`. The installer
creates them once, links the CLI into `~/.local/bin`, and adds user-level
instructions for Codex and Claude Code. Re-running it uses the existing pool.
Keep the checkout in place because the installed command points to it.

If the default device type or runtime is unavailable, pass the identifiers
from the lists above:

```sh
./install-sim-pool --device DEVICE_TYPE_IDENTIFIER --runtime RUNTIME_IDENTIFIER
```

The `export` above applies to the current shell. Add it to your shell profile
(for example, `~/.zshrc`) to keep the command available in new terminals.
The installer does not edit your shell profile. Open fresh agent sessions after installation.
To enforce the workflow on supported agent tool calls, see
[Guard agent tool calls](#guard-agent-tool-calls).

From your app directory, run your first test:

```sh
cd /path/to/MyApp
sim-pool test -scheme MyApp
# For a workspace:
sim-pool test -workspace MyApp.xcworkspace -scheme MyApp
```

Replace the example app path and scheme with your own. Expect reservation,
boot, result-bundle path, and cleanup messages, plus Xcode's test output.
After the run, `sim-pool status` should show the released device as `available`.

### Use existing devices instead

To use two existing disposable devices, set up their UDIDs manually:

```sh
mkdir -p ~/.local/bin
ln -s "$PWD/sim-pool" ~/.local/bin/sim-pool
xcrun simctl list devices available
sim-pool init FIRST_UDID SECOND_UDID
```

Run commands from the repository root. Pick two available, shut-down iOS devices from the default set that are safe to erase. Use freshly configured devices if your first job needs a clean simulator. Initialization only records the two UDIDs.

This manual setup does not add agent instructions or hooks. Run
`./install-sim-pool` afterward to add the instructions; it reuses the
configured pool. Add `--hooks` if you also want the tool-call guards.

## What the installer changes

Run `./install-sim-pool` once per macOS account. It makes these changes:

| Location | Change |
| --- | --- |
| CoreSimulator default device set | Creates `Sim Pool A` and `Sim Pool B` if no pool is configured. |
| `~/Library/Application Support/sim-pool/pool.json` | Records pool UDIDs; later holds reservations and temporary-device requests. |
| `~/.local/bin/sim-pool` | Creates a symlink to this checkout's `sim-pool` executable. An unrelated existing command causes installation to stop. |
| `~/.codex/AGENTS.md` | Appends simulator instructions, unless the override file described below exists. |
| `~/.claude/CLAUDE.md` | Appends simulator instructions, including the interactive reservation rule. |
| `~/.codex/hooks.json` | With `--hooks` only: installs the Sim Pool `PreToolUse` guard. |
| `~/.claude/settings.json` | With `--hooks` only: installs the same guard while preserving unrelated settings and hooks. |

### Which AGENTS.md is changed?

The installer writes to the user's **Codex configuration directory**. It does
not change `/AGENTS.md`, `~/AGENTS.md`, or any project's `AGENTS.md`.
The `AGENTS.md` in this repository guides development of Sim Pool itself;
the installer does not copy it to the user configuration.

The exact destination is selected in `install-sim-pool`:

1. Use `$CODEX_HOME` when set, otherwise `~/.codex`.
2. If `AGENTS.override.md` is an existing file in that directory, append to it.
3. Otherwise append to `AGENTS.md`, creating it if necessary.

Claude's destination is `$CLAUDE_CONFIG_DIR/CLAUDE.md` when that variable is
set, otherwise `~/.claude/CLAUDE.md`. The hook configuration files use those
same configuration directories. The installer prints each selected path as
`Configured /actual/path/to/file`.

### What instructions are added?

For Codex, two sections are appended. The example below uses a placeholder
checkout path; the installer writes the **absolute path on the user's Mac**,
so agents can invoke the CLI from any project directory:

```markdown
## Local iOS simulator pool

For local iOS XCTest, use `/absolute/path/to/sim-pool/sim-pool test -scheme <scheme>`. Pass project, workspace, or prebuilt test options as needed. Use `/absolute/path/to/sim-pool/sim-pool status` to check capacity. Wait if the pool is full. Leave externally started simulators to their owners.

## Temporary iOS simulators

Reuse existing simulators first. If the deliverable requires a device type or iOS runtime the available simulators cannot provide, explain the concrete need and use `/absolute/path/to/sim-pool/sim-pool request --device TYPE --runtime RUNTIME --reason PURPOSE --why-not-pool MISMATCH`. Present the request to the user. Ask them to run the printed approval command in their Terminal and do not approve on their behalf. After approval, run `/absolute/path/to/sim-pool/sim-pool temporary REQUEST_ID`, wait for the UDID and use it for interactive simulator calls. Save artifacts on the Mac. Stop the reservation after the task so Sim Pool can delete the device.
```

Existing content is preserved. Each section is added only if its exact heading
is absent as a complete line. Re-running the installer does **not** duplicate
sections, but it also does **not** refresh an existing section's text. To refresh
outdated rules or paths, manually remove just the two Sim Pool sections from
the selected file and rerun the installer. Keep unrelated instructions.
The installer does not create a backup of instruction files.

Instructions tell agents which commands to use; optional hooks reject known
tool calls that bypass that workflow. Open a fresh Codex or Claude Code
session after installation so the client can load the changes. Neither
mechanism imposes a system-wide simulator limit; see
[How the limit works](#how-the-limit-works).

## Run tests

From an Xcode project directory:

```sh
sim-pool test -scheme MyApp
sim-pool status
```

Pass Xcode options such as `-project`, `-workspace` or `-only-testing` as usual. The runner selects the action and destination and disables parallel test workers. It prints the waiting, boot and cleanup times. Test output streams directly, and the result bundle stays on the Mac after cleanup. By default, failed tests skip verbose simulator diagnostics to avoid long collection delays. To collect them explicitly, pass `-collect-test-diagnostics on-failure`.

For longer builds, build first and give the runner the compiled test bundle. The slot is then occupied only while the simulator is in use. Pass the `-xctestrun` path without `-scheme`, `-project` or `-workspace`.

```sh
xcodebuild build-for-testing -scheme MyApp -destination 'generic/platform=iOS Simulator'
sim-pool test -xctestrun /absolute/path/to/MyApp.xctestrun
```

Use Ctrl-C to cancel a wait or active run. If cleanup fails or the runner is forcibly terminated, inspect `sim-pool status`. Once the recorded processes have exited, `sim-pool recover UDID` retries shutdown and erase for that slot. Recovery erases a pool slot. External interactive devices keep their data.

## Expand the pool

Create a dedicated iOS simulator in Xcode or with `xcrun simctl create`, then
register its UDID while it is shut down:

```sh
sim-pool add NEW_DEVICE_UDID
sim-pool status
```

Each addition raises the limit by one. Visible external devices, such as a
manually started Duo, still take one place in that limit. Registered devices
are erased after tests. Existing reservations continue to run during expansion.

## Guard agent tool calls

Run `./install-sim-pool --hooks` to append a global PreToolUse guard for Codex
and Claude Code. Preserve other hooks and open fresh sessions. If Codex asks
to trust the hook, review it via `/hooks`. The guard rejects direct XCTest and
known simulator-mutating tools. Use `sim-pool test` for XCTest. Read-only
inventory and standard builds remain available. Use Terminal for manual
administration of special devices.

For interactive work, start a lease and keep it running while you use the
simulator tools:

```sh
sim-pool hold
sim-pool hold EXISTING_DEVICE_UDID
```

Use one of these commands per session. The first chooses a free pool slot.
The second requests a specific existing device, for example a dedicated Duo.
Both count toward the visible Mac limit. Pass the printed UDID explicitly to
Claude simulator calls (`device`) or supported Xcode MCP calls (`simulatorId`).
The hook checks for a ready, live interactive lease at that UDID. It does not
authenticate the agent that holds the lease. Creation, cloning and direct
XCTest remain blocked through supported agent tool paths. Manage devices in
your own Terminal.

Ctrl-C releases the lease. Pool slots are erased. An existing device outside
the pool keeps its data and its starting boot state. Reinstall the hooks with
`./install-sim-pool --hooks` to remove any old static device exception.

The guard only sees tool calls surfaced by the client. It does not govern
manual Xcode or Simulator.app operations or indirect commands hidden in
scripts. To remove it, remove its PreToolUse entry pointing to
`sim-pool-hook` in each client configuration.

## Request a temporary device

Use an existing pool simulator or lease an existing special device first.
Request a new simulator only when a required device type or runtime cannot
be met by the existing ones. For example, iPhone screenshots cannot satisfy
an iPad screenshot requirement.

The agent requests the exact configuration and explains the deliverable
and the mismatch with the pool:

```sh
sim-pool request \
  --device com.apple.CoreSimulator.SimDeviceType.iPad-Pro-13-inch-M5-12GB \
  --runtime com.apple.CoreSimulator.SimRuntime.iOS-27-0 \
  --reason "Capture the required iPad App Store screenshots" \
  --why-not-pool "Both reusable devices are iPhones"
```

The agent shows the request to the user. In their own Terminal, the user
can approve the request with `sim-pool approve REQUEST_ID`. An approval is
valid once for 30 minutes. If it expires while the job waits, ask the user
to approve again. The agent can then start:

```sh
sim-pool temporary REQUEST_ID
```

The command waits in the same queue before creating the simulator and
prints a UDID after the simulator boots. Keep the command running and
pass that UDID explicitly to interactive tools. Save screenshots and
other deliverables outside the simulator. Ctrl-C releases the lease
and deletes the temporary simulator. If the runner was killed or
cleanup fails, use `sim-pool status` and `sim-pool recover` with the
recorded identifier after its processes exit.

The hooks block direct creation and the approval command on supported
agent tool paths. The approval flow coordinates cooperative local
agents. It does not isolate programs running under the same macOS account.

## Remove retired simulators

Preview both the default set and Xcode's testing set. Pass the same keep list
when applying the reviewed deletion list. Pool slots and recorded leases are
protected automatically.

```sh
sim-pool prune --keep SPECIAL_DEVICE_UDID
sim-pool prune --keep SPECIAL_DEVICE_UDID --delete RETIRED_UDID_1 RETIRED_UDID_2
```

Deletion is permanent. The command rejects the entire selection if any
requested device is active, protected or missing at validation. Stop active
devices separately after checking their owners. Runtime failures during deletion
can leave a partially applied batch. Each completed deletion is printed.

## How the limit works

Runner processes coordinate through a local file lock and a record of the current slots. Xcode runs outside the lock. A waiting command retries when capacity is available. Strict FIFO ordering is not guaranteed.

The runner counts devices in the default and Xcode parallel-testing sets. A visible external boot takes capacity. Direct calls to Xcode or Simulator can still bypass the shared limit, and custom device sets or other macOS users are outside this inventory.

By default, the state, per-project/per-device build caches and test results live in `~/Library/Application Support/sim-pool`. Use the same location across sessions. The CLI has no daemon and needs no SimSlim install. When no runs are active, old result bundles and build caches can be removed independently of the pool state.

## Command reference

Run `sim-pool` commands from your app directory unless noted otherwise.
Administrative commands blocked by installed agent hooks must be run by the
user in Terminal.

| Command | Purpose |
| --- | --- |
| `./install-sim-pool [--hooks] [--device TYPE] [--runtime RUNTIME] [--repo PATH]` | Run from this checkout: install using that checkout (or `--repo`), configure a new pool if needed, and append user instructions. Hooks are opt-in. |
| `sim-pool init FIRST_UDID SECOND_UDID` | Register exactly two different, available, shut-down iOS simulators in the default set. Fails if a pool already exists. |
| `sim-pool add UDID` | Add another disposable iOS device and raise the capacity by one. |
| `sim-pool status` | Show the limit, visible active count, reservations, and blocked or available slots. |
| `sim-pool test XCODE_OPTIONS...` | Queue an XCTest run; select the destination and disable Xcode's parallel test workers. |
| `sim-pool hold [UDID]` | Reserve and boot an existing device until Ctrl-C; print its UDID when ready. |
| `sim-pool request --device TYPE --runtime RUNTIME --reason PURPOSE --why-not-pool MISMATCH` | Record the need for a temporary device and print a request ID and approval command. |
| `sim-pool approve REQUEST_ID` | User-only Terminal step: approve one temporary device for 30 minutes. |
| `sim-pool temporary REQUEST_ID` | Wait for capacity, consume approval, create and hold a temporary device; delete it on release. |
| `sim-pool recover IDENTIFIER` | Retry cleanup of a recorded reservation after its owner and worker exit. Use the identifier shown by `status` or the failure message. |
| `sim-pool prune [--keep UDID] [--delete UDID ...]` | Preview candidates, or permanently delete explicitly selected shut-down, unprotected devices. Repeat `--keep` as needed. |

### Configuration and files

| Setting or path | Default / behavior |
| --- | --- |
| `SIM_POOL_HOME` | CLI and hook state directory; defaults to `~/Library/Application Support/sim-pool`. All cooperating sessions must share it. The installer rejects a different location for the shared installation. |
| `CODEX_HOME` | Codex instruction and hook directory; defaults to `~/.codex`. |
| `CLAUDE_CONFIG_DIR` | Claude instruction and hook directory; defaults to `~/.claude`. |
| `pool.json`, `lock` | Shared runtime state and process lock inside the state directory. Do not edit while jobs are active. |
| `build/<project-hash>/<UDID>/` | Default per-project/per-device Derived Data cache inside the state directory. Override with `-derivedDataPath`; not added for prebuilt tests. |
| `results/<random-id>.xcresult` | Default result bundle inside the state directory. Override with `-resultBundlePath`. |

## Remove the agent integration

There is no uninstall command. After all jobs and interactive reservations
finish:

1. In the instruction files printed by the installer, remove only the
   `## Local iOS simulator pool` and `## Temporary iOS simulators` sections.
2. If you installed hooks, remove only the command hook pointing to this
   checkout's `sim-pool-hook` from the two client configurations. Preserve
   other hooks and settings.
3. Remove `~/.local/bin/sim-pool` if it still points to this checkout. Open
   fresh agent sessions.

These steps leave pool devices, state, caches, and results on disk. Review
them separately in Terminal before deleting anything. Keep `pool.json` while
any reservation may still need recovery.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| A run is waiting with both pool devices shown as available | Run `sim-pool status`. Simulators already running outside the pool count toward the limit. Shut down any external devices you are finished using. |
| Simulator controls are blocked | Start `sim-pool hold`, wait for the UDID, and pass it to the tool. Keep the lease running while you interact with the device. |
| A slot stays blocked after a crash | Check the recorded process in `sim-pool status`. After it exits, run `sim-pool recover UDID` to retry cleanup. |
| Agent instructions seem missing | Check the installer's `Configured ...` output, `CODEX_HOME`, and `AGENTS.override.md`. Open a fresh session. Existing Sim Pool sections are not automatically updated. |
| `sim-pool: command not found` | Add `~/.local/bin` to `PATH`, or use `"$HOME/.local/bin/sim-pool"`. Keep the original checkout in place. |

## Develop

```sh
python3 -m unittest discover -s tests -v
```

Tests run the actual CLI in separate processes with isolated simulator and Xcode fixtures.
They do not boot real simulators or modify your actual agent configuration.
The project uses Python's standard library and has no separate build, linter,
or type-checker configuration.

For a focused installer check and JSON validation:

```sh
python3 -m unittest discover -s tests -p 'test_install.py' -v
python3 -m json.tool features.json > /dev/null
python3 -m json.tool handoff.json > /dev/null
git diff --check
```

Repository context for contributors and coding agents:

- [AGENTS.md](AGENTS.md): architecture, development commands, and simulator ownership rules.
- [features.json](features.json): implemented features, acceptance criteria, and supporting tests.
- [handoff.json](handoff.json): current handoff, verification evidence, and known follow-up work.

The two JSON files are maintained project documentation; the CLI does not
read them. Update them when behavior or verification status changes.
