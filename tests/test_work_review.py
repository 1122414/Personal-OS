"""Local workflow experiments with controlled responses, never used as production scores."""

import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from server.runtime import RUNTIMES
from server.store import Store
from server.work_review import indicators, review_report, trial_reason
from test_missions import LocalRuntime


class WorkReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.source = root / "source"
        self.source.mkdir()
        self.writer, self.peer = LocalRuntime("writer"), LocalRuntime("peer")
        registry = patch.dict(RUNTIMES, {r.id: r for r in (self.writer, self.peer)})
        registry.start()
        self.addCleanup(registry.stop)
        self.store = Store(root / "data" / "db.sqlite3")
        self.addCleanup(self.store.close)
        self.project = self.store.action("create_project", {"name": "试验", "workspace_path": str(self.source)})["id"]

    def wait(self, item):
        for _ in range(300):
            if item["id"] not in self.store._workers:
                return self.store.get("mission", item["id"])
            time.sleep(0.03)
        self.fail("test execution did not finish")

    def action(self, name, item, **data):
        return self.store.action(name, {"id": item["id"], "version": item["version"], "confirmed": True, **data})

    def baseline(self, **extra):
        item = self.wait(self.store.action("create_mission", {
            "request_id": "base-001", "project_id": self.project, "goal": "访客入口", "runtime": self.writer.id,
            "mode": "pair", "peer_runtime": self.peer.id, "remember_routes": True,
            "checks": [{"path": "page.txt", "op": "contains", "value": "rendered"}], **extra}))
        self.assertEqual(item["status"], "Ready", item["note"])
        return self.action("accept_mission", item, digest=item["evidence"]["digest"])

    def profile(self):
        return self.store.get("project", self.project).get("dispatch_profile")

    def test_standalone_comparison_cannot_adopt_a_project_profile(self):
        parent = self.baseline(standalone=True, project_id=None, remember_routes=False)
        trial = self.wait(self.action("try_simple_route", parent))
        self.assertEqual((trial["status"], trial["project_id"], trial["source"]), ("Ready", None, None))
        checked = self.action("accept_mission", trial, digest=trial["evidence"]["digest"])
        with self.assertRaises(ValueError):
            self.action("adopt_trial", checked)
        self.assertIsNone(self.profile())
        self.assertEqual(len(self.store.all("project")), 1)

    def test_trial_has_separate_candidate_and_adoption_requires_verified_deliveries_and_rollback(self):
        self.writer.model_flag, self.writer.efforts = "--model", ("low", "high")
        parent = self.baseline(model="writer", effort="high")
        old = self.profile()
        self.assertEqual(self.store.state()["work_review"]["suggestions"][0]["id"], parent["id"])
        with self.assertRaises(ValueError):
            self.action("try_simple_route", parent, confirmed=False)
        attempt = self.action("try_simple_route", parent)
        self.assertEqual(self.action("try_simple_route", parent)["id"], attempt["id"])
        candidate = self.wait(attempt)
        self.assertEqual(candidate["status"], "Ready")
        self.assertNotEqual(parent["work_path"], candidate["work_path"])
        self.assertEqual(candidate["checks"], parent["checks"])
        self.assertEqual(self.writer.choices, [("writer", "high")] * 3)
        self.assertEqual((parent["calls"], candidate["calls"]), (3, 1))
        self.assertEqual(self.profile(), old)
        with self.assertRaises(ValueError):
            self.action("adopt_trial", candidate)
        with self.assertRaises(ValueError):
            self.action("continue_mission", candidate, request_id="bad-retry", text="试着修一下")
        accepted = self.action("accept_mission", candidate, digest=candidate["evidence"]["digest"])
        self.assertEqual(self.profile(), old)
        with self.assertRaises(ValueError):
            self.action("adopt_trial", accepted, confirmed=False)
        self.action("adopt_trial", accepted)
        self.assertEqual(self.profile()["selection"]["mode"], "single")
        self.assertEqual(self.profile()["selection"]["effort"], "high")
        self.assertEqual(self.store.get("mission", parent["id"]), parent)
        report = self.store.state()["work_review"]
        self.assertEqual((report["total"], report["accepted"], len(report["trials"])), (1, 1, 1))
        self.assertFalse(report["suggestions"])
        with self.assertRaises(ValueError):
            self.store.action("undo_trial", {"id": self.project, "version": old["version"]})
        self.store.action("undo_trial", {"id": self.project, "version": self.profile()["version"]})
        self.assertEqual(self.profile(), old)
        Path(candidate["work_path"], "page.txt").write_text("different")
        with self.assertRaisesRegex(ValueError, "已变化"):
            self.action("adopt_trial", accepted)

    def test_fast_but_wrong_candidate_cannot_retry_or_replace_check(self):
        parent = self.baseline()
        old = self.profile()
        self.writer.scenario = "never"
        trial = self.wait(self.action("try_simple_route", parent))
        self.assertEqual((trial["status"], trial["calls"], trial["repairs"]), ("Blocked", 1, 0))
        self.assertEqual(trial["evidence"]["verdict"], "fail")
        with self.assertRaises(ValueError):
            self.action("adopt_trial", trial)
        self.assertEqual(self.profile(), old)

    def test_changed_source_or_requirements_stop_comparison_before_inference(self):
        parent = self.baseline()
        self.store.action("create_decision", {"project_id": self.project, "title": "额外要求", "content": "使用红色"})
        with self.assertRaisesRegex(ValueError, "约定"):
            self.action("try_simple_route", parent)
        self.assertEqual(len(self.writer.invocations), 2)

    def test_different_clean_commit_stops_trial_before_inference(self):
        def git(*args):
            subprocess.run(["git", "-C", str(self.source), "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
                            "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)

        git("init", "-q")
        path = self.source / "base.md"
        path.write_text("first")
        git("add", "base.md")
        git("commit", "-qm", "初始内容")
        parent = self.baseline()
        path.write_text("second")
        git("commit", "-qam", "更新源内容")
        attempt = self.wait(self.action("try_simple_route", parent))
        self.assertEqual((attempt["status"], attempt["calls"]), ("Blocked", 0))
        self.assertIn("来源基线已变化", attempt["note"])
        self.assertEqual(len(self.writer.invocations), 2)
        self.assertEqual(Path(parent["work_path"], "base.md").read_text(), "first")
        self.assertEqual(path.read_text(), "second")

    def test_no_trial_when_independent_review_or_counterexample_was_necessary(self):
        self.peer.scenario = "review"
        parent = self.baseline(mode="review")
        self.assertFalse(trial_reason(parent))
        for change in ({"strategy": "single", "mode": "auto", "repairs": 1},
                       {"strategy": "pair", "mode": "pair", "peer_assignment": "另写一份交付"},
                       {"strategy": "pair", "mode": "pair", "revision": 2},
                       {"strategy": "pair", "mode": "pair", "checks": []}):
            self.assertFalse(trial_reason({**parent, **change}))
        with self.assertRaises(ValueError):
            self.action("try_simple_route", parent)

    def test_review_detects_local_changes_and_week_without_claiming_improvement(self):
        agents = [{"remote": False, "stamp": "one", "id": "test"}]
        settings = {"review_catalogs": {"test": {"stamp": "one", "models": ["a"]}}}
        settings["work_review"] = {"date": "2026-12-01", "signals": indicators(agents, settings)}
        self.assertFalse(review_report([], agents, settings, "2026-12-07")["due"])
        self.assertTrue(review_report([], agents, settings, "2026-12-08")["due"])
        settings["review_catalogs"]["test"]["models"] = ["a", "b"]
        change = review_report([], agents, settings, "2026-12-02")
        self.assertTrue(change["due"])
        self.assertEqual(change["changes"][0]["added"], ["b"])
        self.assertFalse(change["suggestions"])
        agents[0]["stamp"] = "two"
        self.assertIn("命令", review_report([], agents, settings, "2026-12-02")["changes"][0]["reason"])

    def test_first_binary_is_a_change_even_if_acknowledged_list_was_empty(self):
        settings = {"work_review": {"signals": {}, "date": "2026-12-01"}}
        agents = [{"id": "codex", "remote": False, "stamp": "cli"}]
        settings["work_watch"] = {"first": indicators(agents, settings)}
        report = review_report([], agents, settings, "2026-12-02")
        self.assertTrue(report["due"])
        self.assertEqual(report["changes"], [{"runtime": "codex", "reason": "新发现命令", "added": []}])

    def test_model_catalog_is_explicit_and_rejects_empty_or_unknown_results(self):
        with patch.object(self.store, "agent_models", return_value={"models": [{"id": "v2"}, {"id": "-x"}]}) as lookup:
            report = self.store.state()["work_review"]
            lookup.assert_not_called()
            self.store.action("acknowledge_work_review", {"signature": report["signature"]})
            saved = self.store.action("inspect_model_list", {"runtime": self.writer.id})
            self.assertEqual(saved["models"], ["v2"])
            lookup.return_value = {"models": []}
            with self.assertRaises(ValueError):
                self.store.action("inspect_model_list", {"runtime": self.writer.id})
            with self.assertRaises(ValueError):
                self.store.action("acknowledge_work_review", {"signature": report["signature"]})
            self.assertEqual(self.store._settings()["review_catalogs"][self.writer.id], saved)
        self.assertFalse(self.store.all("agent_run"))

    def test_local_observation_without_cli_detects_first_change_and_week(self):
        from server.app import WorkspaceServer
        from server.workflow_audit import used_trials
        backend = self.store
        settings = backend._settings()
        service = WorkspaceServer(("127.0.0.1", 0), None, bind_and_activate=False)
        self.addCleanup(service.server_close)
        service.store = backend
        agent = RUNTIMES["codex"]
        catalog = {"models": [{"id": "old"}]}
        with patch.object(agent, "command_path", return_value=self.writer.binary), \
                patch("server.work_review.command_stamp", return_value="file1") as info, \
                patch("server.work_review.discover_models", return_value=catalog), \
                patch("server.work_review.local_day", return_value="2026-12-01") as day, \
                patch.object(backend, "agent_models", side_effect=AssertionError("network discovery")):
            with patch.object(backend, "action", wraps=backend.action) as action:
                service.service_actions()
                service.service_actions()
                action.assert_called_once_with("review_locally", {})
            self.assertFalse(backend.action("review_locally", {})["updated"])
            first = backend.current_work_review()
            self.assertEqual(len(first["scans"]), 1)
            day.return_value = "2026-12-08"
            backend.action("review_locally", {})
            self.assertEqual(len(backend.current_work_review()["scans"]), 2)
            info.return_value = "file2"
            catalog["models"].append({"id": "new"})
            backend.action("review_locally", {})
            rows = backend.current_work_review()
            self.assertIn("new", next(x for x in rows["changes"] if x["runtime"] == "codex")["added"])
            self.assertEqual(len(rows["scans"]), 3)
            self.assertFalse(backend.all("agent_run"))
            self.assertEqual(backend._settings().get("model_defaults"), settings.get("model_defaults"))
        samples = [{"trial": {"parent": str(i)}, "calls": i % 2, "created_at": "2026-12-07T14:00:00"} for i in range(6)]
        self.assertEqual(used_trials(samples, "2026-12-12"), 6)
        self.assertEqual(used_trials(samples, "2026-12-14"), 0)

    def test_model_trial_changes_only_selected_model_and_requires_evidence(self):
        self.writer.model_flag = "-m"
        self.writer.efforts = ("high",)
        parent = self.baseline(mode="single", model="old", effort="high")
        with patch.object(self.store, "agent_models", return_value={"models": [{"id": "old"}, {"id": "new"}]}):
            self.store.action("inspect_model_list", {"runtime": self.writer.id})
        overview = self.store.current_work_review()
        self.assertEqual(overview["variants"], [{"id": parent["id"], "models": ["new"]}])
        for candidate in ["old", "unspecified"]:
            with self.assertRaises(ValueError):
                self.action("try_alternate_model", parent, model=candidate)
        item = self.wait(self.action("try_alternate_model", parent, model="new"))
        self.assertEqual(item["status"], "Ready", item["note"])
        self.assertEqual(item["checks"], parent["checks"])
        self.assertEqual(self.writer.choices, [("old", "high"), ("new", "high")])
        self.assertEqual(self.store.current_work_review()["metrics"]["trials"]["unknown"], 1)
        accepted = self.action("accept_mission", item, digest=item["evidence"]["digest"])
        paired = self.store.current_work_review()["metrics"]["trials"]
        self.assertEqual((paired["accepted"], paired["calls_before"], paired["calls_after"]), (1, 1, 1))
        self.action("adopt_trial", accepted)
        self.assertEqual(self.profile()["selection"]["model"], "new")
        self.assertEqual(self.store.current_work_review()["trial_remaining"], 5)
        self.store.put("mission", {**accepted, "checks": []})
        self.assertEqual(self.store.current_work_review()["metrics"]["trials"]["mismatch"], 1)

    def test_opted_in_regression_recovers_only_its_own_profile(self):
        parent = self.baseline()
        old = self.profile()
        trial = self.wait(self.action("try_simple_route", parent))
        accepted = self.action("accept_mission", trial, digest=trial["evidence"]["digest"])
        self.action("adopt_trial", accepted, revert_on_failure=True)
        current = self.profile()
        self.writer.scenario = "never"
        item = self.wait(self.store.action("create_mission", {
            "request_id": "observed-decline-1", "project_id": self.project, "goal": "再次输出页面",
            "profile_version": current["version"], "checks": parent["checks"]}))
        self.assertEqual(item["status"], "Blocked", item["note"])
        self.assertEqual(self.profile(), old)
        self.assertIn("WorkTrialRolledBack", [e["type"] for e in self.store.events()])
        self.action("adopt_trial", accepted, revert_on_failure=True)
        newer = self.profile()
        self.store.guard_adopted_route(item)
        self.assertEqual(self.profile(), newer)
        self.assertNotEqual(current["version"], newer["version"])
