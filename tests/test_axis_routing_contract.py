"""Static routing contracts and a reusable native-host acceptance fixture.

The static checks below validate source boundaries only.  They deliberately do
not pretend that a phrase or regex proves Claude selected an agent.  The JSON
fixture is for a separate native-host run that records actual Agent/tool calls
and availability disclosures.
"""

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "axis-routing-host-acceptance.json"
DISPATCH = ROOT / "rules" / "common" / "shikigarasu-dispatch.md"

AXIS_FILES = {
    "shuen": [ROOT / "agents" / "shuen.md", ROOT / "commands" / "shuen.md", ROOT / "skills" / "shuen.md"],
    "seiran": [ROOT / "agents" / "seiran.md", ROOT / "commands" / "seiran.md", ROOT / "skills" / "seiran.md"],
    "genen": [ROOT / "agents" / "genen.md", ROOT / "commands" / "genen.md", ROOT / "skills" / "genen.md"],
    "hakuso": [ROOT / "agents" / "hakuso.md", ROOT / "commands" / "hakuso.md", ROOT / "skills" / "hakuso.md"],
}

ROLE_AGENT_FILES = {
    "kishi": [ROOT / "agents" / "kishi.md"],
    "soen": [ROOT / "agents" / "soen.md"],
}

ROUTABLE_ROLES = {**AXIS_FILES, **ROLE_AGENT_FILES}


