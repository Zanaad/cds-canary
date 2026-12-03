import json
import re

from canary.ai.features import SNAPSHOT
from canary.models import Incident, Signal

# §10 template narratives, filled only from evidence fields; `check` is the grounding gate for any narrator.
CAUSE = {
    "CODE_REMAP": "results arriving under a code the terminology does not map",
    "MISSING_FIELD": "results arriving without a value",
    "UNIT_MISMATCH": "results arriving in a different unit",
    "THRESHOLD_MUTATION": "a change to the rule's configuration",
    "FEED_INTERRUPTION": "an interface outage",
    "LATENCY": "interface delay",
    "TERMINOLOGY_DRIFT": "a value-set update that dropped a code still in use",
    "PARTIAL_INGESTION": "partial message loss on an interface",
    "POPULATION_SHIFT": "a real change in the patient population, not a malfunction",
    "UNDETERMINED": "no single cause that stands out",
}
CHECKS = {
    "interface_codes": "Compare the codes the interface sends with the active value sets.",
    "value_set_versions": "Review the latest value-set version and the codes it dropped.",
    "rule_versions": "Diff the rule's current version with its last known-good version.",
    "feed_connection": "Check the interface engine connection and its message queue.",
    "feed_delay": "Check the interface queue depth and processing delay.",
    "result_fields": "Inspect recent messages for empty value fields.",
    "result_units": "Inspect recent messages for changed units.",
    "census": "Compare admissions with the usual pattern for this weekday and hour.",
    "evidence": "Review the evidence charts for the affected rules.",
}
CHECKS_FOR = {
    "CODE_REMAP": ["interface_codes", "evidence"],
    "MISSING_FIELD": ["result_fields", "evidence"],
    "UNIT_MISMATCH": ["result_units", "evidence"],
    "THRESHOLD_MUTATION": ["rule_versions", "evidence"],
    "FEED_INTERRUPTION": ["feed_connection", "evidence"],
    "LATENCY": ["feed_delay", "feed_connection"],
    "TERMINOLOGY_DRIFT": ["value_set_versions", "interface_codes"],
    "PARTIAL_INGESTION": ["feed_connection", "evidence"],
    "POPULATION_SHIFT": ["census", "evidence"],
    "UNDETERMINED": ["evidence"],
}
DENY = re.compile(r"\b(administer|give|dose|prescribe|treat)", re.IGNORECASE)
NUMBER = re.compile(r"\d+(?:\.\d+)?")


def inputs(inc: Incident, sigs: list[Signal], triage: dict) -> dict:
    """Everything a narrator may use, as JSON data."""
    strongest = sorted(
        sigs, key=lambda s: -s.statistic / s.threshold if s.threshold > 0 else 0
    )[:5]
    return {
        "incident": inc.model_dump(include={"incident_id", "kind", "severity", "title", "root_node",
                                            "affected_rules", "at_risk_rules", "affected_concepts", "affected_feeds"}),
        "counts": {"affected_rules": len(inc.affected_rules), "at_risk_rules": len(inc.at_risk_rules),
                   "snapshot_minutes": SNAPSHOT},
        "triage": triage,
        "evidence": [s.model_dump(include={"signal_id", "detector", "scope_type", "scope_id", "observed", "expected",
                                           "statistic", "threshold", "direction"}) for s in strongest],
        "allowed_causes": sorted(triage["probabilities"], key=lambda c: -triage["probabilities"][c])[:3],
        "allowed_checks": sorted(CHECKS),
    }  # fmt: skip


def _n(x: float | None) -> str:
    return "—" if x is None else f"{x:.1f}".removesuffix(".0")


def narrate(data: dict) -> dict:
    inc, tri, ev = data["incident"], data["triage"], data["evidence"]
    cause = (
        tri["top_cause"]
        if tri["top_cause"] in data["allowed_causes"]
        else "UNDETERMINED"
    )
    top = ev[0] if ev else None
    summary = f"{inc['title']}. Most likely cause: {CAUSE[cause]}."
    if top:
        summary += (f" Strongest evidence: {top['detector'].replace('_', ' ')} on {top['scope_type']} {top['scope_id']},"
                    f" observed {_n(top['observed'])} vs expected {_n(top['expected'])}.")  # fmt: skip
    c = data["counts"]
    summary += f" Rules affected: {c['affected_rules']}; at risk: {c['at_risk_rules']}."
    if tri["provisional"]:
        uncertainty = f"Provisional: the triage is final {SNAPSHOT} sim-minutes after the incident opened."
    elif tri["method"] == "model":
        p = tri["probabilities"][tri["top_cause"]]
        uncertainty = f"Classifier probability {p:.2f}, learned from simulated faults; real-world accuracy is unknown."
    else:
        uncertainty = "Decision-table match on the evidence; no probability estimate."
    return {
        "method": "template",
        "summary": summary,
        "probable_cause": cause,
        "evidence_ids": [s["signal_id"] for s in ev],
        "recommended_checks": [{"id": x, "text": CHECKS[x]} for x in CHECKS_FOR[cause]],
        "uncertainty": uncertainty,
    }


def check(narrative: dict, data: dict) -> list[str]:
    """§10 rejection rules; an empty list means the narrative may be shown."""
    problems = []
    text = f"{narrative['summary']} {narrative['uncertainty']}"
    if (
        len(narrative["summary"].split()) > 60
        or len(narrative["uncertainty"].split()) > 30
    ):
        problems.append("too long")
    if narrative["probable_cause"] not in [*data["allowed_causes"], "UNDETERMINED"]:
        problems.append("cause not allowed")
    if not {c["id"] for c in narrative["recommended_checks"]} <= set(
        data["allowed_checks"]
    ):
        problems.append("check not allowed")
    if not set(narrative["evidence_ids"]) <= {s["signal_id"] for s in data["evidence"]}:
        problems.append("unknown evidence id")
    if DENY.search(text):
        problems.append("denylisted wording")
    known = [float(x) for x in NUMBER.findall(json.dumps(data))]
    for x in NUMBER.findall(text):
        d = len(x.split(".")[1]) if "." in x else 0
        if not any(round(y, d) == float(x) for y in known):
            problems.append(f"ungrounded number {x}")
    return problems
