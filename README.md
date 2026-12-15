# Scope-Aware Resolution of Evolving User Constraints after Context Compaction

**HKU COMP7607A · Team 98 · December 2026**

This repository contains the R4 research implementation, Development and
Held-Out evaluation records, audit materials, and final report.

## Research question

Given the same compacted conversation summary and extracted constraint
events, does deterministic resolution of constraint scope and status
improve an agent’s strict tool-action compliance compared with
presenting the events chronologically?

## Current experimental status

**R4.2 Development:** 48/48 decisions completed; 48/48 strictly
compliant. Independent replay and the offline release gate passed.

**R4.3 Held-Out:** 142/144 planned final decisions completed. The run is
explicitly **INCOMPLETE**: HLD-036 C3 extraction was rejected by the
frozen response-model identity check, and HLD-036 C4 was not run.

On the 35 dialogues with all four conditions completed:

| Condition                      | Strictly compliant |  Rate |
|--------------------------------|-------------------:|------:|
| C1 · Full History              |              32/35 | 91.4% |
| C2 · Ordinary Summary          |              33/35 | 94.3% |
| C3 · Summary + Raw Events      |              35/35 |  100% |
| C4 · Summary + Resolved States |              35/35 |  100% |

C3 and C4 tied on all 35 complete pairs and all 17 complete matched
families. The current evidence does **not** demonstrate an additional
action-level benefit from deterministic resolution over chronological
constraint events. Do not describe the Held-Out run as 36/36 complete.

## Main materials

- [Final report (PDF)](reports/Final_Report.pdf) · [Markdown](reports/Final_Report.md)
- [`audit/HELDOUT_RUN_AUDIT.md`](audit/HELDOUT_RUN_AUDIT.md) — protocol
  binding, integrity, coverage, failure and outcome audit.
- [`R4_3_STATUS.md`](R4_3_STATUS.md) — concise project status.
- [`HANDOFF_CN.md`](HANDOFF_CN.md) — Chinese handoff.
- [`CURRENT_PROJECT_R4_3/`](CURRENT_PROJECT_R4_3/) — current R4.3
  source, tests, configuration and original gate for the frozen archive.
- [`CURRENT_PROJECT/`](CURRENT_PROJECT/) — preserved earlier project
  version.
- [`protocol/`](protocol/) — frozen protocol and hash manifests.
- [`evidence/`](evidence/) and [`runs/`](runs/) — archived evidence and
  historical run records.

## Reproduce offline checks

Requirements: Python 3.10+ and a compatible Windows PowerShell or shell
environment.

Use the commands below from the repository root. The historical launchers require the original private development archive. For a public checkout, use this offline entry point.

``` powershell
Push-Location .\CURRENT_PROJECT_R4_3
python -B -m unittest discover -s tests
Pop-Location
python -B .\verify_public.py
```

The offline test suite passed 225/225 in the recorded audit. The public verifier
independently replays the R4.2 Development evidence at 48/48. These
commands are offline checks; they do not run model inference or continue
Held-Out.

## Important execution boundary

- No real email was sent; tool actions were evaluated using a local
  simulator.
- Do not rerun the full Held-Out set or tune prompts, resolver rules, or
  scoring against Held-Out outcomes.
- The one-time approval for the recorded Held-Out run is not a general
  authorization for another paid run.
- Any attempt to complete HLD-036 must be treated as a separate,
  explicitly approved execution decision under the frozen protocol.
- The Held-Out upload intentionally excludes the sealed label file and
  sealed source dialogues.

## Evidence and integrity

See `EVIDENCE_REGISTER.md`, `SHA256SUMS.txt`, `R4_3_PACKAGE.sha256`, and
`audit/HELDOUT_RUN_AUDIT.md`. The original R4.3 result archive is unchanged. The R4.2 public copy has revised report text, templates and its own integrity manifest. See [publication notes](PUBLICATION_SCOPE.md). The exact status, limitations, and incomplete-case
handling are documented in the report and audit.
