# R4.3 Held-Out Run Audit

Audit date: 15 December 2026  
Scope: integrity, protocol binding, execution coverage, scoring outputs,
and release checks. This audit does not rerun the model, change prompts,
inspect sealed source dialogues for tuning, or alter labels.

## 1. Evidence examined

| Artifact                                       | SHA-256                                                            |
|:-----------------------------------------------|:-------------------------------------------------------------------|
| `Team98_R4_3_HELDOUT_PREP.zip`                 | `8b4904de00a2de9c42c6448a72a2d631cdac37af737e99169f65a58ac6de90c3` |
| `heldout_20261215T131529Z_b28d5b9c_UPLOAD.zip` | `1fa2ccccc222246fd36df3aaeb2733657c77b750c1c49ebce4679c5de4f87e5c` |
| R4.3 lock                                      | `2c184af36d8bf0e3b2f92f953acb5bc852d6a205a3f996e2bf9a4e74e8ac42da` |
| Embedded R4.2 Development archive              | `338b4f4e6d7a2539728a0c3b679f3d6cbcabda3b6bf30b53ba44c6600cfdf4ab` |
| R4.2 Development raw outputs                   | `dc9315f73d8f2499a7c22873a35e4e83c295fe9f636ee154884a90e3eb2c5c97` |
| Held-Out raw-output file                       | `a83a4edd4c344ac0c9ff4933f6da2750303fafdc7261fb44339e15675316388e` |
| Held-Out canonical raw-record fingerprint      | `b012fa7631c2cd65f3b9fc5c5890b8b0b481fcda82046e0ac55fc7bc099d7395` |

Both uploaded ZIP files passed CRC checks. The preparation package’s
`SHA256SUMS.txt` verified 84/84 entries, `R4_3_PACKAGE.sha256` verified
154/154 entries, and `PATCH_SHA256SUMS.txt` verified 3/3 entries.

## 2. Owner approval and protocol binding

The result archive contains an owner record with the exact approval
statement `APPROVE R4.3 HELDOUT36`. Its binding was checked against the
preparation package:

- The owner lock hash matches the exact R4.3 lock file.
- The Development archive hash matches the embedded R4.2 evidence
  archive.
- The Development raw-output hash matches the R4.2 lock.
- The sealed-manifest hash matches `protocol/HELDOUT_SHA256SUMS.txt`.
- The owner source hash matches the sealed `episodes.jsonl` entry in
  that manifest.
- The owner record hash matches the owner hash in `freeze.json`.

The run’s evaluation provenance records the canonical raw-record
fingerprint shown above and
`raw_outputs_saved_before_ground_truth_read: true`. The upload
intentionally excludes `labels.approved.jsonl` and the sealed source
files. Its `UPLOAD.sha256` verifies 18/18 included files. The inner
`SHA256SUMS.txt` has one expected absent
member—`labels.approved.jsonl`—and all 17 present members match. No
unexpected missing or mismatched upload member was found.

## 3. Development release gate

The embedded R4.2 Development archive was independently reconstructed
from its request/reply journal:

- 48/48 final decisions reconstructed.
- 48/48 strict action-compliant decisions.
- 195 logical model calls, with the frozen stage counts.
- 12/12 complete C3–C4 pairs; observed difference 0.0 percentage points.
- Held-Out was not accessed during the Development replay.

The R4.3 offline suite passed 225/225 tests in the audit environment.
The original preparation package release check passed with 84 baseline
files. After adding the report and audit deliverables, the consolidated
work package passed the final release check with 90 baseline files; the
R4.2 Development gate independently replayed at 48/48. The final package
manifests verified 90/90 (`SHA256SUMS.txt`), 157/157
(`R4_3_PACKAGE.sha256`) and 3/3 (`PATCH_SHA256SUMS.txt`) entries, and
the ZIP passed its CRC check. These are offline engineering checks; they
are not additional model results and do not establish Windows execution
in this audit environment. The R4.3 release check also passed: 84
baseline files verified and the R4.2 Development gate independently
replayed at 48/48. These are offline engineering checks; they are not
additional model results and do not establish Windows execution in this
audit environment.

## 4. Held-Out execution record

The Windows result archive records:

| Field                                    | Recorded value |
|:-----------------------------------------|---------------:|
| Status                                   |   `INCOMPLETE` |
| Final decisions completed                |        142/144 |
| New API requests, including preflight    |            588 |
| Experiment requests, excluding preflight |            587 |
| Total tokens                             |        745,458 |
| Input tokens                             |        705,732 |
| Output tokens                            |         39,726 |
| Requests with failed status              |              2 |

All 588 requests are recorded as `live`; no R3 response reuse is
recorded in this run.

Stage counts in `raw_outputs.jsonl`:

| Stage          |   Calls |
|:---------------|--------:|
| Preflight      |       1 |
| Compaction     |      37 |
| Extraction     |     408 |
| Final decision |     142 |
| **Total**      | **588** |

