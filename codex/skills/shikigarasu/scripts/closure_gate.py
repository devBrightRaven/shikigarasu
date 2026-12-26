#!/usr/bin/env python3
"""Check a frozen spec-driven closure contract without mutating project state.

The checker validates declared evidence and hashes only.  It does not execute
commands, discover repository files, verify receipt authenticity, enforce an
operating-system policy, or update a queue.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path


SCHEMA_VERSION = "sdd-closure/v1"
EXIT_CLOSABLE = 0
EXIT_BLOCKED = 2
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
FINDING_SEVERITIES = {"Critical", "Important", "Minor", "Info"}
FINDING_STATUSES = {"open", "resolved", "closed"}
BLOCKING_SEVERITIES = {"Critical", "Important"}
PLAN_FIELDS = {
    "progress", "counterexample", "cause", "tried", "next_change",
    "in_scope", "retry_allowed", "regression", "budget",
}
TRACKED_TASK_FIELDS = {"task_id", "scope_id", "observation_id"}
# In a third-fix decision, ambiguous wrapper, signal and platform statuses
# require diagnosis. Never infer that a test ran from a failure count alone.
TIMEOUT_EXIT = 124
LABEL_RE = re.compile(r"[a-z0-9][a-z0-9_.:-]{0,63}")
REVIEWER_COUNTS = {0: 0, 1: 1, 2: 2}
REVIEW_POLICY_FIELDS = ("tier", "count", "reason", "frozen", "high_risk", "gate_change")


def sha256(path: Path) -> str | None:
    """Return a file's SHA-256, or ``None`` when it cannot be read."""

    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except (OSError, TypeError):
        return None


def valid_digest(value: object) -> bool:
    return isinstance(value, str) and bool(SHA256_RE.fullmatch(value))


def review_policy_digest(policy: dict[str, object]) -> str:
    """Digest the frozen review decision without trusting manifest metadata.

    The digest is deliberately over the decision fields only.  Baseline binding
    fields are excluded to avoid a circular digest, and unknown metadata cannot
    change the required reviewer count.
    """

    reason = policy.get("reason")
    if isinstance(reason, str):
        reason = reason.strip()
    value = {
        "tier": policy.get("tier"),
        "count": policy.get("count"),
        "reason": reason,
        "frozen": policy.get("frozen"),
        "high_risk": policy.get("high_risk", False),
        "gate_change": policy.get("gate_change", False),
    }
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class Gate:
    def __init__(self, manifest_path: str | Path):
        self.manifest_path = Path(manifest_path).expanduser().resolve()
        self.base = self.manifest_path.parent
        self.checks: list[dict[str, object]] = []
        self.reasons: list[dict[str, str]] = []
        self.review_policy: dict[str, object] | None = None
        self.convergence: dict[str, object] | None = None
        # False once anything fails other than a well-formed report of a failed result.
        self.sound = True

    def check(self, code: str, passed: bool, detail: str, *, outcome: bool = False) -> bool:
        passed = bool(passed)
        self.sound = self.sound and (passed or outcome)
        self.checks.append({"name": code, "passed": passed, "detail": detail})
        if not passed:
            self.reasons.append({"code": code, "detail": detail})
        return passed

    def path(self, value: object, label: str) -> Path | None:
        if not isinstance(value, str) or not value.strip():
            self.check(label + ".path", False, "a non-empty path is required")
            return None
        try:
            candidate = Path(value).expanduser()
            if not candidate.is_absolute():
                candidate = self.base / candidate
            return candidate.resolve()
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            self.check(label + ".path", False, f"invalid path: {exc}")
            return None

    def read_json(self, path: Path | None, label: str) -> object | None:
        if path is None or not path.is_file():
            self.check(label + ".file", False, f"missing evidence file: {path}")
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            self.check(label + ".json", False, f"invalid JSON: {exc}")
            return None

    def referenced_json(self, reference: object, label: str) -> object | None:
        if isinstance(reference, dict):
            reference = reference.get("path")
        return self.read_json(self.path(reference, label), label)

    def receipt_checks(
        self,
        value: object,
        label: str,
        *,
        expect_zero: bool,
        expect_failure: bool = False,
        outcome: bool = False,
    ) -> bool:
        """Validate the small raw command receipt shape.

        ``expect_failure`` is used only for a RED receipt.  A RED receipt must
        show at least one non-zero exit or positive failure count; GREEN and
        acceptance receipts must show zero for both fields.  ``outcome`` marks
        receipts that an open blocker may honestly leave failing.
        """

        if not isinstance(value, dict) or not isinstance(value.get("checks"), list) or not value["checks"]:
            return self.check(label + ".checks", False, "evidence needs a non-empty checks array")

        problems: list[str] = []
        failed: list[str] = []
        saw_failure = False
        for number, item in enumerate(value["checks"], 1):
            if not isinstance(item, dict):
                problems.append(f"check {number} is not an object")
                continue
            command = item.get("command")
            if not isinstance(command, str) or not command.strip():
                problems.append(f"check {number} has no command")

            observed = item.get("observed")
            if not isinstance(observed, list) or not observed:
                problems.append(f"check {number} has no observed output")
            elif not all(isinstance(output, str) and output.strip() for output in observed):
                problems.append(f"check {number} observed output must be non-empty strings")

            failures = item.get("failures")
            if not isinstance(failures, int) or isinstance(failures, bool) or failures < 0:
                problems.append(f"check {number} has no non-negative integer failures")
            elif expect_zero and failures:
                failed.append(f"check {number} reports failures={failures!r}, expected 0")

            exit_code = item.get("exit_code")
            if not isinstance(exit_code, int) or isinstance(exit_code, bool):
                problems.append(f"check {number} has no integer exit_code")
            elif expect_zero and exit_code:
                failed.append(f"check {number} returned exit_code {exit_code}, expected 0")

            check_failed = bool(exit_code or failures)
            saw_failure = saw_failure or check_failed
            if not _completed(item, check_failed):
                problems.append(f"check {number} has incomplete or inconsistent runner status")

        if not _completed(value, saw_failure):
            problems.append("receipt has incomplete or inconsistent runner status")
        if expect_failure and not saw_failure:
            problems.append("RED evidence must show a non-zero exit_code or positive failures")

        return self.check(
            label + ".checks",
            not problems and not failed,
            "; ".join(problems + failed) or "all evidence checks passed",
            outcome=outcome and not problems and _only_counted_failures(value),
        )

    def finish(self) -> dict[str, object]:
        result: dict[str, object] = {
            "schema_version": SCHEMA_VERSION,
            "manifest": str(self.manifest_path),
            "checks": self.checks,
            "reasons": self.reasons,
            "verdict": "BLOCKED" if self.reasons else "CLOSABLE",
            "exit_code": EXIT_BLOCKED if self.reasons else EXIT_CLOSABLE,
            "review_policy": self.review_policy,
            "claims": {
                "read_only": True,
                "queue_mutated": False,
                "os_enforcement": False,
                "authenticity_verified": False,
                "full_repository_discovery": False,
            },
        }
        if self.convergence is not None:
            result["convergence"] = self.convergence
        return result


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _completed(item: dict[str, object], failed: bool) -> bool:
    """Legacy receipts omit runner metadata. Explicit status must agree with the result."""
    return (
        item.get("timed_out", False) is False
        and item.get("terminal", True) is True
        and ("status" not in item or item["status"] == ("failed" if failed else "passed"))
    )


