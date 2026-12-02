import math

import numpy as np

DAY = 1440
BMP = ("sodium_serum", "potassium_serum", "creatinine_serum", "glucose_serum")
CBC = ("platelets_blood", "hemoglobin_blood")


def los_minutes(P: dict, r: np.random.Generator, length_biased: bool = False) -> int:
    mean, sigma = P["los_days"]
    mu = (
        math.log(mean) - sigma**2 / 2 + (sigma**2 if length_biased else 0)
    )  # census sees long stays more
    return max(240, int(r.lognormal(mu, sigma) * DAY))


def admit_patient(
    serial: int, admit: int, los: int, P: dict, r: np.random.Generator
) -> list[dict]:
    pid, enc, disch = f"P{serial:06d}", f"E{serial:06d}", admit + los
    ph = {k: bool(r.random() < p) for k, p in P["phenotypes"].items()}
    ph["hit_like"] &= ph["on_heparin"]
    ph["tsh_history"] &= ph["home_amiodarone"]
    V, noise, lag = P["values"], P["noise"], P["ingest_lag_gamma"]
    out: list[dict] = []

    def add(feed, kind, t, code=None, value=None, unit=None, ingest=None, **attrs):
        system, _, c = code.partition(":") if code else ("NONE", "", None)
        if ingest is None:
            ingest = t + round(r.gamma(*lag))
        out.append(
            {
                "event_id": f"{pid}-{len(out)}",
                "feed": feed,
                "kind": kind,
                "patient_id": pid,
                "encounter_id": enc,
                "code_system": system,
                "code": c,
                "value": value,
                "unit": unit,
                "event_time": t,
                "ingest_time": ingest,
                "attrs": attrs,
            }
        )

    cr_base = max(0.4, r.normal(*V["creatinine"]))
    cr_slope = r.uniform(*V["aki_slope_per_day"]) if ph["aki"] else 0.0
    plt_base = max(50.0, r.normal(*V["platelets"]))
    hit_factor = r.uniform(*V["hit_factor"])

    def value(concept: str, t: int) -> float:
        match concept:
            case "sodium_serum":
                return r.normal(*V["sodium"])
            case "potassium_serum":
                return r.normal(
                    *V["potassium_hyperk" if ph["hyperk_prone"] else "potassium"]
                )
            case "creatinine_serum":
                return max(
                    0.2,
                    cr_base
                    + cr_slope * (t - admit) / DAY
                    + r.normal(0, V["creatinine_noise"]),
                )
            case "glucose_serum":
                low = ph["hypoglycemia_prone"] and r.random() < 0.5
                return max(20.0, r.normal(*V["glucose_low" if low else "glucose"]))
            case "platelets_blood":
                hit = ph["hit_like"] and t - admit >= V["hit_onset_days"] * DAY
                return max(
                    1.0,
                    plt_base
                    * (hit_factor if hit else 1.0)
                    * r.normal(1, V["platelets_noise"]),
                )
            case "hemoglobin_blood":
                return max(4.0, r.normal(*V["hemoglobin"]))
            case "lactate":
                return r.lognormal(*V["lactate"])
            case "tsh":
                return r.lognormal(*V["tsh"])
        raise ValueError(concept)

    def draw(t: int, panel: tuple[str, ...], ingest: int | None = None, **kw) -> None:
        if ingest is None:  # one message per panel: its results arrive together
            ingest = t + round(r.gamma(*lag))
        for c in panel:
            spec = P["labs"][c]
            u = r.random()
            for cum, code in spec["cum"]:
                if u < cum:
                    break
            if r.random() < noise["unmapped"]:
                code = (
                    f"LOCAL:LAB:MISC{int(r.integers(1, noise['local_codes'] + 1)):02d}"
                )
            v = (
                None
                if r.random() < noise["null"]
                else round(float(value(c, t)), spec["decimals"])
            )
            add("lab", "lab_result", t, code, v, spec["unit"], ingest, **kw)

    def day_times(per_day: float, start_h: int, end_h: int):
        for _ in range(r.poisson(per_day * los / DAY)):
            t = int(r.integers(admit // DAY, disch // DAY + 1)) * DAY + int(
                r.integers(start_h * 60, end_h * 60)
            )
            if admit <= t < disch:
                yield t

    add("adt", "admit", admit)
    add("adt", "chart_open", admit + 30)
    add("adt", "discharge", disch)

    hour, jitter = P["daily_draw"]
    for d in range(admit // DAY, disch // DAY + 1):
        t = d * DAY + hour * 60 + int(r.integers(-jitter, jitter + 1))
        if admit <= t < disch:
            draw(t, BMP + CBC)
    for t in day_times(*P["extra_bmp"]):
        draw(t, BMP)
    if ph["septic"]:
        n, every = V["lactate_draws"]
        for t in range(admit, min(disch, admit + n * every), every):
            draw(t, ("lactate",))
    if ph["tsh_history"]:
        draw(
            admit - int(r.integers(DAY, 365 * DAY)),
            ("tsh",),
            ingest=admit,
            historical=True,
        )

    meds = P["meds"]
    home = (["amiodarone"] if ph["home_amiodarone"] else []) + [
        m for m, p in P["home_meds"].items() if r.random() < p
    ]
    lo, hi = P["home_med_start_days"]
    ingest = admit + round(
        r.gamma(*lag)
    )  # the home-med list is one reconciliation message
    for m in home:
        start = admit - int(r.integers(lo * DAY, hi * DAY + 1))
        add(
            "pharmacy", "med_active", admit, meds[m], ingest=ingest, start_sim_min=start
        )
    if ph["on_heparin"]:
        add("pharmacy", "med_order", admit, meds["heparin"])
    pool = [*P["home_meds"], "vancomycin"]
    for t in day_times(*P["inpatient_orders"]):
        add("pharmacy", "med_order", t, meds[pool[int(r.integers(len(pool)))]])
    return out
