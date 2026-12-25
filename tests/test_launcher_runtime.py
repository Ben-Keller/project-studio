"""Runtime contracts using synthetic process IDs and temporary launcher state."""
from pathlib import Path
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch

from app.runtime import ports, processes, resources
from app.launchers import AppLauncher, LaunchProcess
import local_tools_launcher as launcher


class DesktopCompatibilityTests(unittest.TestCase):
    def test_studio_import_is_independent_of_desktop_generators(self):
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(
                [sys.executable, "-B", "-c",
                 "import sys, local_tools_launcher\n"
                 "assert 'install_related_desktop_apps' not in sys.modules\n"
                 "assert 'install_tools_launcher_app' not in sys.modules\n"
                 "assert 'desktop.macos.icons' not in sys.modules"],
                cwd=Path(__file__).resolve().parents[1],
                env=dict(os.environ, PROJECT_STUDIO_DATA_DIR=folder), check=True,
            )

    def test_legacy_commands_share_launcher_types_and_icon_writer(self):
        import install_related_desktop_apps as related
        import install_tools_launcher_app as wrapper
        from app import launchers
        from desktop.macos import icons

        for name in ("AppLauncher", "LaunchProcess", "IconTheme", "DEFAULT_ICON",
                     "apps_from_catalog", "default_apps"):
            self.assertIs(getattr(related, name), getattr(launchers, name))
        self.assertIs(related.write_app_icon, icons.write_app_icon)
        self.assertIs(wrapper.write_app_icon, icons.write_app_icon)

    def test_wrapper_template_quotes_paths(self):
        import install_tools_launcher_app as wrapper

        root = Path('Project "Demo"')
        source = wrapper.native_launcher_source(root, root / "python", root / "launcher.py")
        self.assertIn(wrapper.swift_string(root / "launcher.py"), source)
        self.assertIn("<html", wrapper.loading_page())


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.web = LaunchProcess("web", self.root, "serve --port 8100", ports=(8100,))
        self.app = AppLauncher("Demo", "demo", "http://localhost:8100/view?q=a",
                               (self.web,), health_url="http://localhost:8100/health")

    def test_conflict_remaps_command_url_and_health_without_editing_registration(self):
        with (patch.object(launcher, "STATE_ROOT", self.root),
              patch.object(launcher, "_pids_for_port", return_value=[45]),
              patch.object(launcher, "_describe_port_owners", return_value="pid 45"),
              patch.object(launcher, "_status_url", return_value=False),
              patch.object(ports, "can_bind_port", side_effect=[False, True])):
            prepared, plan = launcher._prepare_launch_process(self.app, self.web)
        self.assertEqual(prepared.command, "serve --port 8101")
        self.assertEqual(prepared.ports, (8101,))
        self.assertEqual(plan["runtime_url"], "http://localhost:8101/view?q=a")
        self.assertEqual(ports.app_health_url(self.app, plan["runtime_url"]), "http://localhost:8101/health")
        self.assertEqual(self.web.ports, (8100,))
        self.assertEqual(self.web.command, "serve --port 8100")

    def test_search_stops_at_port_limit_and_leaves_unknown_commands_alone(self):
        with patch.object(ports, "can_bind_port", return_value=False) as probe:
            self.assertIsNone(ports.available_port("localhost", 65534))
            self.assertEqual(probe.call_args_list, [call("localhost", 65534), call("localhost", 65535)])
        self.assertEqual(ports.rewrite_command_port("serve 8100", 8100, 8101), ("serve 8100", False))

    def test_restart_validates_all_children_before_signalling_any(self):
        api = LaunchProcess("api", self.root, "run")
        app = AppLauncher("Demo", "demo", self.app.url, (self.web, api))
        child = Mock(pid=45)
        child.poll.return_value = None
        with (patch.object(processes.os, "getpgid", return_value=45),
              patch.object(processes.os, "killpg") as send):
            with self.assertRaisesRegex(ValueError, "Studio session"):
                processes.stop_for_restart(app, {("demo", "web"): child})
            send.assert_not_called()

    def test_stop_records_graceful_exit_and_removes_pid_file(self):
        pid = self.root / "web.pid"
        pid.write_text("45")
        log = self.root / "launcher.log"
        with (patch.object(processes, "process_port_pids", return_value=[]),
              patch.object(processes, "_pid_group_id", return_value=45),
              patch.object(processes, "pid_alive", side_effect=[True, True, False, False]),
              patch.object(processes.os, "killpg") as send,
              patch.object(processes.os, "kill") as direct):
            result = processes.stop_process(self.web, pid, log)
        send.assert_called_once_with(45, signal.SIGTERM)
        direct.assert_not_called()
        self.assertTrue(result["stopped"])
        self.assertFalse(pid.exists())
        self.assertIn("Stopped", log.read_text())

    def test_resources_count_descendants_once_and_exclude_unrelated_processes(self):
        pid = self.root / "web.pid"
        pid.write_text("45")
        snapshot = Mock(returncode=0, stdout=(
            "47 46 1.5 1024 00:02 child\n"
            "46 45 2.5 2048 00:05 listener\n"
            "45 1 12 4096 1-02:00:00 parent\n"
            "70 1 90 4096 00:03 other\n"
        ))
        idle = AppLauncher("Idle", "idle", "", ())
        with (patch.object(resources.subprocess, "run", return_value=snapshot) as ps,
              patch.object(resources, "process_port_pids", return_value=[46])):
            report = resources.advisor_payload(
                [idle, self.app], lambda app, process: pid, lambda slug: {"mode": "protected"}
            )
        ps.assert_called_once()
        self.assertEqual(report["summary"], dict(running=1, protected=1, cpu_percent=16.0, memory_mb=7.0))
        active, inactive = report["items"]
        self.assertEqual(active["pids"], [45, 46, 47])
        self.assertEqual(active["runtime_label"], "1d")
        self.assertEqual(active["pressure_level"], "medium")
        self.assertFalse(inactive["running"])