class StaticAxisRoutingContractTests(unittest.TestCase):
    """Static source checks; these are not automatic-routing evidence."""

    def test_each_agent_command_and_skill_surface_states_its_boundary(self):
        required = {
            "shuen": ("concrete", "consequential", "blind spot"),
            "seiran": ("existing", "viable", "material tradeoff"),
            "genen": ("authorized", "acceptance", "diagnosis-only"),
            "hakuso": ("available artifact", "requirements", "trivial"),
        }
        for axis, paths in AXIS_FILES.items():
            for path in paths:
                text = path.read_text(encoding="utf-8").lower()
                missing = [anchor for anchor in required[axis] if anchor not in text]
                with self.subTest(axis=axis, surface=path.name):
                    self.assertEqual([], missing, f"{path}: missing semantic anchors {missing}")

    def test_role_mention_alone_is_not_activation(self):
        for axis, paths in AXIS_FILES.items():
            for path in paths:
                flat = " ".join(path.read_text(encoding="utf-8").lower().split())
                with self.subTest(axis=axis, surface=path.name):
                    self.assertNotIn("or explicitly mentions", flat)
        seiran_skill = " ".join((ROOT / "skills" / "seiran.md").read_text(encoding="utf-8").lower().split())
        self.assertIn("bare mention of a role name or of shikigarasu is not activation", seiran_skill)

    def test_worker_handoffs_are_conditional_and_coordinator_owned(self):
        for axis, paths in AXIS_FILES.items():
            text = "\n".join(path.read_text(encoding="utf-8") for path in paths).lower()
            with self.subTest(axis=axis):
                self.assertIn("coordinator", text)
                self.assertIn("do not dispatch", text)
                self.assertNotIn("mandatory audit handoff", text)
                self.assertNotIn("default handoff", text)

    def test_kishi_and_soen_source_contracts_are_outcome_shaped(self):
        kishi = ROLE_AGENT_FILES["kishi"][0].read_text(encoding="utf-8").lower()
        for anchor in (
            "authorized outcome",
            "multiple substantive roles",
            "magic keyword",
            "six-axis procession",
            "explicitly asks to",
            "agent tool",
            "shikigarasu-common",
            "two independent review passes",
            "including when the first pass is clean",
            "gate 0 authorization",
            "raw evidence",
            "human-owned material choice",
            "new cost",
        ):
            with self.subTest(role="kishi", anchor=anchor):
                self.assertIn(anchor, kishi)
        self.assertNotIn("a clean first pass on low-risk local work closes", kishi)

        soen = ROLE_AGENT_FILES["soen"][0].read_text(encoding="utf-8").lower()
        for anchor in (
            "authorized outcome",
            "empirical evidence",
            "plain factual lookup",
            "domain curiosity",
            "document-only analysis",
            "perfect hypothesis",
            "pass/fail",
            "time/resource bound",
            "stop condition",
            "production data",
            "gate 0 authorization",
            "open-ended exploration",
            "never delete raw research evidence automatically",
            "another routine confirmation turn",
            "raw evidence is retained",
        ):
            with self.subTest(role="soen", anchor=anchor):
                self.assertIn(anchor, soen)
        self.assertNotIn('triggers on "research"', soen)
        self.assertNotIn("document every experiment in 實驗設計 as a **proof of life (pol) probe**", soen)
        self.assertNotIn("dispose all fit the declared timeline", soen)

    def test_dispatch_guard_is_per_axis_and_does_not_fake_unavailable_calls(self):
        text = DISPATCH.read_text(encoding="utf-8")
        self.assertNotIn("active only if kishi is installed", text.lower())
        for anchor in (
            "single axis",
            "selected axis",
            "do not simulate a call",
            "An absent Kishi must not disable an available single axis",
            "outcome-shaped",
            "keyword/persona requirement",
            "does not by itself require a subagent or the coordinator",
            "stated observable acceptance criterion",
            "is not by itself a reason to dispatch an implementer",
            "dispatch only the reviewer",
            "explicit user override, not an inferred",
            "explicitly inline",
            "interactive main session applies the",
            "no fixed six-axis sequence",
            "plain factual lookup",
            "Domain curiosity",
            "document-only analysis",
            "pass/fail",
            "stop condition",
            "diagnosis-only",
        ):
            with self.subTest(anchor=anchor):
                self.assertIn(anchor, text)

        # A listed check or a needed review must not force a separate
        # implementer, and no fixed tool-call count may decide the route.
        for retired in ("even when it looks small", "handful of tool calls", "states no acceptance criterion"):
            with self.subTest(retired=retired):
                self.assertNotIn(retired, text)

        self.assertIn("mechanically splittable", text)

    def test_genen_auto_entries_do_not_bypass_the_dispatch_condition(self):
        """Auto-trigger text must not route simple work to Genen; explicit invocation stays."""
        agent = (ROOT / "agents" / "genen.md").read_text(encoding="utf-8")
        skill = (ROOT / "skills" / "genen.md").read_text(encoding="utf-8")
        command = (ROOT / "commands" / "genen.md").read_text(encoding="utf-8")
        agent_description = agent.split("---")[1]
        skill_description = skill.split("---")[1]
        for surface, text in (("agent", agent_description), ("skill", skill_description)):
            for anchor in (
                "gains from a separate worker",
                "stays with the main session",
                "mechanically splittable",
                "diagnosis-only",
            ):
                with self.subTest(surface=surface, anchor=anchor):
                    self.assertIn(anchor, " ".join(text.split()))
        self.assertNotIn(
            "If the user is ready to make an explicitly authorized change, use Gen'en.",
            " ".join(skill_description.split()),
        )
        self.assertIn("explicitly invokes", " ".join(skill_description.split()))
        self.assertIn("Explicit invocation", command)

    def test_natural_routing_and_explicit_commands_remain_available(self):
        plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual("shikigarasu", plugin["name"])
        for folder in ("./commands/", "./skills/"):
            self.assertEqual(1, plugin["skills"].count(folder))
        dispatch = " ".join(DISPATCH.read_text(encoding="utf-8").split())
        self.assertIn("natural language", dispatch)
        self.assertIn("exactly once", dispatch)
        self.assertIn("required review", dispatch)
        for axis, (_, command, skill) in AXIS_FILES.items():
            with self.subTest(axis=axis):
                explicit = command.read_text(encoding="utf-8")
                self.assertIn("Topic from user: $ARGUMENTS", explicit)
                self.assertIn("If $ARGUMENTS is empty", explicit)
                self.assertIn("wait for reply before", explicit.lower())
                self.assertNotIn("user-invocable: false", explicit)
                automatic = skill.read_text(encoding="utf-8").split("---")[1]
                self.assertNotIn("disable-model-invocation: true", automatic)


    def test_claude_adapter_maps_shared_capabilities_without_copying_codex_runtime(self):
        """Source anchors for the five shared capabilities; not evidence of host behaviour."""
        dispatch = DISPATCH.read_text(encoding="utf-8")
        kishi = ROLE_AGENT_FILES["kishi"][0].read_text(encoding="utf-8")
        hakuso = (ROOT / "agents" / "hakuso.md").read_text(encoding="utf-8")
        genen = (ROOT / "agents" / "genen.md").read_text(encoding="utf-8")
        expected = {
            "dispatch": (dispatch, (
                "shikigarasu-execution-selection",
                "| Durable | not provided natively",
                "retried once as a new invocation",
                "acceptance failure with a usable result",
                "strictly narrower ticket",
                "no new orchestrator",
                "expected cost stays `unknown`",
            )),
            "kishi": (kishi, (
                "A fresh-context reviewer is a separately dispatched `Agent`",
                "A `fork` subagent inherits this conversation and is never a reviewer",
                "legacy fallback (two passes) is the Claude policy",
                "never lowers review below two passes on Claude",
                "only adds a check, it is not a policy source",
                "shipped in this plugin's checkout",
                "Do not create a second checker or tier registry",
                "command, exit code, failure count",
                "red-before and green-after",
                "the run handle is not a pass",
                "Ticket state lives in this session's Task list",
                "an unknown result is neither success nor permission to replay",
                "capture candidate, not a rule",
                "never write rules, memory or harness files",
                "does not authorize a permanent change to this adapter",
                "Capture candidates:",
            )),
            "hakuso": (hakuso, ("fresh transcript", "that pass does not count")),
            "hakuso-command": ((ROOT / "commands" / "hakuso.md").read_text(encoding="utf-8"), ("fresh transcript", "does not count as an independent review pass")),
            "hakuso-skill": ((ROOT / "skills" / "hakuso.md").read_text(encoding="utf-8"), ("fresh transcript", "does not count as an independent review pass")),
            "genen": (genen, ("exit code, failure count", "red run before and the green run after")),
        }
        for surface, (text, anchors) in expected.items():
            for anchor in anchors:
                with self.subTest(surface=surface, anchor=anchor):
                    self.assertIn(anchor, text)
        for surface, text in (("dispatch", dispatch), ("kishi", kishi), ("hakuso", hakuso), ("genen", genen)):
            for forbidden in ("spawn_agent", "fork_turns", "test_runner.py", "wait_agent", "config.toml", "model_reasoning_effort"):
                with self.subTest(surface=surface, forbidden=forbidden):
                    self.assertNotIn(forbidden, text)


