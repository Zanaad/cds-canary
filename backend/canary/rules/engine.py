import logging
from collections import defaultdict

from canary.models import NormalizedEvent, RuleEvaluation
from canary.rules.conditions import check
from canary.rules.patient_state import PatientStore
from canary.rules.schema import Rule

log = logging.getLogger(__name__)


class RuleEngine:
    def __init__(self, rules: list[Rule]):
        self.by_trigger: dict[tuple[str, str | None], list[Rule]] = defaultdict(list)
        for rule in rules:
            self.by_trigger[(rule.trigger.event_kind, rule.trigger.concept)].append(
                rule
            )
        self.patients = PatientStore()

    def process(self, ev: NormalizedEvent) -> list[RuleEvaluation]:
        p = self.patients.get(ev.encounter_id)
        out = []
        if not ev.attrs.get("historical"):  # §4: historical events never trigger rules
            for rule in self.by_trigger.get((ev.kind, ev.concept_id), ()):
                outcome, code = self._evaluate(rule, ev, p)
                out.append(
                    RuleEvaluation.model_construct(
                        rule_id=rule.id,
                        rule_version=rule.version,
                        event_seq=ev.seq,
                        patient_id=ev.patient_id,
                        sim_min=ev.ingest_time,
                        outcome=outcome,
                        error_code=code,
                    )
                )
        p.observe(ev)
        return out

    def _evaluate(self, rule: Rule, ev: NormalizedEvent, p) -> tuple[str, str | None]:
        if ev.value is None and rule.null_checked:
            return "skipped_missing_input", "NULL_VALUE"
        try:
            met = all(check(c, ev, p) for c in rule.conditions)
        except Exception:
            log.exception("rule %s failed on event %s", rule.id, ev.seq)
            return "error", "EVAL_EXCEPTION"
        if not met:
            return "not_met", None
        last = p.fired.get(rule.id)
        if (
            rule.suppress
            and last is not None
            and abs(ev.event_time - last) < rule.suppress.per_patient_minutes
        ):
            return "suppressed", None
        p.fired[rule.id] = ev.event_time
        return "fired", None
