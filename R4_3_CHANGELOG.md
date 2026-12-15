# R4.3 Change Log

## R4.2 Development evidence gate

-   Embedded the exact `Team98_R4_2_48of48_ff5e0e17.zip` archive.
-   Pinned its archive SHA-256 and result raw-output SHA-256.
-   Added an offline verifier that checks the embedded package manifest,
    original R4.1 evidence lineage, R4.2 journal, deterministic replay,
    195 accepted model calls, and re-computed evaluation outputs.
-   The verifier does not read Held-out data and does not make network
    requests.

## Held-out protocol

-   Kept the original R4.1 source tree unchanged.
-   Added a separate `CURRENT_PROJECT_R4_3` tree and `R4_3_LOCK.json`.
-   Preserved the original summary-envelope normalization label for
    historical R3 replay.
-   Froze the R4.2 summary budget rule: 512 tokens initially; one
    768-token retry only after `finish_reason=length`.
-   Set the hard maximum to 630 attempts: 594 planned calls plus at most
    36 summary rescues.
-   No automatic retry for transport failures, uncertain POST outcomes,
    authentication errors, or other model failures.

## Evaluation support

-   Added `evaluator_r43.py` to ignore a failed length-limited summary
    attempt when selecting the one successful summary used by C2/C3/C4.
-   The failed attempt remains in raw evidence and token accounting.
-   Added safe upload packaging that excludes `labels.approved.jsonl`
    and all sealed source files.

## Validation performed

-   225 offline tests passed.
-   Synthetic 36-case Held-out integration test passed with one forced
    512-token length stop and one 768-token rescue.
-   Synthetic test verified 594 + 1 calls, 36 families, complete 144
    decision grid, and no answer-label file in the upload ZIP.
-   `r4.py --mode heldout` release check passed.
-   R4.2 Development was independently reconstructed as 48/48 decisions.
-   No Held-out model inference had been run at package-preparation
    time; the later owner-approved run is recorded below.

## 2026-12-15 · R4.3 Held-out execution and audit

-   Recorded the one owner-approved Windows Held-out invocation and its
    upload archive under `evidence/Heldout/`.
-   Verified the owner record against the exact R4.3 lock, sealed
    manifest, embedded R4.2 Development archive and Development
    raw-output hash.
-   The run is `INCOMPLETE`: 142/144 final decisions. HLD-036 C3
    extraction was rejected because the returned response-model
    identifier did not match the frozen expected identifier; HLD-036 C4
    was not run.
-   One HLD-028 summary length stop was recovered by the single frozen
    768-token rescue. No other retries were made.
-   Audited 588 new requests and 745,458 tokens. Actual billed CNY is
    not present in the archive.
-   On the 35 complete all-condition dialogues, C1=32/35, C2=33/35,
    C3=35/35 and C4=35/35. C3 and C4 tied on all 35 pairs and all 17
    complete matched families.
-   Updated `reports/Final_Report.md`, `R4_3_STATUS.md`,
    `README_R4_3.md`, and `EVIDENCE_REGISTER.md`; added
    `audit/HELDOUT_RUN_AUDIT.md` and `HANDOFF_CN.md`.
-   No model prompt, resolver, scorer, or sealed label was changed. No
    new API call was made during the audit.