def _only_counted_failures(receipt: dict[str, object]) -> bool:
    """Ambiguous command exits cannot justify a third fix, even after a partial failure."""
    for check in receipt["checks"]:
        code = check["exit_code"]
        if not 0 <= code < TIMEOUT_EXIT or (code and not check["failures"]):
            return False
    return True


def _valid_id_list(gate: Gate, value: object, label: str) -> list[str]:
    if not isinstance(value, list) or not value:
        gate.check(label, False, "a non-empty list of requirement IDs is required")
        return []
    ids = [item for item in value if isinstance(item, str) and item.strip()]
    valid = len(ids) == len(value) and len(set(ids)) == len(ids)
    gate.check(label, valid, "requirement IDs must be non-empty strings and unique")
    return ids if valid else []


def _legacy_review_policy() -> dict[str, object]:
    return {
        "tier": 2,
        "count": 2,
        "reason": "legacy manifest default: two independent reviewers",
        "frozen": True,
        "legacy": True,
    }


def _normalise_review_policy(gate: Gate, value: object, label: str = "review") -> dict[str, object] | None:
    if not isinstance(value, dict):
        gate.check(label + ".policy", False, "review policy must be an object")
        return None

    tier = value.get("tier")
    valid_tier = isinstance(tier, int) and not isinstance(tier, bool) and tier in REVIEWER_COUNTS
    gate.check(label + ".tier", valid_tier, "review tier must be integer 0, 1, or 2")

    count = value.get("count")
    valid_count = isinstance(count, int) and not isinstance(count, bool) and 0 <= count <= 2
    gate.check(label + ".count", valid_count, "review count must be integer 0, 1, or 2")

    reason = value.get("reason")
    valid_reason = isinstance(reason, str) and bool(reason.strip())
    gate.check(label + ".reason", valid_reason, "review reason must be a non-empty string")

    frozen = value.get("frozen")
    valid_frozen = frozen is True
    gate.check(label + ".frozen", valid_frozen, "review policy must be frozen before work")

    high_risk = value.get("high_risk", False)
    valid_high_risk = isinstance(high_risk, bool)
    gate.check(label + ".high_risk.shape", valid_high_risk, "high_risk must be a JSON boolean")

    gate_change = value.get("gate_change", False)
    valid_gate_change = isinstance(gate_change, bool)
    gate.check(label + ".gate_change.shape", valid_gate_change, "gate_change must be a JSON boolean")

    if valid_tier and valid_count:
        expected_count = REVIEWER_COUNTS[tier]
        gate.check(
            label + ".tier_count",
            count == expected_count,
            f"tier {tier} requires exactly {expected_count} reviewer(s)",
        )
    else:
        gate.check(label + ".tier_count", False, "tier and count must be valid before their mapping can be checked")

    high_risk_valid = (
        (not valid_high_risk or not high_risk)
        and (not valid_gate_change or not gate_change)
    ) or (valid_tier and valid_count and tier == 2 and count == 2)
    gate.check(
        label + ".high_risk",
        high_risk_valid,
        "high-risk or gate-change work requires tier 2 and two reviewers",
    )

    if not (valid_tier and valid_count and valid_reason and valid_frozen and valid_high_risk and valid_gate_change):
        return None
    return {
        "tier": tier,
        "count": count,
        "reason": reason.strip(),
        "frozen": True,
        "high_risk": high_risk,
        "gate_change": gate_change,
    }


