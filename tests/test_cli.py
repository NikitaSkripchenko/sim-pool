import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
IDS = ["00000000-0000-4000-8000-00000000000" + str(i) for i in range(1, 4)]

FAKE = """#!/usr/bin/env python3
import fcntl, json, os, sys, time, uuid
from pathlib import Path

args = sys.argv[1:]
path = Path(os.environ['FAKE_DEVICES'])
with path.open('r+') as file:
    fcntl.flock(file, fcntl.LOCK_EX)
    devices = json.load(file)
    def save():
        file.seek(0)
        json.dump(devices, file)
        file.truncate()
    names_path = path.with_suffix('.names')
    names = json.loads(names_path.read_text()) if names_path.exists() else {}
    if Path(sys.argv[0]).name == 'xcrun':
        args = args[1:]
        if args[:2] == ['--set', 'testing']:
            print('{"devices":{}}')
        elif args[0] == 'list':
            print(json.dumps({'devices': {'com.apple.CoreSimulator.SimRuntime.iOS-27-0': [
                {'udid': id, 'name': names.get(id, id[-1]), 'state': state, 'isAvailable': True}
                for id, state in devices.items()
            ]}}))
        else:
            command, id = args[:2]
            if command == 'create':
                new_id = str(uuid.uuid4()).upper()
                devices[new_id] = 'Shutdown'
                names[new_id] = id
                names_path.write_text(json.dumps(names))
                save()
                print(new_id)
                sys.exit()
            if command == 'erase' and os.environ.get('FAIL_ERASE'):
                sys.exit(17)
            if command == 'delete':
                del devices[id]
            else:
                devices[id] = 'Booted' if command == 'bootstatus' else 'Shutdown'
            save()
        sys.exit()
    id = args[args.index('-destination') + 1].split('id=')[1]
    assert devices[id] == 'Booted'
    assert args[args.index('-parallel-testing-enabled') + 1] == 'NO'
    with open(os.environ['FAKE_EVENTS'], 'a') as log:
        log.write(json.dumps({'id': id, 'args': args, 'pid': os.getpid()}) + '\\n')
release = os.environ.get('FAKE_RELEASE')
deadline = time.monotonic() + 30
while release and not Path(release).exists() and time.monotonic() < deadline:
    time.sleep(0.05)
time.sleep(float(os.environ.get('TEST_DURATION', '0')))
sys.exit(int(os.environ.get('TEST_EXIT', '0')))
"""


class PoolTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.devices = self.path / "devices"
        self.events = self.path / "events"
        self.devices.write_text(json.dumps(dict.fromkeys(IDS, "Shutdown")))
        self.events.touch()
        for name in ("xcrun", "xcodebuild"):
            fixture = self.path / name
            fixture.write_text(FAKE)
            fixture.chmod(0o755)
        self.env = dict(os.environ, PATH=f"{self.path}:{os.environ['PATH']}",
                        SIM_POOL_HOME=str(self.path / "state"),
                        FAKE_DEVICES=str(self.devices), FAKE_EVENTS=str(self.events))
        self.processes = []
        self.addCleanup(self.stop_processes)
        result = self.cli("init", *IDS[:2])
        self.assertEqual(result.returncode, 0, result.stderr)

    def cli(self, *args, **env):
        if not (ROOT / "sim-pool").exists():
            return subprocess.CompletedProcess(args, 127, "", "sim-pool executable is missing")
        return subprocess.run([ROOT / "sim-pool", *args], env=self.env | env,
                              capture_output=True, text=True, timeout=30)

    def start(self, *args, **env):
        process = subprocess.Popen([ROOT / "sim-pool", *args], env=self.env | env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.processes.append(process)
        return process

    def stop_processes(self):
        for process in self.processes:
            if process.poll() is None:
                process.terminate()
            try:
                process.communicate(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()

    def rows(self):
        return [json.loads(line) for line in self.events.read_text().splitlines()]

    def wait_for_events(self, count):
        end = time.monotonic() + 20
        while time.monotonic() < end:
            if len(self.rows()) >= count:
                return
            time.sleep(0.05)
        self.fail(f"Expected {count} runs, saw {self.rows()}")

    def test_passes_xcode_arguments_and_returns_test_exit_code(self):
        result = self.cli("test", "-scheme", "test", TEST_EXIT="65")
        self.assertEqual(result.returncode, 65, result.stderr)
        row, = self.rows()
        self.assertEqual(row["args"][-1], "test")
        self.assertEqual(json.loads(self.devices.read_text())[row["id"]], "Shutdown")
        self.assertIn("available", self.cli("status").stdout)

    def test_queues_third_run_and_preserves_two_distinct_devices(self):
        command = ("test", "-scheme", "Demo")
        release = self.path / "release"
        runs = [self.start(*command, FAKE_RELEASE=str(release)) for _ in range(2)]
        self.wait_for_events(2)
        queued = self.start(*command)
        time.sleep(0.35)
        self.assertEqual(len(self.rows()), 2)
        self.assertEqual(len({event["id"] for event in self.rows()}), 2)
        release.touch()
        for run in [*runs, queued]:
            _, stderr = run.communicate(timeout=25)
            self.assertEqual(run.returncode, 0, stderr)
        self.assertEqual(len(self.rows()), 3)

    def test_counts_manual_boot_and_cancels_running_test(self):
        self.devices.write_text(json.dumps({**dict.fromkeys(IDS[:2], "Shutdown"), IDS[2]: "Booted"}))
        first = self.start("test", "-scheme", "Demo", TEST_DURATION="30")
        self.wait_for_events(1)
        queued = self.start("test", "-scheme", "Demo")
        time.sleep(0.35)
        self.assertEqual(len(self.rows()), 1)
        first.send_signal(signal.SIGINT)
        _, stderr = first.communicate(timeout=10)
        self.assertEqual(first.returncode, 130, stderr)
        _, stderr = queued.communicate(timeout=10)
        self.assertEqual(queued.returncode, 0, stderr)
        self.assertEqual(json.loads(self.devices.read_text())[IDS[2]], "Booted")

    def test_failed_erase_keeps_slot_blocked_until_recovery(self):
        result = self.cli("test", "-scheme", "Demo", FAIL_ERASE="1")
        self.assertNotEqual(result.returncode, 0)
        id = self.rows()[0]["id"]
        self.assertIn("blocked", self.cli("status").stdout)
        result = self.cli("test", "-scheme", "Demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual(self.rows()[1]["id"], id)
        result = self.cli("recover", id)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("blocked", self.cli("status").stdout)

    def test_runner_death_does_not_erase_a_live_worker(self):
        release = self.path / "release"
        run = self.start("test", "-scheme", "Demo", FAKE_RELEASE=str(release))
        self.wait_for_events(1)
        row, = self.rows()
        run.kill()
        run.wait(timeout=5)
        result = self.cli("recover", row["id"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("still running", result.stderr)
        self.assertEqual(json.loads(self.devices.read_text())[row["id"]], "Booted")
        release.touch()
        run.communicate(timeout=15)
        result = self.cli("recover", row["id"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.devices.read_text())[row["id"]], "Shutdown")

    def test_queued_cancel_never_runs_or_erases_an_external_device(self):
        self.devices.write_text(json.dumps(dict.fromkeys(IDS, "Booted")))
        run = self.start("test", "-scheme", "Demo")
        with selectors.DefaultSelector() as selector:
            selector.register(run.stderr, selectors.EVENT_READ)
            self.assertTrue(selector.select(timeout=15), "No admission decision")
            self.assertIn("Waiting for a slot", run.stderr.readline())
        run.send_signal(signal.SIGINT)
        run.communicate(timeout=5)
        self.assertEqual(run.returncode, 130)
        self.assertEqual(self.rows(), [])
        self.assertEqual(set(json.loads(self.devices.read_text()).values()), {"Booted"})

    def test_defaults_to_lightweight_failure_diagnostics(self):
        result = self.cli("test", "-scheme", "Demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        args = self.rows()[0]["args"]
        self.assertIn("-collect-test-diagnostics", args)
        self.assertEqual(args[args.index("-collect-test-diagnostics") + 1], "never")

    def test_add_expands_capacity_to_four_and_rejects_duplicates(self):
        extra = "00000000-0000-4000-8000-000000000004"
        self.devices.write_text(json.dumps(dict.fromkeys([*IDS, extra], "Shutdown")))
        for index, udid in enumerate((IDS[2], extra), start=3):
            result = self.cli("add", udid)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"limit {index}", self.cli("status").stdout)
        self.assertNotEqual(self.cli("add", extra).returncode, 0)
        release = self.path / "release"
        runs = [self.start("test", "-scheme", "Demo", FAKE_RELEASE=str(release)) for _ in range(4)]
        self.wait_for_events(4)
        self.assertEqual(len({row["id"] for row in self.rows()}), 4)
        release.touch()
        for run in runs:
            _, stderr = run.communicate(timeout=25)
            self.assertEqual(run.returncode, 0, stderr)

    def test_hold_enables_claude_interaction_until_cleanup(self):
        hook = ROOT / "sim-pool-hook"
        for arguments in ((), (IDS[2],)):
            with self.subTest(arguments=arguments):
                run = self.start("hold", *arguments, **({"FAIL_ERASE": "1"} if arguments else {}))
                with selectors.DefaultSelector() as selector:
                    selector.register(run.stdout, selectors.EVENT_READ)
                    self.assertTrue(selector.select(timeout=15), "No interactive lease")
                    udid = run.stdout.readline().strip()
                self.assertIn(udid, IDS)
                event = json.dumps({"tool_name": "mcp__Claude_Code_iOS_Simulator__control",
                                    "tool_input": {"action": "screenshot", "device": udid}})
                def decision(payload=event):
                    return subprocess.run([hook], input=payload, env=self.env, text=True,
                                          capture_output=True, timeout=10).returncode
                self.assertEqual(decision(), 0)
                self.assertEqual(decision(json.dumps({
                    "tool_name": "mcp__Claude_Code_iOS_Simulator__control",
                    "tool_input": {"action": "create", "device": udid},
                })), 2)
                self.assertEqual(decision(json.dumps({
                    "tool_name": "mcp__xcodebuildmcp__screenshot",
                    "tool_input": {"simulatorId": udid},
                })), 0)
                run.send_signal(signal.SIGINT)
                run.communicate(timeout=15)
                self.assertEqual(run.returncode, 0)
                self.assertEqual(decision(), 2)
                self.assertEqual(json.loads(self.devices.read_text())[udid], "Shutdown")

    def test_approved_temporary_device_obeys_queue_and_is_deleted(self):
        before = dict.fromkeys(IDS, "Shutdown")
        request = self.cli("request", "--device", "iPad-Pro-13-inch-M5-12GB",
                           "--runtime", "iOS-27-0",
                           "--reason", "Capture the required App Store iPad screenshots.",
                           "--why-not-pool", "Both pool devices are iPhones.")
        self.assertEqual(request.returncode, 0, request.stderr)
        approval = request.stdout.splitlines()[0]
        self.assertNotEqual(self.cli("temporary", approval).returncode, 0)
        self.assertEqual(json.loads(self.devices.read_text()), before)
        self.assertEqual(self.cli("approve", approval).returncode, 0)
        self.devices.write_text(json.dumps({**before, IDS[0]: "Booted", IDS[1]: "Booted"}))
        run = self.start("temporary", approval)
        with selectors.DefaultSelector() as selector:
            selector.register(run.stderr, selectors.EVENT_READ)
            self.assertTrue(selector.select(timeout=10), "No queue decision")
            self.assertIn("Waiting", run.stderr.readline())
        self.assertEqual(set(json.loads(self.devices.read_text())), set(IDS))
        self.devices.write_text(json.dumps(before))
        with selectors.DefaultSelector() as selector:
            selector.register(run.stdout, selectors.EVENT_READ)
            self.assertTrue(selector.select(timeout=15), "No temporary simulator")
            udid = run.stdout.readline().strip()
        self.assertNotIn(udid, IDS)
        event = json.dumps({"tool_name": "mcp__Claude_Code_iOS_Simulator__control",
                            "tool_input": {"action": "screenshot", "device": udid}})
        result = subprocess.run([ROOT / "sim-pool-hook"], input=event, env=self.env,
                                text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual(self.cli("temporary", approval).returncode, 0)
        run.send_signal(signal.SIGINT)
        _, stderr = run.communicate(timeout=15)
        self.assertEqual(run.returncode, 0, stderr)
        self.assertEqual(json.loads(self.devices.read_text()), before)

    def test_recover_deletes_temporary_device_after_runner_dies(self):
        request = self.cli("request", "--device", "iPad-Pro-13-inch-M5-12GB",
                           "--runtime", "iOS-27-0", "--reason", "Capture an iPad screenshot.",
                           "--why-not-pool", "The available slots are iPhones.")
        self.assertEqual(request.returncode, 0, request.stderr)
        approval = request.stdout.splitlines()[0]
        self.assertEqual(self.cli("approve", approval).returncode, 0)
        run = self.start("temporary", approval)
        with selectors.DefaultSelector() as selector:
            selector.register(run.stdout, selectors.EVENT_READ)
            self.assertTrue(selector.select(timeout=15), "No temporary simulator")
            udid = run.stdout.readline().strip()
        self.assertEqual(json.loads(self.devices.read_text())[udid], "Booted")
        run.kill()
        run.communicate(timeout=10)
        result = self.cli("recover", udid)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(set(json.loads(self.devices.read_text())), set(IDS))

    def test_prune_previews_then_deletes_only_requested_devices(self):
        extra = "00000000-0000-4000-8000-000000000004"
        self.devices.write_text(json.dumps(dict.fromkeys([*IDS, extra], "Shutdown")))
        result = self.cli("prune", "--keep", extra)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"{IDS[2]}  candidate", result.stdout)
        self.assertIn(f"{extra}  keep", result.stdout)
        self.assertEqual(len(json.loads(self.devices.read_text())), 4)
        result = self.cli("prune", "--keep", extra, "--delete", IDS[2])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(set(json.loads(self.devices.read_text())), {*IDS[:2], extra})

    def test_prune_rejects_entire_batch_if_a_target_is_protected_or_running(self):
        for target in IDS:
            with self.subTest(target=target):
                extra = "00000000-0000-4000-8000-000000000004"
                devices = {**dict.fromkeys([*IDS, extra], "Shutdown"), IDS[2]: "Booted"}
                self.devices.write_text(json.dumps(devices))
                result = self.cli("prune", "--delete", extra, target)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertIn(target, result.stderr)
                self.assertEqual(json.loads(self.devices.read_text()), devices)

    def test_rejects_destination_overrides(self):
        result = self.cli("test", "-scheme", "Demo", "-destination", "platform=iOS Simulator")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("-destination", result.stderr)
        self.assertEqual(self.rows(), [])

    def test_rejects_project_options_with_prebuilt_tests_before_boot(self):
        for flag in ("-scheme", "-project", "-workspace"):
            with self.subTest(flag=flag):
                result = self.cli("test", "-xctestrun", "Demo.xctestrun", flag, "Demo")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(flag, result.stderr)
                self.assertNotIn("Reserved", result.stderr)
        self.assertEqual(self.rows(), [])

    def test_uses_prebuilt_test_action(self):
        result = self.cli("test", "-xctestrun", "Demo.xctestrun")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.rows()[0]["args"][-1], "test-without-building")