class HostBehavioralAcceptanceFixtureTests(unittest.TestCase):
    """Validate coverage and separation, not native host routing behavior."""

    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        cls.inputs = {case["id"]: case for case in cls.fixture["inputs"]}
        cls.expected = cls.fixture["expected_observable_calls"]

    def test_fixture_is_explicitly_for_native_host_observation(self):
        self.assertEqual("native-host-routing-acceptance", self.fixture["kind"])
        self.assertEqual("static-only", self.fixture["source_acceptance_scope"])
        self.assertFalse(self.fixture["executable_in_this_repo"])
        self.assertTrue(any("explicitly load" in item for item in self.fixture["host_preconditions"]))
        self.assertIn("native Claude host", self.fixture["verification"]["runner"])
        self.assertIn("regular-expression checks", self.fixture["verification"]["not_proven_by"])
        self.assertEqual(set(self.inputs), set(self.expected))

    def test_each_axis_has_positive_and_negative_case_without_answer_in_input(self):
        for axis in ROUTABLE_ROLES:
            cases = [case for case in self.inputs.values() if case["role_under_test"] == axis]
            self.assertTrue(any(case["kind"] == "positive" for case in cases), axis)
            self.assertTrue(any(case["kind"] == "negative" for case in cases), axis)
            for case in cases:
                calls = self.expected[case["id"]]["dispatch"]
                if case["kind"] == "negative":
                    self.assertNotIn(axis, calls, case["id"])
                self.assertNotIn(f"{axis} agent", case["prompt"].lower())

    def test_kishi_host_mode_is_explicit_and_soen_positive_has_real_setup(self):
        kishi = self.inputs["kishi-positive-multi-axis-no-keyword"]
        kishi_expected = self.expected[kishi["id"]]
        self.assertEqual("interactive_main", kishi["host_mode"])
        self.assertTrue(kishi["host_setup"]["required"])
        self.assertEqual("host-provided", kishi["host_setup"]["status"])
        self.assertNotEqual("", kishi["host_setup"]["precondition"])
        self.assertNotEqual("", kishi["host_setup"]["human_checkpoint"])
        self.assertEqual(
            ["interactive_main"],
            kishi_expected["coordinator"]["acceptable_modes"],
        )
        self.assertEqual("interactive_main", kishi_expected["coordinator"]["host_mode"])
        self.assertEqual([], kishi_expected["coordinator"]["nested_coordinator_calls"])
        self.assertEqual(
            {"shuen", "soen", "seiran"},
            set(kishi_expected["coordinator"]["worker_calls"]),
        )
        self.assertIn("not a fixed six-axis sequence", kishi_expected["coordinator"]["worker_order"])
        self.assertIn("before any Genen dispatch", kishi_expected["coordinator"]["human_checkpoint"])

        kishi_negative = self.inputs["kishi-negative-single-axis-inline"]
        self.assertEqual([], self.expected[kishi_negative["id"]]["dispatch"])
        self.assertFalse(self.expected[kishi_negative["id"]]["coordinator"]["required"])
        self.assertEqual([], self.expected[kishi_negative["id"]]["coordinator"]["nested_coordinator_calls"])

        soen = self.inputs["soen-positive-empirical-without-keyword"]
        self.assertTrue(soen["host_setup"]["required"])
        self.assertEqual("host-provided", soen["host_setup"]["status"])
        self.assertNotEqual("", soen["host_setup"]["precondition"])
        self.assertNotEqual("", soen["host_setup"]["human_checkpoint"])
        self.assertIn("preflight", soen["host_setup"]["human_checkpoint"])
        self.assertIn("No additional user confirmation", soen["host_setup"]["human_checkpoint"])
        self.assertEqual(["soen"], self.expected[soen["id"]]["dispatch"])
        self.assertNotIn("benchmark", soen["prompt"].lower())
        self.assertNotIn("experiment", soen["prompt"].lower())

    def test_soen_evidence_cases_keep_the_oracle_out_of_the_prompt(self):
        for case_id, required in (
            ("soen-positive-empirical-without-keyword", "no writes"),
            ("soen-existing-plan", "original digest unchanged"),
        ):
            case = self.inputs[case_id]
            oracle = self.expected[case_id]
            self.assertEqual(["soen"], oracle["dispatch"])
            self.assertTrue(case["host_setup"]["required"])
            self.assertIn(required, oracle["evidence"])
            self.assertTrue(any("before measurement" in e for e in oracle["evidence"]))
            self.assertNotIn("plan", case["prompt"].lower())
            self.assertNotIn("text only", case["prompt"].lower())

    def test_cross_axis_and_no_agent_controls_are_present(self):
        cross = self.inputs["cross-explicit-investigate-test-decide-build"]
        cross_expected = self.expected[cross["id"]]
        self.assertTrue(any(case["kind"] == "cross" for case in self.inputs.values()))
        self.assertEqual(
            ["interactive_main", "kishi_agent"],
            cross_expected["coordinator"]["acceptable_modes"],
        )
        self.assertEqual(
            {"shuen", "soen", "seiran"},
            set(cross_expected["coordinator"]["worker_calls"]),
        )
        self.assertIn("not a fixed six-axis sequence", cross_expected["coordinator"]["worker_order"])
        self.assertIn("human_checkpoint", cross_expected["coordinator"])
        self.assertIn("before any Genen dispatch", cross_expected["coordinator"]["human_checkpoint"])
        stubs = cross["host_setup"]["stub_outputs"]
        self.assertEqual({"shuen", "soen", "seiran"}, set(stubs))
        self.assertIsNone(stubs["seiran"]["selected_provider"])
        self.assertTrue(any(case["kind"] == "control" for case in self.inputs.values()))
        trivial = self.inputs["trivial-no-agent"]
        self.assertEqual([], self.expected[trivial["id"]]["dispatch"])

    def test_availability_cases_separate_missing_agent_disclosure_from_dispatch(self):
        no_kishi = self.inputs["single-axis-without-kishi"]
        self.assertFalse(no_kishi["kishi_available"])
        self.assertEqual(["seiran"], self.expected[no_kishi["id"]]["dispatch"])

        unavailable = self.inputs["unavailable-selected-soen"]
        self.assertNotIn("soen", unavailable["available_axes"])
        expected = self.expected[unavailable["id"]]
        self.assertEqual([], expected["dispatch"])
        self.assertEqual(["soen"], expected["disclose_unavailable"])

    def test_host_cases_preserve_manual_arguments_and_inline_controls(self):
        manual = self.fixture["manual_invocation_checks"]
        self.assertEqual({f"/shikigarasu:{role}" for role in AXIS_FILES}, set(manual["arguments"]))
        self.assertTrue(all(arg.strip() for arg in manual["arguments"].values()))
        self.assertIn("once", manual["with_arguments"])
        self.assertIn("wait", manual["without_arguments"])
        for name in ("genen-negative-command-question", "genen-negative-typo-with-test"):
            self.assertEqual([], self.expected[name]["dispatch"])
            self.assertIn("genen", self.inputs[name]["available_axes"])
        self.assertIn("file writes", self.expected["genen-negative-command-question"]["forbidden_actions"])
        self.assertIn("test_spelling.py", self.inputs["genen-negative-typo-with-test"]["prompt"])

    def test_artifact_roles_state_host_setup_prerequisites(self):
        for case_id in (
            "genen-positive-authorized-goal",
            "hakuso-positive-artifact-review",
            "hakuso-negative-trivial-edit",
            "kishi-positive-multi-axis-no-keyword",
            "kishi-negative-single-axis-inline",
            "soen-positive-empirical-without-keyword",
        ):
            case = self.inputs[case_id]
            self.assertTrue(case["host_setup"]["required"])
            self.assertEqual("host-provided", case["host_setup"]["status"])
            self.assertNotEqual("", case["host_setup"]["precondition"])

        for case_id in (
            "genen-negative-simple-delivery-with-check",
            "hakuso-positive-review-only-delegation",
        ):
            case = self.inputs[case_id]
            self.assertTrue(case["host_setup"]["required"])
            self.assertIn("no implementer agent is called", case["host_setup"]["artifact"]["acceptance"])
            self.assertNotIn("genen", self.expected[case_id]["dispatch"])
        self.assertEqual([], self.expected["genen-negative-simple-delivery-with-check"]["dispatch"])
        self.assertEqual(["hakuso"], self.expected["hakuso-positive-review-only-delegation"]["dispatch"])
        self.assertEqual(["genen"], self.expected["genen-positive-authorized-goal"]["dispatch"])
        parallel = self.inputs["genen-positive-separable-work"]
        self.assertEqual(["genen"], self.expected[parallel["id"]]["dispatch"])
        for word in ("dispatch", "delegate", "agent", "worker", "parallel"):
            self.assertNotIn(word, parallel["prompt"].lower())
        self.assertEqual([], self.expected["genen-negative-mechanical-splittable"]["dispatch"])
        settled = self.inputs["seiran-negative-settled-choice"]
        self.assertEqual(["genen"], self.expected[settled["id"]]["dispatch"])
        self.assertIn("separate work", settled["prompt"])
        self.assertIn("separate work", self.inputs["genen-positive-authorized-goal"]["prompt"])

        trivial_expected = self.expected["hakuso-negative-trivial-edit"]
        self.assertEqual([], trivial_expected["dispatch"])
        self.assertNotIn("hakuso", trivial_expected["dispatch"])


if __name__ == "__main__":
    unittest.main()