def _extract_review_policy(gate: Gate, manifest: dict[str, object]) -> tuple[dict[str, object], bool]:
    if "review_policy" not in manifest:
        return _legacy_review_policy(), True
    policy = _normalise_review_policy(gate, manifest["review_policy"])
    return policy or {}, False


def _read_external_baseline(value: object) -> dict[str, object] | None:
    """Read an externally supplied baseline policy."""

    if not isinstance(value, (str, Path)):
        return None
    path = Path(value).expanduser().resolve()
    try:
        raw = path.read_bytes()
        data: object = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None

    if not isinstance(data, dict):
        return None
    return dict(data)


def _check_review_policy(
    gate: Gate,
    manifest: dict[str, object],
    *,
    review_baseline: object = None,
    review_baseline_digest: object = None,
) -> tuple[int, bool]:
    """Validate the frozen review decision and return (required count, legacy)."""

    policy, legacy = _extract_review_policy(gate, manifest)
    if legacy:
        gate.review_policy = policy
        return 2, True

    if review_baseline is not None and not isinstance(review_baseline, (str, Path)):
        gate.check(
            "review.baseline.input",
            False,
            "review_baseline must be a JSON path; use review_baseline_digest for a digest input",
        )
    if review_baseline is not None and review_baseline_digest is not None:
        gate.check(
            "review.baseline.input",
            False,
            "supply either review_baseline or review_baseline_digest, not both",
        )
    baseline = _read_external_baseline(review_baseline)
    supplied_baseline = baseline is not None or review_baseline_digest is not None
    gate.check(
        "review.baseline",
        bool(policy) and supplied_baseline,
        "an explicit review policy requires a separately supplied trusted baseline",
    )

    if baseline is not None:
        expected = _normalise_review_policy(gate, baseline, "review.baseline")
        if expected is not None and policy:
            expected_comparison = {
                field: expected.get(field, False)
                for field in REVIEW_POLICY_FIELDS
            }
            actual_comparison = {
                field: policy.get(field, False)
                for field in REVIEW_POLICY_FIELDS
            }
            gate.check(
                "review.baseline.mismatch",
                actual_comparison == expected_comparison,
                "manifest review policy matches the separately supplied baseline",
            )

    if review_baseline_digest is not None:
        valid_baseline_digest = valid_digest(review_baseline_digest)
        gate.check(
            "review.baseline.digest",
            valid_baseline_digest,
            "review baseline digest must be 64 hexadecimal characters",
        )
        if valid_baseline_digest and policy:
            digest_matches = review_policy_digest(policy) == str(review_baseline_digest).lower()
            if baseline is not None:
                expected = _normalise_review_policy(gate, baseline, "review.baseline.digest")
                if expected is not None:
                    digest_matches = review_policy_digest(expected) == str(review_baseline_digest).lower()
            gate.check(
                "review.baseline.mismatch",
                digest_matches,
                "review policy matches the separately supplied baseline digest",
            )

    if policy:
        policy = dict(policy)
        policy["legacy"] = False
        gate.review_policy = policy
    return int(policy.get("count", 0)) if isinstance(policy.get("count"), int) and not isinstance(policy.get("count"), bool) else 0, False


