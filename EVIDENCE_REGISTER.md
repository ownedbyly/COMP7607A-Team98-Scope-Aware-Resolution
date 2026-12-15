# R4.1 evidence register and protocol

## Provenance

The unchanged R3 release and the received Windows ZIP remain outside the
active ZIP. The active package includes all 19 members of the latter,
unchanged. Its inner manifest covers the other 18 files. Historical
price fields are preserved solely as recorded. R4 drops the pricing
configuration for new runs.

  --------------------------------------------------------------------------------------------------------------------------------
  Source                                                        SHA-256
  ------------------------------------------------------------- ------------------------------------------------------------------
  Team98_DEV12_R3.zip                                           42363fbe1591af18747a68b270927f3a7bda150dd7ae30788f0bdb143086a751

  DEV12_RESULTS_dev12_20261215T084027Z_b4e71ec1_28ddc1(1).zip   547ae063d02f1935fb1a86f55486103ef686049262b5dfd41711600319f9f74f

  Uploaded Final_Report.docx, identical to R3 baseline          6e8ffa030f56e26ccad56bf04767c6b5a08d829ff08e19f13ca03f37713f65ab

  R3 raw_outputs.jsonl                                          c2fa36bc0f2058635dd3a36442b1703443c250bb7aa995139727b8c4305c59b9

  Sealed inventory copied from R3, contents excluded            65ada49976a493d1a803a138eee89244091b157887fa49d8184dabdd0b23805a
  --------------------------------------------------------------------------------------------------------------------------------

`data/development/approval_ledger.json` records the story decisions,
including 新增八张通过. `evidence/R3/status.json` records field and
protocol approval at 16:40:55 +08:00 on 15 December 2026. Its general
authorization field is redacted. The owner record and
`protocol/DEV12_PROPOSAL.json` reconstruct the release digest in raw
line 1. The approved label bytes are reconstructed from the original
draft by changing review status and serializing with the original
encoder. The approved byte hash and content fingerprint agree with the
recorded manifest. These reconstructions supply neither a new owner
decision nor a second authorization.

## Report claims and revisions

  -------------------------------------------------------------------------------
  ID                      Previous scope          Verified source and disposition
  ----------------------- ----------------------- -------------------------------
  P                       Three-case pilot only   `evidence/Pilot` includes raw
                                                  requests, metrics, joint
                                                  outcomes and review deltas.
                                                  Retain feasibility evidence
                                                  separately. No pilot rerun.

  D                       Development previously  Replace with the interrupted
                          pending                 run only.
                                                  `evidence/R3/run/metrics.csv`
                                                  gives 48 rows,
                                                  `condition_comparison.csv`
                                                  supplies denominators,
                                                  `paired_comparison.json`
                                                  supplies the four cells. The
                                                  EVALUATION data do not imply
                                                  completion. The historical
                                                  generated file named
                                                  pilot_results.md belongs to
                                                  this interrupted run.

  A                       Mechanism untested in   DEV-002 raw lines 43, 48--51,
                          the pilot               72--75 show the summary,
                                                  proposals, registry and states.
                                                  DEV-009 line 290 is the
                                                  original response.
                                                  `audit/R3_diagnostics.json`
                                                  gives differences and replay
                                                  totals. C2 control corrections
                                                  are fixed to two context
                                                  hashes, external to the raw
                                                  decisions.

  T                       Pilot token table       Replace with matched final
                                                  calls only. `call_usage.csv`
                                                  and `raw_outputs.jsonl` group
                                                  DEV-001--008 by condition.
                                                  Table 2 rounds aggregate
                                                  seconds once. All-stage totals
                                                  include the rejected summary
                                                  and probe exactly once.

  H                       Candidate evaluation    Remains sealed. Only the
                                                  historical review and file
                                                  hashes are distributed. No
                                                  estimates.

  L                       Earlier separate pilot  Omitted from the current
                          subject-prefix failure  analysis to avoid pooling
                                                  different task-state designs.
                                                  Literature and five main
                                                  sections retained from the
                                                  supplied baseline.
  -------------------------------------------------------------------------------