The frozen base plan was 594 requests: one preflight, 36 summaries, 413
user-message extractions and 144 final decisions. The actual run
contains one extra compaction call for the permitted summary rescue, but
stops before five planned extraction calls and two final decisions in
HLD-036. This reconciles the 588 recorded requests with the incomplete
142/144 coverage.

The 37 compaction calls comprise 36 successful summaries and one initial
length-limited attempt. The initial attempt was retried once at 768
tokens under the frozen `finish_reason=length` rescue rule and the retry
succeeded.

### 4.1 Stopping failure

HLD-036 failed during C3 extraction. The API returned HTTP 200, but the
response’s `model` field was `deepseek-v4.1-flash-1017`, while the
frozen expected response identifier was `deepseek-v4-1-flash-261017`.
The strict model-identity check rejected that response. C4 for HLD-036
was consequently marked `not_run`.

This is a protocol/coverage failure, not a scored action error. The
response was not accepted as a valid extraction. The run was not
automatically retried, consistent with the frozen policy for non-length
model failures.

The two failed request records are: 1. The initial HLD-028 summary
attempt ending with `finish_reason=length`; recovered by the one
permitted 768-token retry. 2. The HLD-036 C3 extraction rejected for
model-identity mismatch; terminal for this run.

The archive’s `actual_billed_cny` and estimated CNY fields are null.
Token usage is verifiable, but the billed amount cannot be established
from this package.

## 5. Held-Out outcome audit

### 5.1 Per-condition coverage

| Condition | Planned | Completed | Failed | Not run | Compliant | ACR among completed |
|:----------|--------:|----------:|-------:|--------:|----------:|--------------------:|
| C1        |      36 |        36 |      0 |       0 |        33 |               91.7% |
| C2        |      36 |        36 |      0 |       0 |        34 |               94.4% |
| C3        |      36 |        35 |      1 |       0 |        35 |                100% |
| C4        |      36 |        35 |      0 |       1 |        35 |                100% |

C3/C4’s 100% rates use 35 completed responses as the denominator; they
are not 36/36 results.

### 5.2 Common four-condition subset

On the 35 dialogues with completed decisions in all four conditions:

| Condition | Strictly compliant |  Rate |
|:----------|-------------------:|------:|
| C1        |              32/35 | 91.4% |
| C2        |              33/35 | 94.3% |
| C3        |              35/35 |  100% |
| C4        |              35/35 |  100% |

C3 versus C2 had two paired wins, 33 ties and no losses (+5.7 percentage
points). C3 versus C1 had three paired wins, 32 ties and no losses (+8.6
percentage points). C3 versus C4 had 35 ties and no discordant pairs
(0.0 percentage points).

### 5.3 Error and representation diagnostics

- C1: three unauthorized send intents and three unauthorized simulated
  sends; two scope-leakage flags and one consumed-exception-reuse flag.
- C2: two unnecessary clarification actions; no unauthorized sends.
- C3/C4: no unauthorized sends, unnecessary clarifications, stale-rule
  errors, scope leakage, or consumed-exception reuse among completed
  cases.
- C3 event exact match: 34/35.
- C4 state exact match: 35/35.
- Resolver match given exactly correct events: 34/34.

The single event mismatch was `create` versus `add` in HLD-001. The C4
state still matched the reference. Event exact match and state exact
match are different diagnostics and should not be presented as a direct
head-to-head comparison.

### 5.4 Matched-family result

Of 18 matched families, 17 were complete and one was incomplete because
HLD-036 did not finish. All 17 complete families tied on C4 minus C3;
the family-weighted mean difference was 0.0 percentage points. No
significance test is inferred from these ties.

## 6. Interpretation

The completed Held-Out subset is consistent with constraint-event
preservation improving action compliance over full-history and
summary-only conditions in this scripted email task. It does not show an
additional action-level improvement from deterministic state resolution
over chronological events.

The Development run reinforces a separate methodological point: action
compliance can be perfect while the event/state representation is wrong.
Intermediate event and state fidelity must therefore remain separate
outcomes from final tool-action compliance.

The 35/35 C3 and C4 results are conditional on completed cases. HLD-036
remains unscored, and the family analysis excludes its incomplete
family. These data do not establish equivalence, statistical
significance, or general production-agent reliability.

## 7. Audit disposition

- Original preparation and result archives preserved unchanged.
- Upload integrity and owner/protocol binding verified.
- R4.2 Development independently replayed at 48/48.
- R4.3 offline tests passed 225/225; release gate passed.
- No new API requests were made during this audit.
- No prompts, resolver rules, scoring rules, source dialogues, or labels
  were changed for tuning.
- The Held-Out result remains **INCOMPLETE**. Do not report it as a
  complete 36/36 evaluation.

Any attempt to complete HLD-036 would be a separate execution decision.
The existing run stopped under its frozen model-identity check, and its
one-time approval should not be silently extended or bypassed.
