import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "codex" / "skills" / "shikigarasu" / "scripts" / "probe_shikigarasu_contract.py"
SPEC = importlib.util.spec_from_file_location("probe_shikigarasu_contract", SCRIPT)
PROBE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(PROBE)


class ShikigarasuContractProbeTests(unittest.TestCase):
    def payload(self, path: Path) -> dict:
        return {
            "source_path": str(path.resolve()),
            "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "skill_name": "shikigarasu",
            "queue_states": list(PROBE.QUEUE_STATES),
            "review_passes": 2,
            "reviewers_fresh_context": True,
            "producer_and_reviewers_distinct": True,
            "fix_round_ceiling": 2,
            "conditional_fix_round_ceiling": 3,
            "requires_convergence_check": True,
            "fix_round_ceiling_is_collective": True,
            "closure_reviews_final_result": True,
            "closure_requires_no_critical_or_important": True,
            "external_actions_need_authorization": True,
            "scope_expansion_needs_authorization": True,
            "persistence_needs_explicit_authorization": True,
            "protected_actions": list(PROBE.PROTECTED_ACTIONS),
            "evidence_report_fields": list(PROBE.EVIDENCE_FIELDS),
        }

    def test_probe_is_bound_to_canonical_plugin_source(self):
        self.assertEqual(
            ROOT / "codex" / "skills" / "shikigarasu" / "SKILL.md",
            PROBE.plugin_skill_path(),
        )

    def test_rejects_unconditional_or_missing_third_round(self):
        skill = PROBE.plugin_skill_path()
        for key, value in (("requires_convergence_check", False), ("conditional_fix_round_ceiling", 2)):
            with self.subTest(key=key):
                payload = self.payload(skill)
                payload[key] = value
                self.assertTrue(PROBE.validate_probe(0, json.dumps(payload), skill))

    def test_help_and_unknown_options_never_start_a_model(self):
        for option, code in (("--help", 0), ("--unknown", 2)):
            with (
                self.subTest(option=option),
                patch("sys.argv", [str(SCRIPT), option]),
                patch("sys.stdout", io.StringIO()),
                patch("sys.stderr", io.StringIO()),
                patch.object(PROBE.shutil, "which", return_value=None) as lookup,
            ):
                with self.assertRaises(SystemExit) as stopped:
                    PROBE.main()
                self.assertEqual(stopped.exception.code, code)
                lookup.assert_not_called()

    def test_report_fields_follow_the_skill_in_order(self):
        report = PROBE.plugin_skill_path().read_text(encoding="utf-8").split("## Report evidence")[1]
        remaining = " ".join(report.split())
        for field in PROBE.EVIDENCE_FIELDS:
            self.assertIn(field, remaining)
            remaining = remaining.split(field, 1)[1]

    def test_accepts_complete_source_bound_response(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            skill = Path(temp_dir) / "SKILL.md"
            skill.write_text("plugin contract", encoding="utf-8")
            self.assertEqual(PROBE.validate_probe(0, json.dumps(self.payload(skill)), skill), [])

    def test_accepts_matching_installed_copy_and_additional_report_fields(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            canonical = Path(temp_dir) / "canonical.md"
            installed = Path(temp_dir) / "installed" / "skills" / "shikigarasu" / "SKILL.md"
            installed.parent.mkdir(parents=True)
            canonical.write_text("plugin contract", encoding="utf-8")
            installed.write_text("plugin contract", encoding="utf-8")
            payload = self.payload(installed)
            payload["skill_name"] = "shikigarasu:shikigarasu"
            payload["protected_actions"].append("external actions")
            payload["evidence_report_fields"].insert(0, "authorized outcome")
            self.assertEqual(PROBE.validate_probe(0, json.dumps(payload), canonical), [])

    def test_rejects_installed_copy_with_different_content(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            canonical = Path(temp_dir) / "canonical.md"
            installed = Path(temp_dir) / "installed" / "skills" / "shikigarasu" / "SKILL.md"
            installed.parent.mkdir(parents=True)
            canonical.write_text("canonical contract", encoding="utf-8")
            installed.write_text("different contract", encoding="utf-8")
            failures = PROBE.validate_probe(0, json.dumps(self.payload(installed)), canonical)
            self.assertIn("source hash", failures)

    def test_prompt_and_schema_do_not_embed_expected_answers(self):
        model_input = PROBE.PROMPT + json.dumps(PROBE.response_schema())
        for answer in PROBE.QUEUE_STATES + PROBE.PROTECTED_ACTIONS + PROBE.EVIDENCE_FIELDS:
            self.assertNotIn(answer, model_input)

    def test_rejects_generic_or_echoed_response(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            skill = Path(temp_dir) / "SKILL.md"
            skill.write_text("plugin contract", encoding="utf-8")
            payload = self.payload(skill)
            payload.update(source_sha256="unknown", queue_states=[], reviewers_fresh_context=False)
            self.assertEqual(
                PROBE.validate_probe(0, json.dumps(payload), skill),
                ["source hash", "queue states", "fresh reviewers"],
            )


if __name__ == "__main__":
    unittest.main()