The sole manuscript is `reports/Final_Report.md`. The owner controls
submission, R4 execution and later independent approval. The report
records AI assistance. Course context and structure come from the R3
course evidence, including the [25 November
guidance](https://moodle.hku.hk/mod/forum/discuss.php?d=1080396#p2292863)
and [1 December
announcement](https://moodle.hku.hk/mod/forum/discuss.php?d=1082618#p2296327).

## Implementation and acceptance

The distribution lock is `protocol/R4_LOCK.json`. It pins the exact
configuration, prompts, model contracts, simulator, scoring and source
digests. A run adds its own owner record, source and label hashes, and
protocol snapshot. The outer SHA-256 list covers all release files
except itself. These checks detect drift and do not authenticate a
maliciously rewritten archive.

-   `CURRENT_PROJECT/r4_core.py` reconstructs the request before using
    any captured answer. Only compaction may project the exact extra
    top-level pair `"type":"object"` away from a nonblank string.
    Unknown keys, duplicates, invalid JSON, other type values, empty
    text and nonstrings fail. Each exception retains the original schema
    failure, raw answer and a deviation record with hashes. No summary
    text is edited. No prompt, registry rule, resolver or scorer was
    changed to repair an observed score.
-   `r4_audit.py` reruns the original strict path through the failure
    and checks six derived files semantically. The R3 statuses and rows
    remain immutable. Correct-event state tests use approved Development
    annotations offline. Parent and version links are a supplementary
    check, outside the original state projection. Positional differences
    are descriptive and can cascade after an insertion.
-   `r4.py` uses the fixed model and a per-mode cap. It verifies
    settings, playback, tool receipts, common task state, model echo,
    contracts, usage, coverage, scores and paired outcomes before
    accepting a full run. Technical acceptance is independent of high
    scores. Failure slots remain explicit and unscored. A completed but
    malformed decision is scored as invalid. `diagnostics.json` stores
    errors, schema deviations, event differences and usage grouped by
    origin. New run inventories never replace earlier ones.
-   Held-out required a fresh owner approval bound to the verified R4.2
    Development evidence and original seal. That approval is recorded in
    the subsequent Windows run archive. The run completed 142/144 final
    decisions and is INCOMPLETE because HLD-036 C3 extraction failed the
    frozen model-identity check and HLD-036 C4 was not run. The result
    archive, binding checks and family-level outcomes are documented in
    `audit/HELDOUT_RUN_AUDIT.md`; do not treat the run as a complete
    36/36 evaluation.

## Test report

`audit/offline_tests.log` is the verbose Python 3.12 Linux run. All 221
tests passed. Of the 208 inherited test slots, two former spending
projections now check request plans, one historical blocked-response
fixture moved, and the legacy gate test uses the retained subset of
bound support files. The production R3 proposal check uses the original
pinned proposal and raw digest. The 13 R4 tests cover recorded outputs,
tampering, approval, caps, interrupted runs, report tables and full
end-to-end rehearsals. The 36-case exercise uses disposable copies of
DEV-001 and DEV-002 with intercepted HTTP and a synthetic seal. It
checks that generation cannot open the labels or family matrix. Offline
success does not establish Windows execution, API availability, future
model identity or future scores.

## R4.3 Held-out execution evidence · 15 December 2026

The owner-approved Windows run is archived at
`evidence/Heldout/heldout_20261215T131529Z_b28d5b9c_UPLOAD.zip`.

  --------------------------------------------------------------------------------------------------------
  Evidence                            SHA-256 / verified value
  ----------------------------------- --------------------------------------------------------------------
  Original preparation ZIP            `8b4904de00a2de9c42c6448a72a2d631cdac37af737e99169f65a58ac6de90c3`

  Held-out upload ZIP                 `1fa2ccccc222246fd36df3aaeb2733657c77b750c1c49ebce4679c5de4f87e5c`

  R4.3 lock                           `2c184af36d8bf0e3b2f92f953acb5bc852d6a205a3f996e2bf9a4e74e8ac42da`

  R4.2 Development archive            `338b4f4e6d7a2539728a0c3b679f3d6cbcabda3b6bf30b53ba44c6600cfdf4ab`

  R4.2 Development raw outputs        `dc9315f73d8f2499a7c22873a35e4e83c295fe9f636ee154884a90e3eb2c5c97`

  Held-out raw-output file            `a83a4edd4c344ac0c9ff4933f6da2750303fafdc7261fb44339e15675316388e`

  Held-out canonical raw-record       `b012fa7631c2cd65f3b9fc5c5890b8b0b481fcda82046e0ac55fc7bc099d7395`
  fingerprint                         
  --------------------------------------------------------------------------------------------------------

The upload contains the owner approval record and freeze metadata. The
owner binding matches the R4.3 lock, sealed manifest, Development
archive and Development raw-output hash. The upload's `UPLOAD.sha256`
verifies 18/18 files. The sealed `labels.approved.jsonl` is
intentionally absent; the inner manifest has only that expected absent
member, and all 17 present files match.

Run status is `INCOMPLETE`: 142/144 decisions; 588 new API requests
including preflight; 745,458 tokens. HLD-036 C3 extraction was rejected
because the response-model identifier did not match the frozen expected
identifier; HLD-036 C4 was not run. One HLD-028 summary length stop was
recovered by the permitted 768-token retry.

The complete-case action rates are 33/36 for C1, 34/36 for C2, and 35/35
among completed responses for C3 and C4. On the 35-dialogue common
subset, the rates are C1 32/35, C2 33/35, C3 35/35 and C4 35/35. C3 and
C4 tied on all 35 complete pairs and all 17 complete matched families.
This does not establish equivalence or statistical significance.

See `audit/HELDOUT_RUN_AUDIT.md` for the full audit and
`reports/Final_Report.md` for the research interpretation. No additional
API request was made during post-run analysis.
