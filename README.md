# CDS Canary

> **Educational simulation only.** Made-up patients and data, example rules, not for clinical use.

## The problem

Hospital computers check lab results and warn doctors automatically, for example *"this patient's potassium is dangerously high"*. Each of these warnings is a small rule, called a clinical decision support (CDS) alert.

A rule only works if the lab sends results exactly the way the rule expects. When something small changes, the rule stops recognising the results:

- the lab starts using a new code for potassium,
- glucose arrives in a different unit (mmol/L instead of mg/dL),
- someone types 60 instead of 6.0 in the rule's settings.

Nothing crashes and no error appears. **The warning simply stops appearing.** Because "no warnings" looks the same as "no sick patients", this can go unnoticed for days or weeks, until someone realises a patient was never flagged.

## What CDS Canary does

CDS Canary is a watchdog for these warnings, like a smoke detector.

1. **It learns what normal looks like** for each warning: how often it appears at each hour of the week, and what its lab data looks like.
2. **It keeps checking**, every 15 minutes and every hour: Is each rule running without errors? Does the lab data look right? Does each warning appear as often as usual? Was a rule changed? (If so, it re-runs the last 7 days with the old and the new rule.)
3. **When something is off, it opens an incident** saying what broke, which warnings are affected, and the evidence.
4. **A small AI model names the likely cause**, such as "the lab changed its code", and a short summary says what to check. It never gives medical advice.

Checking the lab data is what makes it fast. An unknown code shows up within minutes, while a missing warning can take hours to stand out.

> **Why a pretend hospital?** We have no access to real hospital systems, and no public dataset records the moments when a warning silently broke. So CDS Canary includes a pretend hospital (400 beds, made-up patients, six common warnings), and we break things on purpose to check that the watchdog notices. Each pretend hospital is generated from a number called a *seed*, so every result can be repeated exactly.

## Project flow

### The watchdog

Runs on its own, around the clock. Nobody tells it what broke.

```mermaid
flowchart LR
    A["First 28 days:<br/>learn what normal looks like"] --> C
    A --> D
    S["Lab, pharmacy and<br/>admission data"] --> C["Every 15 min:<br/>does the lab data look right?<br/>Is each rule running without errors?"]
    S --> R["Six warning rules<br/>(e.g. high potassium)"]
    R --> D["Every hour: does each warning<br/>fire about as often as usual?"]
    X["Someone changes a rule"] --> F["Re-run the last 7 days<br/>with the old and new rule"]
    C --> G["Incident<br/>(what broke, which warnings)"]
    D --> G
    F --> G
    G --> H["AI names the likely cause<br/>(e.g. lab changed its code)"]
    H --> I["Short summary: what to check<br/>(never medical advice)"]
```

### Hospital IT team

The people who look after the warnings. They read the incidents and fix the cause.

```mermaid
flowchart LR
    A["Overview<br/>(six warnings: healthy,<br/>at risk or broken)"] --> B{"Anything red, or<br/>an open incident?"}
    B -->|"No"| C["Nothing to do"]
    B -->|"Yes"| D["Incident: what broke,<br/>which warnings are at risk,<br/>the evidence"]
    D --> E["AI's likely cause<br/>+ what to check"]
    D --> F["Rules page: the warning's<br/>last 72 hours vs normal"]
    E --> G["Fix it at the source<br/>(e.g. map the new lab code)"]
    G --> H["Acknowledge and resolve<br/>(or it closes itself<br/>after 2 quiet hours)"]
```

## Tech stack

- **Backend:** Python 3.12, FastAPI (with Starlette, Uvicorn and Pydantic), PyYAML
- **Checks and AI model:** NumPy, SciPy, scikit-learn
- **Storage:** SQLite, through SQLAlchemy
- **Frontend:** React and TypeScript, with Vite, Tailwind CSS, shadcn/ui, Recharts, TanStack Query, Zustand, React Router and lucide-react; Inter and JetBrains Mono fonts
- **Packaging:** one Docker container

## How to run it

You only need [Docker](https://docs.docker.com/get-docker/) installed. Download the project and start it:

```sh
git clone https://github.com/Zanaad/cds-canary.git
cd cds-canary
docker compose up --build
```

Then:

1. Open http://127.0.0.1:8000 and press **Start replay**. The app first learns 28 pretend days of normal (about 15 seconds), then runs live.
2. Go to **Chaos** and press **Inject** on any breakage, for example "Remap potassium code".
3. Watch the **Overview** and **Incidents** pages: within a few pretend hours, the broken warning turns red and an incident appears.
4. Open **Evaluation** to see the full test results.

## Development

Only needed to change the code or re-run the tests yourself (needs Python 3.12, Node 22 and `make`; on Windows, use WSL):

| Command | What it does |
|---|---|
| `make dev` | run the app locally, with live reload, at http://127.0.0.1:5173 |
| `make test` · `make lint` | run the tests · check code style |
| `make calibrate` | set the alarm thresholds from 20 normal pretend hospitals |
| `make train` | train the AI model (about 2 minutes) |
| `make eval` | re-run the full test and update `docs/EVALUATION.md` and the Evaluation page (a few minutes) |

## Results

We tested on 20 pretend hospitals that were never used while building or tuning the system. In each one we broke things in 8 different ways (160 breakages in total). We also ran 14 normal days and a patient surge with nothing broken, to count false alarms.

We compared CDS Canary with two simpler methods that only count warnings: a standard statistical control chart (SPC) on daily warning counts, and "this warning hasn't appeared for 24 hours".

| Method | Breakages noticed | False alarms in 280 normal hospital-days |
|---|---|---|
| **CDS Canary** | **155 of 160 (97%)** | **2** |
| Statistical control chart | 109 of 160 (68%) | 67 |
| No warning for 24 hours | 64 of 160 (40%) | 144 |

- CDS Canary usually noticed within hours: a median of 60 minutes for breakages during the day, and 3.8 hours at night, when there are few lab results. The other methods took 13–52 hours, when they noticed at all.
- The AI named the right cause 97% of the time, against 86.5% for a fixed set of if-then rules.

Every table, and exactly how each number was measured, is in [docs/EVALUATION.md](docs/EVALUATION.md) and on the app's Evaluation page.

## Acknowledgments

- This material contains content from LOINC® (https://loinc.org). LOINC is copyright © Regenstrief Institute, Inc. and the LOINC Committee and is available at no cost under the license at https://loinc.org/license. Medication codes are from RxNorm, produced by the U.S. National Library of Medicine.
- **AI tools:** Claude Code (Anthropic) helped write the code and documentation.

License: MIT (see [LICENSE](LICENSE)).