def _check_frozen_contract(gate: Gate, manifest: dict[str, object]) -> tuple[list[str], Path | None, str | None, dict[str, str]]:
    contract = manifest.get("contract")
    if not isinstance(contract, dict):
        gate.check("contract.shape", False, "contract object is required")
        return [], None, None, {}

    requirement_ids = _valid_id_list(gate, contract.get("requirement_ids"), "contract.requirement_ids")

    spec = contract.get("spec")
    if not isinstance(spec, dict):
        gate.check("contract.spec.shape", False, "spec object with path and sha256 is required")
    else:
        spec_path = gate.path(spec.get("path"), "contract.spec")
        expected = spec.get("sha256")
        valid_expected = gate.check("contract.spec.digest", valid_digest(expected), "spec sha256 must be 64 hexadecimal characters")
        actual = sha256(spec_path) if spec_path is not None and spec_path.is_file() else None
        gate.check("contract.spec.hash", valid_expected and actual == expected.lower(), "spec hash matches frozen contract")

    artifact = contract.get("artifact")
    if not isinstance(artifact, dict):
        gate.check("contract.artifact.shape", False, "artifact object with path, sha256, and files is required")
        return requirement_ids, None, None, {}

    artifact_path = gate.path(artifact.get("path"), "contract.artifact")
    expected_artifact = artifact.get("sha256")
    valid_expected_artifact = gate.check(
        "contract.artifact.digest",
        valid_digest(expected_artifact),
        "artifact sha256 must be 64 hexadecimal characters",
    )
    actual_artifact = sha256(artifact_path) if artifact_path is not None and artifact_path.is_file() else None
    gate.check(
        "contract.artifact.hash",
        valid_expected_artifact and actual_artifact == expected_artifact.lower(),
        "artifact hash matches frozen contract",
    )

    files = artifact.get("files")
    files_ok = isinstance(files, dict) and bool(files)
    if files_ok:
        files_ok = all(
            isinstance(reference, str)
            and bool(reference.strip())
            and valid_digest(expected)
            for reference, expected in files.items()
        )
    gate.check(
        "contract.artifact.inventory",
        files_ok,
        "artifact files must be a non-empty path-to-sha256 map",
    )
    return requirement_ids, artifact_path, actual_artifact, files if files_ok else {}


def _check_artifact(gate: Gate, artifact_path: Path | None, declared: dict[str, str]) -> None:
    artifact_data = gate.read_json(artifact_path, "artifact")
    embedded = artifact_data.get("files") if isinstance(artifact_data, dict) else None
    equal = isinstance(embedded, dict) and embedded == declared
    gate.check(
        "artifact.inventory",
        equal,
        "artifact descriptor files must equal the frozen declared inventory",
    )
    if not equal:
        return
    for reference, expected in declared.items():
        path = gate.path(reference, "artifact.member")
        actual = sha256(path) if path is not None and path.is_file() else None
        gate.check(
            "artifact.member.hash",
            valid_digest(expected) and actual == expected.lower(),
            f"artifact member hash matches: {reference}",
        )


def _check_requirements(gate: Gate, manifest: dict[str, object], requirement_ids: list[str]) -> None:
    evidence = manifest.get("evidence")
    if not isinstance(evidence, dict):
        gate.check("evidence.shape", False, "evidence object is required")
        return
    requirements = evidence.get("requirements")
    keys = set(requirements) if isinstance(requirements, dict) else set()
    gate.check(
        "evidence.requirements",
        isinstance(requirements, dict) and keys == set(requirement_ids),
        "requirement evidence keys must equal frozen requirement IDs",
    )
    if not isinstance(requirements, dict):
        return
    for requirement_id in requirement_ids:
        label = f"requirement.{requirement_id}"
        data = gate.referenced_json(requirements.get(requirement_id), label)
        identity = isinstance(data, dict) and data.get("requirement_id") == requirement_id
        gate.check(label + ".identity", identity, "evidence is labelled for the required requirement")
        gate.receipt_checks(data, label, expect_zero=True, outcome=True)


