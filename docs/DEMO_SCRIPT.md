# Demo script (90 s)

Setup: `docker compose up` and open http://127.0.0.1:8000 (or `make dev` and open http://127.0.0.1:5173). Use seed 42, Start replay. Warm-up (28 sim-days) takes about 15 s. The live replay then starts at Day 29 · Mon 00:00.

1. **Healthy overview.** Set speed 120 until the clock passes 08:00, then 30. All six rule tiles are Healthy, with firings inside the expected band. There are no incidents.
2. **Potassium remap.** On Chaos, Inject "Remap potassium code". The card timeline fills in: scheduled → applied → first signal → incident. About 2.5 s later (75 sim-min) a SEV1 opens, rooted at `concept:potassium_serum`. Open it from Incidents to see the evidence (unmapped lab codes, a novel code on the lab feed, the potassium volume shortfall), the blast radius, and the triage: provisional at first, final at open + 60 sim-min with Code remap on top, plus the template summary and checks. Expand the purple ground-truth box to see the injected fault and its detection latency.
3. **Rule chart.** On Rules → Severe hyperkalemia alert, the red incident marker sits right after the purple fault marker, before the hourly firings visibly drop below the band.
4. **Glucose unit storm.** Inject "Glucose switches to mmol/L". Within about 60 sim-min a second SEV1 opens, rooted at `concept:glucose_serum`. It shares no rules with the potassium incident, so it stays a separate incident. Hypoglycemia alert firings jump far above the band.
5. **Recovery.** On Chaos, Clear all. The rules return to Healthy, and the incidents auto-resolve after 120 sim-min with no active signal (speed 120 makes this quick).

The Evaluation page (step 5 of §13) arrives with Phase 7.
