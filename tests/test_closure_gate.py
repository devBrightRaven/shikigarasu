import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "codex" / "skills" / "shikigarasu" / "scripts" / "closure_gate.py"
SPEC = importlib.util.spec_from_file_location("closure_gate", SCRIPT)
GATE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(GATE)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ClosureFixture:
    def __init__(self, root: Path):
        self.root = root
        self.spec = root / "spec.md"
        self.spec.write_text("# frozen specification\n\nRequirement A and B.\n", encoding="utf-8")
        member = root / "src" / "main.py"
        member.parent.mkdir(parents=True)
        member.write_text("print('reviewed')\n", encoding="utf-8")
        self.member = member

        evidence = root / "evidence" / "slices"
        evidence.mkdir(parents=True)
        self.write_json(root / "evidence" / "REQ-A.json", self.requirement("REQ-A"))
        self.write_json(root / "evidence" / "REQ-B.json", self.requirement("REQ-B"))
        self.write_json(root / "evidence" / "slices" / "slice-a-red.json", self.receipt(
            "slice-a", "RED", exit_code=1, failures=1, observed=["FAIL expected"]
        ))
        self.write_json(root / "evidence" / "slices" / "slice-a-green.json", self.receipt(
            "slice-a", "GREEN", observed=["PASS"]
        ))
        self.write_json(root / "evidence" / "integration.json", self.checks("integration"))

        artifact_descriptor = root / "artifact.json"
        self.write_json(artifact_descriptor, {"files": {"src/main.py": digest(member)}})
        self.artifact_descriptor = artifact_descriptor

        artifact_sha = digest(artifact_descriptor)
        self.write_json(root / "evidence" / "reviewer-a.json", self.review(
            "reviewer-a", artifact_sha
        ))
        self.write_json(root / "evidence" / "reviewer-b.json", self.review(
            "reviewer-b", artifact_sha
        ))

        self.manifest = {
            "schema_version": "sdd-closure/v1",
            "contract": {
                "requirement_ids": ["REQ-A", "REQ-B"],
                "spec": {"path": "spec.md", "sha256": digest(self.spec)},
                "artifact": {
                    "path": "artifact.json",
                    "sha256": artifact_sha,
                    "files": {"src/main.py": digest(member)},
                },
            },
            "evidence": {
                "requirements": {
                    "REQ-A": {"path": "evidence/REQ-A.json"},
                    "REQ-B": {"path": "evidence/REQ-B.json"},
                },
                "slices": [
                    {
                        "id": "slice-a",
                        "requirement_ids": ["REQ-A", "REQ-B"],
                        "receipts": [
                            {"path": "evidence/slices/slice-a-red.json"},
                            {"path": "evidence/slices/slice-a-green.json"},
                        ],
                    }
                ],
                "integration": {"path": "evidence/integration.json"},
            },
            "producers": ["producer-1"],
            "reviewers": [
                {"id": "reviewer-a", "path": "evidence/reviewer-a.json"},
                {"id": "reviewer-b", "path": "evidence/reviewer-b.json"},
            ],
            "findings": [],
            "collective_fix_rounds": 1,
        }

    @staticmethod
    def write_json(path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def checks(description: str) -> dict:
        return {
            "checks": [
                {
                    "command": f"run {description}",
                    "exit_code": 0,
                    "failures": 0,
                    "observed": ["PASS"],
                }
            ]
        }

    @staticmethod
    def requirement(requirement_id: str) -> dict:
        value = ClosureFixture.checks(f"requirement {requirement_id}")
        value["requirement_id"] = requirement_id
        return value

    @staticmethod
    def receipt(
        slice_id: str,
        phase: str,
        exit_code: int = 0,
        failures: int = 0,
        observed: list[str] | None = None,
    ) -> dict:
        observed = observed or ["PASS"]
        return {
            "slice_id": slice_id,
            "phase": phase,
            "checks": [
                {
                    "command": f"run {slice_id}",
                    "exit_code": exit_code,
                    "failures": failures,
                    "observed": observed,
                }
            ],
        }

    @staticmethod
    def review(reviewer_id: str, artifact_sha: str) -> dict:
        value = ClosureFixture.checks(f"review {reviewer_id}")
        value.update({
            "reviewer_id": reviewer_id,
            "independent": True,
            "verdict": "pass",
            "artifact_sha256": artifact_sha,
        })
        return value

    def save_manifest(self, name: str = "manifest.json") -> Path:
        path = self.root / name
        self.write_json(path, self.manifest)
        return path

    def save_review_baseline(self, policy: dict, name: str = "review-baseline.json") -> Path:
        path = self.root / name
        self.write_json(path, policy)
        return path


class ConvergenceTests(unittest.TestCase):
    """One pinned checkpoint, rechecked on the final artifact."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        f = self.f = ClosureFixture(Path(temp.name))
        self.m = f.manifest
        policy = dict(tier=2, count=2, reason="launch safety", frozen=True, high_risk=True)
        self.baseline = f.save_review_baseline(policy)
        self.red = f.root / "race-red.json"
        f.write_json(self.red, f.receipt("race", "RED", 1, 1, ["two launches"]))
        self.plan = dict(
            progress="slice-a", counterexample={"path": self.red.name, "sha256": digest(self.red)},
            cause="second listing hid an active owner", tried="check owner before listing",
            next_change="use one listing for both checks", in_scope=True, retry_allowed=True,
            regression=False, budget=dict(unit="seconds", remaining=120, needed=90))
        self.m.update(ticket_id="work-1", review_policy=policy, collective_fix_rounds=2,
                      findings=[dict(id="slice-a", severity="Important", status="resolved"),
                                dict(id="race", severity="Important", status="open")],
                      convergence=self.plan)
        for ref in self.m["evidence"]["slices"][0]["receipts"]:
            ref["sha256"] = digest(f.root / ref["path"])
        self.prior = f.save_manifest("second.json")
        self.pin = digest(self.prior)
        self.saved = f.root / "coordinator" / "second-result.json"

    def evaluate(self, pin=None):
        argv = [sys.executable, str(SCRIPT), str(self.f.save_manifest()),
                "--review-baseline", str(self.baseline)]
        if pin:
            argv.extend(["--round-two-digest", pin])
        if self.saved.exists():
            argv.extend(["--round-two-result", str(self.saved)])
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=10)
        self.assertTrue(proc.stdout, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(proc.returncode, result["exit_code"])
        self.assertNotIn("gate.internal", [item["code"] for item in result["reasons"]])
        return result

    def finish_fix(self):
        """Save what the round-two check really said, then apply the third fix over the same paths."""
        f = self.f
        f.write_json(self.saved, self.evaluate(self.pin))
        self.m.pop("convergence")
        self.m["collective_fix_rounds"] = 3
        self.m["findings"][1]["status"] = "resolved"
        evidence = self.m["evidence"]
        evidence["round_two"] = {"path": self.prior.name}
        f.write_json(f.root / "race-green.json", f.receipt("race", "GREEN", observed=["one launch"]))
        evidence["slices"].append(dict(id="race", requirement_ids=["REQ-B"],
                                       receipts=[{"path": self.red.name}, {"path": "race-green.json"}]))
        f.member.write_text("print('fixed')\n", encoding="utf-8")
        artifact = self.m["contract"]["artifact"]
        artifact["files"]["src/main.py"] = digest(f.member)
        f.write_json(f.artifact_descriptor, {"files": artifact["files"]})
        artifact["sha256"] = digest(f.artifact_descriptor)
        for ref in self.m["reviewers"]:
            f.write_json(f.root / ref["path"], f.review(ref["id"], artifact["sha256"]))

    def test_clean_second_needs_no_extra_evidence(self):
        self.m.pop("convergence")
        self.m["findings"] = []
        result = self.evaluate()
        self.assertEqual(result["verdict"], "CLOSABLE")
        self.assertNotIn("convergence", result)

    def test_two_is_a_checkpoint_and_three_needs_new_evidence(self):
        self.assertEqual(self.evaluate().get("convergence", {}).get("action"), "reflect")
        result = self.evaluate(self.pin)
        self.assertEqual((result["verdict"], result["exit_code"]), ("BLOCKED", 2))
        self.assertEqual(result["convergence"]["action"], "continue_once")
        self.assertFalse(result["claims"]["queue_mutated"])
        self.finish_fix()
        self.assertEqual(self.evaluate()["verdict"], "BLOCKED")
        result = self.evaluate(self.pin)
        self.assertEqual(result["verdict"], "CLOSABLE", result["reasons"])
        self.assertEqual(result["convergence"]["action"], "review_ready")
        self.assertEqual(digest(self.prior), self.pin)
        self.m["collective_fix_rounds"] = 4
        self.assertEqual(self.evaluate(self.pin)["verdict"], "BLOCKED")

    def test_no_blind_retries_or_expansion(self):
        for key, value in [
            ("progress", "race"), ("cause", "  "), ("next_change", self.plan["tried"].upper()),
            ("in_scope", False), ("retry_allowed", 1), ("regression", True),
            ("budget", dict(unit="seconds", remaining=20, needed=21)),
            ("budget", dict(unit="seconds", remaining=True, needed=1)),
            ("budget", dict(unit="seconds", remaining=0, needed=0)),
            ("counterexample", {"path": self.red.name, "sha256": "a"*64}),
        ]:
            with self.subTest(key=key, value=value):
                original = self.plan[key]
                self.plan[key] = value
                result = self.evaluate(digest(self.f.save_manifest()))
                self.assertEqual(result["verdict"], "BLOCKED")
                self.assertIn(result["convergence"]["action"], {"diagnose", "stop"})
                self.plan[key] = original

    def test_pinned_final_rejects_swaps_and_downgrade(self):
        self.finish_fix()
        m = self.m
        for owner, key, replacement in [
            (m, "ticket_id", "work-2"), (m, "findings", m["findings"][:1]),
            (m, "reviewers", m["reviewers"][:1]),
            (m["findings"][1], "severity", "Minor"), (m["findings"][1], "status", "open"),
            (m["evidence"], "slices", m["evidence"]["slices"][:1]),
            (m["evidence"], "round_two", {"path": "manifest.json"}),
            (m["review_policy"], "tier", 0), (m, "collective_fix_rounds", 1),
        ]:
            with self.subTest(key=key):
                original = owner[key]
                owner[key] = replacement
                self.assertEqual(self.evaluate(self.pin)["verdict"], "BLOCKED")
                owner[key] = original
        self.assertEqual(self.evaluate("0"*64)["verdict"], "BLOCKED")
        self.f.write_json(self.red, self.f.receipt("race", "RED", 1, 1, ["substituted"]))
        self.assertEqual(self.evaluate(self.pin)["verdict"], "BLOCKED")


    def pinned(self):
        return self.evaluate(digest(self.f.save_manifest()))

    def test_checkpoint_accepts_honest_failures_but_not_broken_evidence(self):
        f = self.f
        review, requirement = f.root / "evidence/reviewer-a.json", f.root / "evidence/REQ-B.json"
        artifact = self.m["contract"]["artifact"]["sha256"]
        f.write_json(review, dict(f.review("reviewer-a", artifact), verdict="block"))
        f.write_json(requirement, dict(f.receipt("x", "RED", 1, 1, ["two launches"]), requirement_id="REQ-B"))
        self.assertEqual(self.pinned()["convergence"]["action"], "continue_once")
        for path, broken in [
            (review, dict(f.review("reviewer-a", artifact), independent=False)),
            (review, f.review("reviewer-a", "0" * 64)),
            (requirement, dict(requirement_id="REQ-B", checks=[])),
            (f.member, {"changed": "after the review"}),
        ]:
            with self.subTest(path=path.name):
                before = path.read_bytes()
                f.write_json(path, broken)
                self.assertEqual(self.pinned()["convergence"]["action"], "diagnose")
                path.write_bytes(before)

    def repin(self):
        self.prior = self.f.save_manifest("second.json")
        self.pin = digest(self.prior)

    def assert_no_third_round(self, code):
        """Neither the round-two check nor a completed final manifest may pass."""
        self.repin()
        second = self.evaluate(self.pin)
        self.assertEqual(second["convergence"], dict(action="diagnose", rounds=2))
        self.assertIn(code, [reason["code"] for reason in second["reasons"]])
        self.finish_fix()
        final = self.evaluate(self.pin)
        self.assertEqual((final["verdict"], final["convergence"]["action"]), ("BLOCKED", "stop"))
        self.assertIn("round_two.result", [reason["code"] for reason in final["reasons"]])

    def test_late_reviewer_cannot_repair_the_checkpoint(self):
        late = self.m["reviewers"].pop()
        self.repin()
        self.assertEqual(self.evaluate(self.pin)["convergence"]["action"], "diagnose")
        self.m["reviewers"].append(late)
        self.finish_fix()  # evaluates a manifest that is no longer the pinned one
        codes = [reason["code"] for reason in self.evaluate(self.pin)["reasons"]]
        self.assertEqual(codes, ["round_two.result", "fix_rounds"])

    def test_reviewer_without_a_usable_verdict_gives_no_third_round(self):
        for index, change in enumerate((dict(independent=False), dict(verdict="not-evaluated"), dict(verdict=None),
                                        dict(checks=[dict(command="r", exit_code=1, failures=1, observed=["x"])]))):
            with self.subTest(change=change):
                if index:
                    self.setUp()
                path = self.f.root / "evidence/reviewer-a.json"
                self.f.write_json(path, {**json.loads(path.read_bytes()), **change})
                self.assert_no_third_round("reviewer-1.checks" if "checks" in change else "reviewer-1.independent")

    def test_a_command_without_a_result_is_not_a_failure(self):
        cases = ((127, 0), (1, 0), (124, 0), (127, 1), (124, 1), (125, 1),
                 (-9, 1), (137, 1), (143, 1), (9009, 1))
        for exit_code, failures in cases:
            for target in ("counterexample", "progress", "requirement", "integration", "reviewer"):
                with self.subTest(target=target, exit_code=exit_code, failures=failures):
                    self.setUp()
                    f, slices = self.f, self.m["evidence"]["slices"]
                    if target in ("integration", "reviewer"):
                        name = "integration" if target == "integration" else "reviewer-a"
                        path = f.root / "evidence" / (name + ".json")
                        receipt = json.loads(path.read_bytes())
                        receipt["checks"][0].update(exit_code=exit_code, failures=failures)
                        if target == "reviewer":
                            receipt["verdict"] = "block"
                        f.write_json(path, receipt)
                        code = "integration.checks" if target == "integration" else "reviewer-1.checks"
                    elif target == "requirement":
                        red = f.receipt("x", "RED", exit_code, failures, ["no result"])
                        f.write_json(f.root / "evidence/REQ-B.json", dict(red, requirement_id="REQ-B"))
                        code = "requirement.REQ-B.checks"
                    elif target == "progress":
                        reference = slices[0]["receipts"][0]
                        f.write_json(f.root / reference["path"], f.receipt("slice-a", "RED", exit_code, failures, ["no result"]))
                        reference["sha256"] = digest(f.root / reference["path"])
                        code = "convergence.progress.result"
                    else:
                        f.write_json(self.red, f.receipt("race", "RED", exit_code, failures, ["no result"]))
                        self.plan["counterexample"]["sha256"] = digest(self.red)
                        code = "convergence.counterexample.result"
                    self.assert_no_third_round(code)

    def test_interrupted_check_cannot_hide_behind_an_ordinary_failure(self):
        for interruption in (dict(timed_out=True), dict(status="timed_out"), dict(terminal=False)):
            with self.subTest(interruption=interruption):
                self.setUp()
                evidence = json.loads(self.red.read_bytes())
                check = evidence["checks"][0]
                evidence["checks"].append({**check, **interruption})
                self.f.write_json(self.red, evidence)
                self.plan["counterexample"]["sha256"] = digest(self.red)
                self.assert_no_third_round("convergence.counterexample.checks")

    def test_zero_counts_do_not_complete_an_unfinished_run(self):
        for final in (False, True):
            for name, nested, marker in (
                ("green", False, dict(timed_out=True)),
                ("reviewer-a", True, dict(terminal=False)),
                ("REQ-B", False, dict(status="running")),
                ("integration", True, dict(status="uncertain")),
                ("green", True, dict(status="started")),
                ("integration", False, dict(status="failed")),
            ):
                with self.subTest(final=final, name=name, marker=marker):
                    self.setUp()
                    if final:
                        self.finish_fix()
                    green = self.m["evidence"]["slices"][-1]["receipts"][1]
                    path = self.f.root / (green["path"] if name == "green" else f"evidence/{name}.json")
                    data = json.loads(path.read_bytes())
                    (data["checks"][0] if nested else data).update(marker)
                    self.f.write_json(path, data)
                    if not final:
                        if name == "green":
                            green["sha256"] = digest(path)
                        self.repin()
                    result = self.evaluate(self.pin)
                    self.assertEqual(result["verdict"], "BLOCKED")
                    self.assertEqual(result["convergence"]["action"], "stop" if final else "diagnose")
                    self.assertTrue(any(r["code"].endswith(".checks") for r in result["reasons"]))

    def test_completed_runner_status_agrees_with_the_counts(self):
        green = self.m["evidence"]["slices"][0]["receipts"][1]
        for path, ref, status in ((self.red, self.plan["counterexample"], "failed"),
                                  (self.f.root / green["path"], green, "passed")):
            data = json.loads(path.read_bytes())
            data.update(terminal=True, timed_out=False, status=status)
            data["checks"][0]["status"] = status
            self.f.write_json(path, data)
            ref["sha256"] = digest(path)
        self.repin()
        self.assertEqual(self.evaluate(self.pin)["convergence"]["action"], "continue_once")
        self.finish_fix()
        self.assertEqual(self.evaluate(self.pin)["verdict"], "CLOSABLE")

    def test_saved_result_must_be_the_decision_for_this_manifest(self):
        self.finish_fix()
        good = json.loads(self.saved.read_bytes())
        self.assertEqual(self.evaluate(self.pin)["verdict"], "CLOSABLE")
        decision = good["convergence"]
        for bad in ({}, dict(good, verdict="CLOSABLE"), dict(good, convergence=None),
                    dict(good, convergence=dict(decision, action="diagnose")),
                    dict(good, convergence=dict(decision, manifest_sha256="0" * 64))):
            with self.subTest(bad=bad.get("convergence")):
                self.f.write_json(self.saved, bad)
                self.assertEqual(self.evaluate(self.pin)["verdict"], "BLOCKED")
        self.saved.unlink()
        self.assertEqual(self.evaluate(self.pin)["verdict"], "BLOCKED")

    def finish_with(self, files, descriptor=None):
        artifact = self.m["contract"]["artifact"]
        artifact["files"] = files
        self.f.artifact_descriptor.write_text(json.dumps(descriptor or {"files": files}), encoding="utf-8")
        artifact["sha256"] = digest(self.f.artifact_descriptor)
        for ref in self.m["reviewers"]:
            self.f.write_json(self.f.root / ref["path"], self.f.review(ref["id"], artifact["sha256"]))
        result = self.evaluate(self.pin)
        return result["verdict"], [reason["code"] for reason in result["reasons"]]

    def test_third_fix_changes_a_reviewed_file_not_its_description(self):
        f = self.f
        old, other, extra = f.member.read_text(encoding="utf-8"), f.root / "src/other.py", f.root / "src/extra.py"
        other.write_text("other\n", encoding="utf-8")
        before = {"src/main.py": digest(f.member), "src/other.py": digest(other)}
        f.write_json(f.artifact_descriptor, {"files": before})
        self.m["contract"]["artifact"].update(files=dict(before), sha256=digest(f.artifact_descriptor))
        for ref in self.m["reviewers"]:
            f.write_json(f.root / ref["path"], f.review(ref["id"], digest(f.artifact_descriptor)))
        self.repin()
        self.finish_fix()
        f.member.write_text(old, encoding="utf-8")
        extra.write_text("extra\n", encoding="utf-8")
        main, rest = before["src/main.py"], before["src/other.py"]
        blocked = ("BLOCKED", ["round_two.artifact", "fix_rounds"])
        for label, files, descriptor in [
            ("layout", before, None),
            ("description", before, {"files": before, "note": "third fix"}),
            ("order", dict(reversed(before.items())), None),
            ("spelling", {"./src/main.py": main, "src/../src/other.py": rest}, None),
            ("digest case", {name: value.upper() for name, value in before.items()}, None),
            ("listed one more", {**before, "src/extra.py": digest(extra)}, None),
            ("listed one less", {"src/main.py": main}, None),
        ]:
            with self.subTest(label=label):
                self.assertEqual(self.finish_with(files, descriptor), blocked)
        moved = f.root / "src/moved.py"
        other.rename(moved)
        self.assertEqual(self.finish_with({"src/main.py": main, "src/moved.py": rest}), blocked)
        self.assertEqual(self.finish_with({"src/main.py": main}), ("CLOSABLE", []), "a reviewed file was deleted")
        moved.rename(other)
        f.member.write_text("print('fixed')\n", encoding="utf-8")
        self.assertEqual(self.finish_with({"src/main.py": digest(f.member)})[0], "BLOCKED", "other.py left the inventory")
        self.assertEqual(self.finish_with({**before, "src/main.py": digest(f.member)}), ("CLOSABLE", []))

    def test_checkpoint_needs_one_blocker_bound_receipts_and_a_review_policy(self):
        m, findings = self.m, self.m["findings"]
        findings.append(dict(id="other", severity="Critical", status="open"))
        self.assertEqual(self.pinned()["convergence"]["action"], "stop")
        findings.pop()
        reference = m["evidence"]["slices"][0]["receipts"][1]
        kept = reference.pop("sha256")
        self.assertEqual(self.pinned()["convergence"]["action"], "diagnose")
        reference["sha256"] = kept
        self.assertEqual(self.evaluate("0" * 64)["convergence"]["action"], "stop")
        # A manifest without a frozen policy keeps the previous two-round limit.
        policy = m.pop("review_policy")
        result = self.pinned()
        self.assertEqual(result["verdict"], "BLOCKED")
        self.assertNotIn("convergence", result)
        # Nobody would review the third fix.
        m["review_policy"], m["reviewers"] = dict(policy, tier=0, count=0, high_risk=False), []
        self.f.write_json(self.baseline, m["review_policy"])
        self.assertEqual(self.pinned()["convergence"]["action"], "stop")

    def test_final_is_bound_to_the_ticket_history_and_counterexample(self):
        self.finish_fix()
        m, f = self.m, self.f
        artifact, added = m["contract"]["artifact"], m["evidence"]["slices"][1]
        green = f.root / "race-green.json"
        self.assertEqual(self.evaluate(self.pin)["verdict"], "CLOSABLE")
        cases = [
            (m, "producers", ["someone-else"], "round_two.producers"),
            (m, "findings", m["findings"] + [dict(id="late", severity="Important", status="resolved")], "round_two.findings"),
            (m["contract"], "requirement_ids", ["REQ-B", "REQ-A"], "round_two.contract"),
            (artifact, "files", json.loads(self.prior.read_bytes())["contract"]["artifact"]["files"], "round_two.artifact"),
            (added, "id", "another", "round_two.counterexample"),
            (added, "receipts", m["evidence"]["slices"][0]["receipts"], "round_two.counterexample"),
        ]
        for owner, key, replacement, code in cases:
            with self.subTest(code=code, key=key):
                original = owner[key]
                owner[key] = replacement
                result = self.evaluate(self.pin)
                self.assertIn(code, [reason["code"] for reason in result["reasons"]])
                self.assertEqual(result["convergence"]["action"], "stop")
                owner[key] = original
        easier = f.receipt("race", "GREEN", observed=["one launch"])
        easier["checks"][0]["command"] = "run something easier"
        f.write_json(green, easier)
        codes = [reason["code"] for reason in self.evaluate(self.pin)["reasons"]]
        self.assertEqual(codes, ["round_two.counterexample", "fix_rounds"])
        f.write_json(green, f.receipt("race", "RED", 1, 1, ["two launches"]))
        self.assertEqual(self.evaluate(self.pin)["verdict"], "BLOCKED")

    def test_tracked_task_labels_pass_through_unchanged_or_not_at_all(self):
        task = dict(task_id="trial-1", scope_id="fixture", observation_id="obs_e3a4b5e62326d95a")
        self.m["tracked_task"] = dict(task)
        self.prior = self.f.save_manifest("second.json")
        self.pin = digest(self.prior)
        self.assertEqual(self.pinned()["convergence"],
                         dict(action="continue_once", rounds=2, manifest_sha256=self.pin, task=task))
        self.finish_fix()
        self.assertEqual(self.evaluate(self.pin)["convergence"], dict(action="review_ready", rounds=3, task=task))
        for value in (dict(task, task_id="trial-2"), dict(task, note="private"), dict(task, scope_id="/home/x"), None):
            with self.subTest(value=value):
                self.m["tracked_task"] = value
                result = self.evaluate(self.pin)
                self.assertEqual(result["verdict"], "BLOCKED")
                self.assertNotIn("task", result["convergence"])


class ClosureGateTests(unittest.TestCase):
    def fixture(self) -> tuple[tempfile.TemporaryDirectory, ClosureFixture]:
        temp_dir = tempfile.TemporaryDirectory()
        return temp_dir, ClosureFixture(Path(temp_dir.name))

    def run_fixture(self, fixture: ClosureFixture) -> dict:
        return GATE.run(fixture.save_manifest())

    def test_complete_frozen_contract_is_closable(self):
        temp_dir, fixture = self.fixture()
        try:
            result = self.run_fixture(fixture)
            self.assertEqual("CLOSABLE", result["verdict"])
            self.assertEqual(0, result["exit_code"])
            self.assertEqual([], result["reasons"])
        finally:
            temp_dir.cleanup()

    def test_cli_prints_result_and_returns_closable_exit_code(self):
        temp_dir, fixture = self.fixture()
        try:
            manifest = fixture.save_manifest()
            completed = subprocess.run(
                [sys.executable, str(SCRIPT), str(manifest)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, completed.returncode)
            self.assertEqual("CLOSABLE", json.loads(completed.stdout)["verdict"])
        finally:
            temp_dir.cleanup()

    def test_missing_requirement_evidence_blocks(self):
        temp_dir, fixture = self.fixture()
        try:
            del fixture.manifest["evidence"]["requirements"]["REQ-B"]
            result = self.run_fixture(fixture)
            self.assertEqual("BLOCKED", result["verdict"])
            self.assertEqual(2, result["exit_code"])
            self.assertTrue(any(reason["code"].startswith("requirement.REQ-B") for reason in result["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_requirement_ids_must_be_unique_and_evidence_keys_must_match(self):
        temp_dir, fixture = self.fixture()
        try:
            fixture.manifest["contract"]["requirement_ids"] = ["REQ-A", "REQ-A"]
            result = self.run_fixture(fixture)
            self.assertEqual("BLOCKED", result["verdict"])
            self.assertTrue(any(reason["code"] == "contract.requirement_ids" for reason in result["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_spec_digest_mismatch_blocks(self):
        temp_dir, fixture = self.fixture()
        try:
            fixture.manifest["contract"]["spec"]["sha256"] = "0" * 64
            result = self.run_fixture(fixture)
            self.assertTrue(any(reason["code"] == "contract.spec.hash" for reason in result["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_artifact_inventory_must_match_descriptor(self):
        temp_dir, fixture = self.fixture()
        try:
            fixture.manifest["contract"]["artifact"]["files"]["src/extra.py"] = "0" * 64
            result = self.run_fixture(fixture)
            self.assertTrue(any(reason["code"] == "artifact.inventory" for reason in result["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_artifact_member_hash_mismatch_blocks(self):
        temp_dir, fixture = self.fixture()
        try:
            fixture.member.write_text("tampered\n", encoding="utf-8")
            result = self.run_fixture(fixture)
            self.assertTrue(any(reason["code"] == "artifact.member.hash" for reason in result["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_requirement_receipt_label_and_exit_code_are_checked(self):
        temp_dir, fixture = self.fixture()
        try:
            path = fixture.root / "evidence" / "REQ-A.json"
            value = json.loads(path.read_text(encoding="utf-8"))
            value["requirement_id"] = "REQ-B"
            value["checks"][0]["exit_code"] = 1
            fixture.write_json(path, value)
            result = self.run_fixture(fixture)
            codes = {reason["code"] for reason in result["reasons"]}
            self.assertIn("requirement.REQ-A.identity", codes)
            self.assertIn("requirement.REQ-A.checks", codes)
        finally:
            temp_dir.cleanup()

    def test_red_green_receipts_are_ordered_and_have_expected_outcomes(self):
        temp_dir, fixture = self.fixture()
        try:
            fixture.manifest["evidence"]["slices"][0]["receipts"].reverse()
            result = self.run_fixture(fixture)
            self.assertTrue(any(reason["code"] == "slice.slice-a.order" for reason in result["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_slice_requirement_mapping_must_cover_frozen_ids_and_reject_unknown_ids(self):
        temp_dir, fixture = self.fixture()
        try:
            fixture.manifest["evidence"]["slices"][0]["requirement_ids"] = ["REQ-A"]
            result = self.run_fixture(fixture)
            self.assertTrue(any(reason["code"] == "evidence.slices.coverage" for reason in result["reasons"]))

            fixture.manifest["evidence"]["slices"][0]["requirement_ids"] = ["REQ-A", "REQ-B", "REQ-UNKNOWN"]
            result = self.run_fixture(fixture)
            self.assertTrue(any(reason["code"] == "slice.slice-a.requirements" for reason in result["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_boolean_exit_codes_and_failures_are_not_integers(self):
        temp_dir, fixture = self.fixture()
        try:
            path = fixture.root / "evidence" / "integration.json"
            value = json.loads(path.read_text(encoding="utf-8"))
            value["checks"][0]["exit_code"] = False
            value["checks"][0]["failures"] = True
            fixture.write_json(path, value)
            result = self.run_fixture(fixture)
            self.assertTrue(any(reason["code"] == "integration.checks" for reason in result["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_observed_output_must_contain_nonempty_strings(self):
        temp_dir, fixture = self.fixture()
        try:
            path = fixture.root / "evidence" / "integration.json"
            value = json.loads(path.read_text(encoding="utf-8"))
            value["checks"][0]["observed"] = [None]
            fixture.write_json(path, value)
            result = self.run_fixture(fixture)
            self.assertTrue(any(reason["code"] == "integration.checks" for reason in result["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_integration_must_exit_zero(self):
        temp_dir, fixture = self.fixture()
        try:
            path = fixture.root / "evidence" / "integration.json"
            value = json.loads(path.read_text(encoding="utf-8"))
            value["checks"][0]["exit_code"] = 1
            value["checks"][0]["failures"] = 1
            fixture.write_json(path, value)
            result = self.run_fixture(fixture)
            self.assertTrue(any(reason["code"] == "integration.checks" for reason in result["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_reviewers_must_be_two_distinct_nonproducers_on_same_artifact(self):
        temp_dir, fixture = self.fixture()
        try:
            fixture.manifest["reviewers"][0]["id"] = "producer-1"
            fixture.manifest["reviewers"][1]["id"] = "producer-1"
            reviewer_a = fixture.root / "evidence" / "reviewer-a.json"
            value = json.loads(reviewer_a.read_text(encoding="utf-8"))
            value["reviewer_id"] = "producer-1"
            fixture.write_json(reviewer_a, value)
            reviewer = fixture.root / "evidence" / "reviewer-b.json"
            value = json.loads(reviewer.read_text(encoding="utf-8"))
            value["reviewer_id"] = "producer-1"
            value["artifact_sha256"] = "0" * 64
            fixture.write_json(reviewer, value)
            result = self.run_fixture(fixture)
            codes = {reason["code"] for reason in result["reasons"]}
            self.assertIn("reviewers.distinct", codes)
            self.assertIn("reviewers.nonproducer", codes)
            self.assertIn("reviewer-2.artifact", codes)
        finally:
            temp_dir.cleanup()

    def test_producers_must_be_nonempty_and_unique(self):
        temp_dir, fixture = self.fixture()
        try:
            fixture.manifest["producers"] = []
            result = self.run_fixture(fixture)
            self.assertTrue(any(reason["code"] == "producers" for reason in result["reasons"]))
            fixture.manifest["producers"] = ["producer-1", "producer-1"]
            result = self.run_fixture(fixture)
            self.assertTrue(any(reason["code"] == "producers" for reason in result["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_unresolved_important_or_critical_and_more_than_two_rounds_block(self):
        temp_dir, fixture = self.fixture()
        try:
            fixture.manifest["findings"] = [{"id": "f-1", "severity": "Critical", "status": "open"}]
            fixture.manifest["collective_fix_rounds"] = 3
            result = self.run_fixture(fixture)
            codes = {reason["code"] for reason in result["reasons"]}
            self.assertIn("findings.unresolved", codes)
            self.assertIn("fix_rounds", codes)
        finally:
            temp_dir.cleanup()

    def test_unknown_finding_severity_or_status_blocks(self):
        temp_dir, fixture = self.fixture()
        try:
            fixture.manifest["findings"] = [{"id": "f-1", "severity": "Severe", "status": "open"}]
            result = self.run_fixture(fixture)
            self.assertTrue(any(reason["code"] == "findings.shape" for reason in result["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_malformed_or_missing_manifest_fails_closed_without_traceback(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            missing = Path(temp_dir) / "missing.json"
            result = GATE.run(missing)
            self.assertEqual(("BLOCKED", 2), (result["verdict"], result["exit_code"]))
            malformed = Path(temp_dir) / "malformed.json"
            malformed.write_text("{", encoding="utf-8")
            result = GATE.run(malformed)
            self.assertEqual("BLOCKED", result["verdict"])
            self.assertTrue(result["reasons"])

    def test_result_states_read_only_and_does_not_claim_authenticity_or_full_discovery(self):
        temp_dir, fixture = self.fixture()
        try:
            manifest = fixture.save_manifest()
            before = manifest.read_bytes()
            result = GATE.run(manifest)
            self.assertEqual(before, manifest.read_bytes())
            self.assertEqual(
                {
                    "read_only": True,
                    "queue_mutated": False,
                    "os_enforcement": False,
                    "authenticity_verified": False,
                    "full_repository_discovery": False,
                },
                result["claims"],
            )
        finally:
            temp_dir.cleanup()

    def test_legacy_manifest_without_review_policy_keeps_two_reviewers(self):
        temp_dir, fixture = self.fixture()
        try:
            result = self.run_fixture(fixture)
            self.assertEqual("CLOSABLE", result["verdict"])
            self.assertEqual(2, result["review_policy"]["tier"])
            self.assertEqual(2, result["review_policy"]["count"])
            self.assertTrue(result["review_policy"]["legacy"])
        finally:
            temp_dir.cleanup()

    def test_mechanical_tier_requires_external_baseline_and_zero_reviewers(self):
        temp_dir, fixture = self.fixture()
        try:
            policy = {
                "tier": 0,
                "count": 0,
                "reason": "docs-only mechanical change",
                "frozen": True,
            }
            fixture.manifest["review_policy"] = policy
            fixture.manifest["reviewers"] = []

            without_baseline = self.run_fixture(fixture)
            self.assertEqual("BLOCKED", without_baseline["verdict"])
            self.assertTrue(any(reason["code"] == "review.baseline" for reason in without_baseline["reasons"]))

            manifest = fixture.save_manifest()
            baseline = fixture.save_review_baseline(policy)
            result = GATE.run(manifest, review_baseline=baseline)
            self.assertEqual("CLOSABLE", result["verdict"])
            self.assertEqual(0, result["review_policy"]["count"])
        finally:
            temp_dir.cleanup()

    def test_standard_tier_count_reason_are_bound_to_external_baseline(self):
        temp_dir, fixture = self.fixture()
        try:
            policy = {
                "tier": 1,
                "count": 1,
                "reason": "bounded implementation with one independent review",
                "frozen": True,
            }
            fixture.manifest["review_policy"] = policy
            fixture.manifest["reviewers"] = fixture.manifest["reviewers"][:1]
            manifest = fixture.save_manifest()

            baseline = fixture.save_review_baseline(policy)
            result = GATE.run(manifest, review_baseline=baseline)
            self.assertEqual("CLOSABLE", result["verdict"])
            self.assertEqual(1, result["review_policy"]["tier"])
            self.assertEqual(1, result["review_policy"]["count"])

            fixture.manifest["review_policy"]["tier"] = 0
            fixture.manifest["review_policy"]["count"] = 0
            fixture.manifest["reviewers"] = []
            downgraded = GATE.run(fixture.save_manifest(), review_baseline=baseline)
            self.assertEqual("BLOCKED", downgraded["verdict"])
            self.assertTrue(any(reason["code"] == "review.baseline.mismatch" for reason in downgraded["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_review_baseline_must_be_path_or_digest_not_manifest_mapping(self):
        temp_dir, fixture = self.fixture()
        try:
            policy = {
                "tier": 1,
                "count": 1,
                "reason": "bounded implementation",
                "frozen": True,
            }
            fixture.manifest["review_policy"] = policy
            fixture.manifest["reviewers"] = fixture.manifest["reviewers"][:1]
            result = GATE.run(fixture.save_manifest(), review_baseline=policy)
            self.assertEqual("BLOCKED", result["verdict"])
            self.assertTrue(any(reason["code"] == "review.baseline.input" for reason in result["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_review_policy_rejects_invalid_tier_count_and_boolean_shapes(self):
        temp_dir, fixture = self.fixture()
        try:
            cases = [
                ("tier", True, "review.tier"),
                ("count", False, "review.count"),
                ("frozen", "yes", "review.frozen"),
            ]
            for field, value, code in cases:
                policy = {
                    "tier": 1,
                    "count": 1,
                    "reason": "bounded change",
                    "frozen": True,
                }
                policy[field] = value
                fixture.manifest["review_policy"] = policy
                fixture.manifest["reviewers"] = fixture.manifest["reviewers"][:1]
                baseline = fixture.save_review_baseline(policy, f"baseline-{field}.json")
                result = GATE.run(fixture.save_manifest(), review_baseline=baseline)
                self.assertEqual("BLOCKED", result["verdict"], field)
                self.assertTrue(any(reason["code"] == code for reason in result["reasons"]), field)
        finally:
            temp_dir.cleanup()

    def test_high_risk_policy_cannot_self_downgrade(self):
        temp_dir, fixture = self.fixture()
        try:
            policy = {
                "tier": 2,
                "count": 2,
                "reason": "closure gate change",
                "frozen": True,
                "high_risk": True,
            }
            fixture.manifest["review_policy"] = policy
            baseline = fixture.save_review_baseline(policy)
            result = GATE.run(fixture.save_manifest(), review_baseline=baseline)
            self.assertEqual("CLOSABLE", result["verdict"])

            downgraded = dict(policy, tier=1, count=1)
            fixture.manifest["review_policy"] = downgraded
            fixture.manifest["reviewers"] = fixture.manifest["reviewers"][:1]
            result = GATE.run(fixture.save_manifest(), review_baseline=baseline)
            self.assertEqual("BLOCKED", result["verdict"])
            codes = {reason["code"] for reason in result["reasons"]}
            self.assertIn("review.high_risk", codes)
            self.assertIn("review.baseline.mismatch", codes)
        finally:
            temp_dir.cleanup()

    def test_review_policy_digest_can_be_supplied_as_separate_trusted_input(self):
        temp_dir, fixture = self.fixture()
        try:
            policy = {
                "tier": 1,
                "count": 1,
                "reason": " one reviewer is sufficient ",
                "frozen": True,
            }
            fixture.manifest["review_policy"] = policy
            fixture.manifest["reviewers"] = fixture.manifest["reviewers"][:1]
            digest = GATE.review_policy_digest(policy)
            result = GATE.run(fixture.save_manifest(), review_baseline_digest=digest)
            self.assertEqual("CLOSABLE", result["verdict"])

            result = GATE.run(fixture.save_manifest(), review_baseline_digest="0" * 64)
            self.assertEqual("BLOCKED", result["verdict"])
            self.assertTrue(any(reason["code"] == "review.baseline.mismatch" for reason in result["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_unreadable_baseline_cannot_be_ignored_when_digest_is_also_supplied(self):
        temp_dir, fixture = self.fixture()
        try:
            policy = {
                "tier": 1,
                "count": 1,
                "reason": "bounded change",
                "frozen": True,
            }
            fixture.manifest["review_policy"] = policy
            fixture.manifest["reviewers"] = fixture.manifest["reviewers"][:1]
            missing_baseline = fixture.root / "missing-baseline.json"
            result = GATE.run(
                fixture.save_manifest(),
                review_baseline=missing_baseline,
                review_baseline_digest=GATE.review_policy_digest(policy),
            )
            self.assertEqual("BLOCKED", result["verdict"])
            self.assertTrue(any(reason["code"] == "review.baseline.input" for reason in result["reasons"]))
        finally:
            temp_dir.cleanup()

    def test_cli_accepts_external_review_baseline_file(self):
        temp_dir, fixture = self.fixture()
        try:
            policy = {
                "tier": 0,
                "count": 0,
                "reason": "mechanical contract-only change",
                "frozen": True,
            }
            fixture.manifest["review_policy"] = policy
            fixture.manifest["reviewers"] = []
            baseline = fixture.root / "review-baseline.json"
            fixture.write_json(baseline, policy)
            completed = subprocess.run(
                [sys.executable, str(SCRIPT), str(fixture.save_manifest()), "--review-baseline", str(baseline)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, completed.returncode)
            self.assertEqual("CLOSABLE", json.loads(completed.stdout)["verdict"])

            fixture.manifest["review_policy"] = dict(policy, tier=1, count=1)
            fixture.manifest["reviewers"] = fixture.manifest["reviewers"][:1]
            fixture.save_manifest()
            downgraded = subprocess.run(
                [sys.executable, str(SCRIPT), str(fixture.root / "manifest.json"), "--review-baseline", str(baseline)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(2, downgraded.returncode)
            self.assertEqual("BLOCKED", json.loads(downgraded.stdout)["verdict"])
        finally:
            temp_dir.cleanup()


if __name__ == "__main__":
    unittest.main()