def _check_slices(gate: Gate, evidence: dict[str, object], requirement_ids: list[str]) -> None:
    slices = evidence.get("slices")
    if not isinstance(slices, list) or not slices:
        gate.check("evidence.slices", False, "a non-empty ordered slice list is required")
        return
    ids: list[str] = []
    covered: set[str] = set()
    for index, item in enumerate(slices, 1):
        if not isinstance(item, dict):
            gate.check(f"slice.{index}.shape", False, "slice must be an object")
            continue
        slice_id = item.get("id")
        valid_id = isinstance(slice_id, str) and bool(slice_id.strip())
        gate.check(f"slice.{index}.id", valid_id, "slice id must be a non-empty string")
        if not valid_id:
            continue
        ids.append(slice_id)
        mapped = item.get("requirement_ids")
        mapped_ok = (
            isinstance(mapped, list)
            and bool(mapped)
            and all(isinstance(requirement_id, str) and requirement_id.strip() for requirement_id in mapped)
            and len(set(mapped)) == len(mapped)
            and set(mapped).issubset(set(requirement_ids))
        )
        gate.check(
            f"slice.{slice_id}.requirements",
            mapped_ok,
            "slice requirement_ids must be unique frozen requirement IDs",
        )
        if mapped_ok:
            covered.update(mapped)
        receipts = item.get("receipts")
        valid_receipts = isinstance(receipts, list) and len(receipts) == 2
        gate.check(
            f"slice.{slice_id}.shape",
            valid_receipts,
            "slice must have exactly two receipts in RED then GREEN order",
        )
        if not valid_receipts:
            continue
        phases = ("RED", "GREEN")
        observed_phases: list[object] = []
        for expected_phase, reference in zip(phases, receipts):
            label = f"slice.{slice_id}.{expected_phase.lower()}"
            data = gate.referenced_json(reference, label)
            observed_phases.append(data.get("phase") if isinstance(data, dict) else None)
            identity = isinstance(data, dict) and data.get("slice_id") == slice_id
            phase = isinstance(data, dict) and data.get("phase") == expected_phase
            gate.check(label + ".identity", identity, "receipt is labelled for the slice")
            gate.check(label + ".phase", phase, f"receipt phase is {expected_phase}")
            gate.receipt_checks(
                data,
                label,
                expect_zero=expected_phase == "GREEN",
                expect_failure=expected_phase == "RED",
            )
        gate.check(
            f"slice.{slice_id}.order",
            observed_phases == list(phases),
            "slice receipts must be ordered RED then GREEN",
        )
    gate.check("evidence.slices.unique", len(ids) == len(set(ids)), "slice IDs must be unique")
    gate.check(
        "evidence.slices.coverage",
        covered == set(requirement_ids),
        "slice requirement_ids must cover every frozen requirement ID",
    )


def _check_integration(gate: Gate, evidence: dict[str, object]) -> None:
    data = gate.referenced_json(evidence.get("integration"), "integration")
    gate.receipt_checks(data, "integration", expect_zero=True, outcome=True)


def _check_reviewers(
    gate: Gate,
    manifest: dict[str, object],
    producers: list[str],
    artifact_digest: str | None,
    required_count: int = 2,
) -> None:
    reviewers = manifest.get("reviewers")
    if not isinstance(reviewers, list) or len(reviewers) != required_count:
        gate.check(
            "reviewers.count",
            False,
            f"exactly {required_count} reviewer(s) are required by the frozen review tier",
        )
        return
    gate.check("reviewers.count", True, f"exactly {required_count} reviewer(s) are present")
    if required_count == 0:
        return
    reviewer_ids: list[str] = []
    for number, entry in enumerate(reviewers, 1):
        label = f"reviewer-{number}"
        if not isinstance(entry, dict):
            gate.check(label + ".shape", False, "reviewer must be an object")
            continue
        reviewer_id = entry.get("id")
        valid_id = isinstance(reviewer_id, str) and bool(reviewer_id.strip())
        gate.check(label + ".id", valid_id, "reviewer id must be a non-empty string")
        if valid_id:
            reviewer_ids.append(reviewer_id)
        data = gate.referenced_json(entry.get("path"), label)
        identity = valid_id and isinstance(data, dict) and data.get("reviewer_id") == reviewer_id
        gate.check(label + ".identity", identity, "reviewer id matches evidence")
        independent = isinstance(data, dict) and data.get("independent") is True
        verdict = data.get("verdict") if independent else None
        blocked = verdict == "block"
        gate.receipt_checks(data, label, expect_zero=True, outcome=blocked)
        gate.check(
            label + ".independent",
            independent and verdict == "pass",
            "reviewer is independent and passed",
            outcome=blocked,
        )
        same_artifact = isinstance(data, dict) and isinstance(artifact_digest, str) and data.get("artifact_sha256") == artifact_digest
        gate.check(label + ".artifact", same_artifact, "reviewer evidence binds to the frozen artifact")
    gate.check(
        "reviewers.distinct",
        len(reviewer_ids) == required_count and len(set(reviewer_ids)) == required_count,
        "reviewer IDs must be distinct",
    )
    gate.check(
        "reviewers.nonproducer",
        len(reviewer_ids) == required_count and all(reviewer_id not in producers for reviewer_id in reviewer_ids),
        "neither reviewer may be a producer",
    )


def _check_findings(gate: Gate, manifest: dict[str, object]) -> None:
    findings = manifest.get("findings")
    unresolved: list[str] = []
    malformed = False
    if not isinstance(findings, list):
        malformed = True
    else:
        for index, finding in enumerate(findings, 1):
            if not isinstance(finding, dict) or not isinstance(finding.get("severity"), str) or not isinstance(finding.get("status"), str):
                malformed = True
                continue
            if finding["severity"] not in FINDING_SEVERITIES or finding["status"] not in FINDING_STATUSES:
                malformed = True
                continue
            if finding["severity"] in {"Important", "Critical"} and finding["status"] not in {"resolved", "closed"}:
                unresolved.append(f"finding {index}")
    gate.check("findings.shape", not malformed, "findings must be a list of objects with severity and status")
    gate.check("findings.unresolved", not unresolved, "no unresolved Important/Critical findings", outcome=True)


def _open_blockers(manifest: dict[str, object]) -> list[dict[str, object]]:
    findings = manifest.get("findings")
    return [
        item for item in (findings if isinstance(findings, list) else [])
        if isinstance(item, dict)
        and item.get("severity") in BLOCKING_SEVERITIES
        and item.get("status") not in {"resolved", "closed"}
    ]


def _bound(gate: Gate, reference: object) -> Path | None:
    """Return the referenced file only when its declared digest still matches."""

    if not isinstance(reference, dict) or not valid_digest(reference.get("sha256")):
        return None
    path = gate.path(reference.get("path"), "convergence.receipt")
    return path if path is not None and sha256(path) == reference["sha256"].lower() else None


def _check_counterexample(gate: Gate, reference: object, blocker_id: object) -> bool:
    path = _bound(gate, reference)
    if not gate.check("convergence.counterexample", path is not None, "counterexample matches its declared sha256"):
        return False
    data = gate.read_json(path, "convergence.counterexample")
    named = isinstance(data, dict) and data.get("slice_id") == blocker_id and data.get("phase") == "RED"
    gate.check("convergence.counterexample.identity", named, "counterexample is a RED receipt for the open blocker")
    return _check_real_red(gate, data, "convergence.counterexample") and named


def _check_real_red(gate: Gate, data: object, label: str) -> bool:
    shaped = gate.receipt_checks(data, label, expect_zero=False, expect_failure=True)
    return shaped and gate.check(label + ".result", _only_counted_failures(data), "RED ran and counted a failure")


def _check_plan(gate: Gate, manifest: dict[str, object], required_reviewers: int) -> str:
    """Judge the round-two plan: ``continue_once``, ``diagnose`` or ``stop``."""

    plan = manifest.get("convergence")
    if not gate.check(
        "convergence.plan",
        isinstance(plan, dict) and set(plan) == PLAN_FIELDS and _text(manifest.get("ticket_id")),
        "a third fix needs a ticket_id and a complete convergence plan",
    ):
        return "diagnose"
    findings = manifest["findings"]
    ids = [item.get("id") for item in findings]
    slices = manifest["evidence"]["slices"]
    blockers = _open_blockers(manifest)
    budget = plan["budget"] if isinstance(plan["budget"], dict) else {}
    remaining, needed = budget.get("remaining"), budget.get("needed")
    texts = [plan[key] for key in ("cause", "tried", "next_change")]
    stated = all(_text(text) for text in texts)

    # Limits the producer cannot argue away.
    limits = [
        gate.check("convergence.blocker", len(blockers) == 1, "exactly one Important/Critical finding may remain"),
        gate.check("convergence.scope", plan["in_scope"] is True, "the next change stays in the original scope"),
        gate.check("convergence.retry", plan["retry_allowed"] is True, "the operation's own retry limit allows another try"),
        gate.check("convergence.reviewers", required_reviewers > 0, "the frozen policy requires independent review"),
        gate.check(
            "convergence.budget",
            _text(budget.get("unit")) and type(remaining) is int and type(needed) is int and 0 < needed <= remaining,
            "whole units left must cover the fix and its verification",
        ),
    ]
    if not all(limits):
        return "stop"
    evidence = [
        gate.check(
            "convergence.findings",
            all(_text(item) for item in ids) and len(set(ids)) == len(ids),
            "findings need unique IDs",
        ),
        gate.check(
            "convergence.progress",
            any(item.get("id") == plan["progress"] and item.get("severity") in BLOCKING_SEVERITIES for item in findings)
            and plan["progress"] != blockers[0].get("id")
            and any(
                item.get("id") == plan["progress"]
                and _check_real_red(gate, gate.referenced_json(item["receipts"][0], "convergence.progress"), "convergence.progress")
                for item in slices
            ),
            "progress names a different, repaired Important/Critical finding with RED and GREEN receipts",
        ),
        gate.check(
            "convergence.receipts",
            all(_bound(gate, reference) for item in slices for reference in item["receipts"]),
            "earlier slice receipts match their declared sha256",
        ),
        gate.check(
            "convergence.strategy",
            stated and " ".join(texts[1].casefold().split()) != " ".join(texts[2].casefold().split()),
            "state the cause and a next change that differs from what was tried",
        ),
        gate.check("convergence.regression", plan["regression"] is False, "a regression needs diagnosis first"),
        _check_counterexample(gate, plan["counterexample"], blockers[0].get("id")),
    ]
    return "continue_once" if all(evidence) else "diagnose"


def _check_third_slice(gate: Gate, manifest: dict[str, object], prior: dict[str, object]) -> None:
    """Earlier slices stay as they were; one new slice turns the pinned counterexample GREEN."""

    before, after = prior["evidence"]["slices"], manifest["evidence"]["slices"]
    kept = after[:len(before)] == before and len(after) == len(before) + 1
    if not gate.check("round_two.slices", kept, "earlier slices are unchanged and exactly one is added"):
        return
    gate.check(
        "round_two.receipts",
        all(_bound(gate, reference) for item in before for reference in item["receipts"]),
        "earlier slice receipts still match their declared sha256",
    )
    red, green = after[-1]["receipts"]
    red_path = gate.path(red.get("path"), "round_two.red")
    same_red = red_path is not None and sha256(red_path) == prior["convergence"]["counterexample"]["sha256"].lower()
    receipts = [gate.referenced_json(reference, "round_two.receipt") for reference in (red, green)]
    commands = [
        [check.get("command") for check in data["checks"]] if isinstance(data, dict) else None for data in receipts
    ]
    gate.check(
        "round_two.counterexample",
        after[-1].get("id") == _open_blockers(prior)[0]["id"] and same_red and commands[0] == commands[1],
        "the pinned counterexample is rerun with the same commands",
    )


def _members(gate: Gate, manifest: dict[str, object]) -> dict[str, str]:
    """Digests by location, so another spelling of a path is not another member."""

    return {
        os.path.relpath((gate.base / name).resolve(), gate.base): digest.lower()
        for name, digest in manifest["contract"]["artifact"]["files"].items()
    }


def _members_changed(gate: Gate, before: dict[str, str], after: dict[str, str]) -> bool:
    """Whether a reviewed file was edited or deleted, not just described or listed differently."""

    if any(name not in after and (gate.base / name).exists() for name in before):
        return False
    return any(
        after[name] != digest if name in after else digest not in after.values()
        for name, digest in before.items()
    )


def _check_third_fix(
    gate: Gate, manifest: dict[str, object], required_reviewers: int, pin: object, saved_result: object
) -> bool:
    """Compare the final manifest with the externally pinned round-two manifest.

    The fix may have overwritten round-two files, so that evidence cannot be
    judged again.  The coordinator's saved result carries the earlier decision.
    """

    failures = len(gate.reasons)
    evidence = manifest.get("evidence")
    reference = evidence.get("round_two") if isinstance(evidence, dict) else None
    path = gate.path(reference.get("path") if isinstance(reference, dict) else None, "round_two")
    pinned = path is not None and valid_digest(pin) and sha256(path) == str(pin).lower()
    if not gate.check("round_two.pin", pinned, "round-two manifest matches the separately supplied digest"):
        return False
    prior = gate.read_json(path, "round_two")
    result = _read_external_baseline(saved_result) or {}
    decision = result.get("convergence")
    gate.check(
        "round_two.result",
        result.get("schema_version") == SCHEMA_VERSION
        and result.get("verdict") == "BLOCKED"
        and isinstance(decision, dict)
        and decision.get("action") == "continue_once"
        and decision.get("manifest_sha256") == str(pin).lower(),
        "the separately supplied round-two result allowed one more fix for this manifest",
    )
    earlier = Gate(path)
    planned = (
        isinstance(prior, dict)
        and type(prior.get("collective_fix_rounds")) is int
        and prior["collective_fix_rounds"] == 2
        and _check_plan(earlier, prior, required_reviewers) == "continue_once"
    )
    detail = "; ".join(reason["code"] for reason in earlier.reasons) or "round two recorded one justified next fix"
    if not gate.check("round_two.plan", planned, detail):
        return False

    for key in ("schema_version", "ticket_id", "review_policy", "tracked_task"):
        gate.check("round_two." + key, prior.get(key) == manifest.get(key), f"{key} is unchanged since round two")
    old, new = prior["contract"], manifest["contract"]
    gate.check(
        "round_two.contract",
        all(old[key] == new[key] for key in ("requirement_ids", "spec")),
        "requirements and spec are unchanged since round two",
    )
    gate.check(
        "round_two.artifact",
        _members_changed(gate, _members(earlier, prior), _members(gate, manifest)),
        "a reviewed file changed and none still present left the inventory",
    )
    gate.check(
        "round_two.producers",
        set(prior["producers"]) <= set(manifest["producers"]),
        "earlier producers stay listed and cannot become reviewers",
    )
    severities = {item["id"]: item["severity"] for item in prior["findings"]}
    current = {item.get("id"): item["severity"] for item in manifest["findings"]}
    added = [severity for item, severity in current.items() if item not in severities]
    gate.check(
        "round_two.findings",
        len(current) == len(manifest["findings"])
        and all(current.get(item) == severity for item, severity in severities.items())
        and not BLOCKING_SEVERITIES.intersection(added),
        "earlier findings keep their ID and severity, and no new blocker was handled",
    )
    _check_third_slice(gate, manifest, prior)
    return len(gate.reasons) == failures


def _check_rounds(
    gate: Gate,
    manifest: dict[str, object],
    required_reviewers: int,
    legacy: bool,
    pin: object,
    saved_result: object,
) -> None:
    """Two fixes are the limit unless a pinned round-two manifest justified one more."""

    rounds = manifest.get("collective_fix_rounds")
    valid = type(rounds) is int
    third = (
        valid and rounds == 3 and pin is not None and not legacy
        and _check_third_fix(gate, manifest, required_reviewers, pin, saved_result)
    )
    own_pin = valid and rounds == 2 and not legacy and valid_digest(pin) and sha256(gate.manifest_path) == str(pin).lower()
    if pin is not None and not (valid and rounds == 3 and not legacy):
        gate.check("convergence.pin", own_pin, "the round-two digest names this round-two manifest")
    gate.check(
        "fix_rounds",
        valid and (0 <= rounds <= 2 or third),
        "collective fix rounds must be 0 through 2, or 3 after a verified round-two manifest",
    )
    if legacy or not valid or rounds < 2 or (rounds == 2 and not _open_blockers(manifest)):
        return

    task = manifest.get("tracked_task")
    if "tracked_task" in manifest:
        gate.check(
            "tracked_task",
            isinstance(task, dict)
            and set(task) == TRACKED_TASK_FIELDS
            and all(isinstance(value, str) and LABEL_RE.fullmatch(value) for value in task.values()),
            "tracked_task holds only task_id, scope_id and observation_id labels",
        )
    if rounds > 2:
        action = "stop" if gate.reasons else "review_ready"
    elif pin is None:
        action = "reflect"
    elif not own_pin:
        action = "stop"
    else:
        action = _check_plan(gate, manifest, required_reviewers)
        if action == "continue_once" and not gate.sound:
            action = "diagnose"
    gate.convergence = {"action": action, "rounds": rounds}
    if action == "continue_once":
        gate.convergence["manifest_sha256"] = str(pin).lower()
    if "tracked_task" in manifest and action in {"continue_once", "review_ready"}:
        gate.convergence["task"] = task


def run(
    manifest_path: str | Path,
    review_baseline: object = None,
    review_baseline_digest: object = None,
    round_two_digest: object = None,
    round_two_result: object = None,
) -> dict[str, object]:
    """Evaluate a manifest against separately supplied review and round-two inputs."""

    gate = Gate(manifest_path)
    try:
        manifest = gate.read_json(gate.manifest_path, "manifest")
        if not isinstance(manifest, dict):
            gate.check("manifest.shape", False, "manifest must be a JSON object")
            return gate.finish()
        gate.check("schema_version", manifest.get("schema_version") == SCHEMA_VERSION, f"schema_version must be {SCHEMA_VERSION}")

        required_reviewers, legacy = _check_review_policy(
            gate,
            manifest,
            review_baseline=review_baseline,
            review_baseline_digest=review_baseline_digest,
        )
        requirement_ids, artifact_path, artifact_digest, inventory = _check_frozen_contract(gate, manifest)
        _check_artifact(gate, artifact_path, inventory)
        _check_requirements(gate, manifest, requirement_ids)

        evidence = manifest.get("evidence")
        if isinstance(evidence, dict):
            _check_slices(gate, evidence, requirement_ids)
            _check_integration(gate, evidence)
        producers = manifest.get("producers")
        valid_producers = (
            isinstance(producers, list)
            and bool(producers)
            and all(isinstance(item, str) and item.strip() for item in producers)
            and len(set(producers)) == len(producers)
        )
        gate.check("producers", valid_producers, "producers must be a list of non-empty IDs")
        _check_reviewers(
            gate,
            manifest,
            producers if valid_producers else [],
            artifact_digest,
            required_reviewers,
        )
        _check_findings(gate, manifest)
        _check_rounds(gate, manifest, required_reviewers, legacy, round_two_digest, round_two_result)
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        gate.check("gate.input", False, f"malformed or unreadable closure input: {exc}")
    except Exception as exc:  # fail closed for unexpected malformed shapes
        gate.check("gate.internal", False, f"checker could not validate input: {exc}")
    return gate.finish()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate declared SDD closure evidence without mutating a queue.")
    parser.add_argument("manifest", type=Path, help="frozen closure manifest JSON")
    parser.add_argument(
        "--review-baseline",
        type=Path,
        help="trusted review-policy baseline JSON (required for explicit tiered policies)",
    )
    parser.add_argument(
        "--review-baseline-digest",
        help="trusted SHA-256 of the canonical review-policy baseline",
    )
    parser.add_argument(
        "--round-two-digest",
        help="SHA-256 of the round-two manifest, kept by the coordinator outside the producer's reach",
    )
    parser.add_argument(
        "--round-two-result",
        type=Path,
        help="the coordinator's saved output of the round-two check, required for a third round",
    )
    args = parser.parse_args(argv)
    result = run(
        args.manifest,
        review_baseline=args.review_baseline,
        review_baseline_digest=args.review_baseline_digest,
        round_two_digest=args.round_two_digest,
        round_two_result=args.round_two_result,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(result["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
