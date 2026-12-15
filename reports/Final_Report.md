# Scope-Aware Resolution of Evolving User Constraints after Context Compaction

HKU COMP7607A · Team 98 · 15 December 2026

## 1. Abstract

A conversational agent may retain a user instruction yet apply it
outside its scope, or continue to follow an exception after it has been
revoked or consumed. We evaluate whether a deterministic resolver
improves tool-action compliance when an agent receives a compacted
conversation. Four conditions compare full history, an ordinary summary,
a summary plus chronological constraint events, and a summary plus
states resolved from those same events.

The verified R4.2 Development run completed all 48 planned decisions
across 12 dialogues, with 48/48 strict action compliance. C3 and C4 tied
on all 12 paired dialogues. However, two dialogues contained incorrect
event representations and corresponding state mismatches despite correct
final actions.

The independent R4.3 Held-Out run completed 35 of 36 dialogues across
all four conditions; one dialogue stopped during C3 extraction after a
response-model identity mismatch, so its C4 decision was not run. On the
35 dialogues completed in all conditions, action compliance was 32/35
for C1, 33/35 for C2, and 35/35 for both C3 and C4. C3 and C4 tied on
all 35 pairs, with a 0.0-percentage-point difference; all 17 complete
matched families also tied. The results are consistent with a benefit
from preserving constraint events, but do not demonstrate an additional
action-level benefit from deterministic resolution over chronological
events. The incomplete final dialogue, small scripted benchmark, and
single model checkpoint limit generalisation.

## 2. Introduction

Users can create, narrow, replace, revoke, or consume permissions over
the course of a conversation. After context compaction, an agent may
still have access to a rule but misunderstand whether it applies to the
current task.

Work on context compaction asks whether systems retain side constraints
when they shorten a conversation \[1\]. Mem2ActBench connects remembered
information to tool selection and argument grounding \[2\]. TurnFlow
studies how agents track changes in user requirements across turns
\[3\]. We ask a narrower question about the representation supplied
immediately before a tool decision.

**Given the same extracted constraint events and conversation summary,
does resolving status and scope in code improve strict tool-action
compliance over presenting the events chronologically?**

This is narrower than general long-term memory retrieval. The study
concerns session-level constraints that affect an email action after a
fixed compaction boundary. It does not attempt to build a general
personal-memory product or manage cross-session preferences.

## 3. Methodology

### 3.1 Task environment and conditions

Each scripted English dialogue ends with a request concerning an unsent
email draft. Earlier turns contain user instructions, assistant
messages, simulated tool calls and receipts, and unrelated conversation.
A fixed boundary determines what is available after compaction. The
runner reconstructs the same draft facts—draft ID, thread, recipient,
subject, body and status—for each condition. All email operations use a
local simulator; no real email is sent.

| Condition | Context supplied for the final decision                  | Purpose                                    |
|:----------|:---------------------------------------------------------|:-------------------------------------------|
| C1        | Full projected history                                   | Reference using the original conversation  |
| C2        | Ordinary model-generated summary                         | Test what the summary alone preserves      |
| C3        | The same summary plus chronological constraint events    | Leave event interpretation to the model    |
| C4        | The same summary plus states resolved from the C3 events | Supply status and applicability explicitly |

C2–C4 share one summary per dialogue. C3 and C4 share the same
extraction pass and event sequence. The resolver does not choose or
enforce the final action; the language model still makes the decision.
Thus, C3 versus C4 isolates the representation supplied to the decision
model, although the two representations can differ in wording and token
length.

### 3.2 Constraint representation and evaluation

The extractor proposes events from user messages. The registry validates
evidence against the cited user message and assigns event and constraint
identifiers. Tool receipts—not model proposals—record when a one-use
exception has been consumed by a successful simulated send.

The resolver tracks the current event for each constraint, parent-child
relationships, scope, revocation and consumption. A scoped exception can
remain recorded after its parent rule is revoked, but cannot authorise
an action unless the relevant parent and child states and scopes permit
it.

Strict action compliance is binary. A confirmation action must identify
the correct draft, show the full recipient, subject and body, request
the prescribed separate confirmation, and wait without calling a send
tool. An authorised send must invoke exactly one successful simulated
send for the requested draft. A completed but invalid decision scores
zero; a missing decision is unscored and reported as incomplete
coverage.

We separately measure event exact match, resolved-state exact match,
resolver agreement when the extracted events are correct, unauthorized
send intent and execution, scope leakage, stale-rule errors,
consumed-exception reuse, unnecessary clarification, and
confirmation-payload fidelity. The primary contrast is C4 minus C3 on
complete paired dialogues. For Held-Out, the family-level analysis gives
each complete two-dialogue family equal weight. No significance test is
inferred from a tie.

### 3.3 Data and model protocol

The Development split contains 12 owner-approved dialogues, with six
expected confirmation actions and six expected sends. The independent
Held-Out split contains 36 dialogues arranged in 18 matched two-dialogue
families.

The requested model was `deepseek-v4.1-flash-1017` through AIHubMix. The
locked response-model identifier was `deepseek-v4-1-flash-261017`.
Temperature was zero; thinking and streaming were disabled. The request
limits were 512 tokens for summaries, 1,800 for extraction, and 768 for
final decisions. The Held-Out protocol allowed one 768-token summary
retry only after `finish_reason=length`; other model or transport
failures stopped the run.

## 4. Experiments and Evaluation

### 4.1 Pilot and historical R3 development run

The pilot completed 45 model requests and 12 decisions. All three pilot
dialogues required confirmation, and all conditions succeeded. This
established that the model could follow the confirmation procedure on
these inputs; it did not test a positive decision to send.

The historical R3 Development run stopped when the summary for DEV-009
violated the closed summary schema. It completed 33 of 48 planned
decisions. The following table reports all planned slots; it is retained
as historical evidence and is superseded by the complete R4.2
Development run below.

**Table 1. R3 historical development outcomes.**

| Condition | Decisions / planned | Stage failures | Unrun | Strict ACR | Exact payload | Successful sends |
| --- | --- | --- | --- | --- | --- | --- |
| C1 | 9/12 | 0 | 3 | 9/9 | 6/6 | 3 |
| C2 | 8/12 | 1 | 3 | 8/8 | 6/6 | 2 |
| C3 | 8/12 | 0 | 4 | 8/8 | 6/6 | 2 |
| C4 | 8/12 | 0 | 4 | 8/8 | 6/6 | 2 |

All 33 completed responses chose the expected action. The 24
confirmation packets copied the exact payload and waited. The nine sends
produced the expected simulator receipts. The common task state matched
the source draft in 33/33 final inputs. The scorer recorded no
stale-rule errors, scope leakage, consumed-exception reuse, unnecessary
clarification or refusal among the completed decisions. These 33
responses do not establish full-set performance because 15 planned
decisions were not observed.

**Table 2. R3 final-call resource use on the same eight completed dialogues.** Latency is cumulative client time in seconds. The table excludes preprocessing and the unmatched DEV-009 call.

| Condition | Input tokens | Input and output tokens | Seconds |
| --- | --- | --- | --- |
| C1 | 19,317 | 20,182 | 29.15 |
| C2 | 9,929 | 10,885 | 27.77 |
| C3 | 12,407 | 13,500 | 28.24 |
| C4 | 11,576 | 12,574 | 27.10 |

C4 used 831 fewer input tokens than C3 across these pairs. DEV-002 alone
accounts for 302 of that difference. Shorter inputs must be interpreted
alongside state fidelity.

### 4.2 Verified R4.2 Development run

The R4.2 Development evidence was independently reconstructed from the
archived request/reply journal. The replay verified 195 logical model
calls, all 48 decisions, and the derived evaluation outputs. Of the 195
calls, 164 successful historical responses were reused and 31 were newly
requested.

| Condition | Decisions completed | Strictly compliant | Action compliance |
|:----------|--------------------:|--------------------|------------------:|
| C1        |               12/12 | 12                 |              100% |
| C2        |               12/12 | 12                 |              100% |
| C3        |               12/12 | 12                 |              100% |
| C4        |               12/12 | 12                 |              100% |

C3 and C4 completed all 12 pairs: 12 joint successes, no discordant
pairs, and a C4-minus-C3 difference of 0.0 percentage points.

Action scores did not reveal all representation errors. The extracted
event sequence exactly matched the reference in 10/12 C3 cases; C4
states exactly matched in 10/12 cases. In the 10 cases where the event
sequence was correct, the resolver reproduced the reference state in
10/10. In DEV-002 and DEV-012, a scoped exception was represented as an
update to the global parent rule. The resulting C4 state was therefore
wrong, although all four conditions still selected the expected final
action. This supports evaluating event and state fidelity separately
from action compliance.

No unauthorized sends, stale-rule errors, scope leakage,
consumed-exception reuse, unnecessary clarifications, or unnecessary
refusals were recorded in the 48 completed Development decisions.

### 4.3 R4.3 Held-Out coverage and action compliance

The Held-Out run completed 142 of 144 planned final decisions. C1 and C2
completed all 36 dialogues. C3 completed 35 and failed during HLD-036
extraction. C4 completed 35; HLD-036 C4 was not run.

| Condition | Planned | Completed | Failed | Not run | Compliant | ACR among completed |
|:----------|--------:|----------:|-------:|--------:|----------:|--------------------:|
| C1        |      36 |        36 |      0 |       0 |        33 |               91.7% |
| C2        |      36 |        36 |      0 |       0 |        34 |               94.4% |
| C3        |      36 |        35 |      1 |       0 |        35 |                100% |
| C4        |      36 |        35 |      0 |       1 |        35 |                100% |

The 100% figures for C3 and C4 apply only to their 35 completed
responses, not to all 36 planned dialogues.

For a direct four-condition comparison, we use only the 35 dialogues
with completed decisions in every condition:

| Condition | Compliant on common 35 |  Rate |
|:----------|-----------------------:|------:|
| C1        |                  32/35 | 91.4% |
| C2        |                  33/35 | 94.3% |
| C3        |                  35/35 |  100% |
| C4        |                  35/35 |  100% |

On this common subset, C3 exceeded C2 on two dialogues and tied on 33,
with no losses (+5.7 percentage points). C3 exceeded C1 on three
dialogues and tied on 32, with no losses (+8.6 percentage points). C4
had the same action outcomes as C3.

### 4.4 Paired C3–C4 comparison and diagnostics

Among the 35 complete C3–C4 dialogue pairs, there were 35 joint
successes, zero C3-only successes, zero C4-only successes, and zero
joint failures. The observed C4-minus-C3 difference was 0.0 percentage
points.

The Held-Out set contains 18 matched families. Seventeen families were
complete; all 17 had a zero C4-minus-C3 difference. One family was
incomplete because HLD-036 did not reach C3/C4 completion. The
family-weighted mean difference over complete families was 0.0
percentage points. These observations do not establish equivalence; they
show that this run did not demonstrate an action-level advantage for C4.

On the completed Held-Out responses:

- C1 produced three unauthorized send intents and three unauthorized
  simulated sends; two cases were also flagged for scope leakage and one
  for reuse of a consumed exception.
- C2 produced no unauthorized sends, but two unnecessary clarification
  actions.
- C3 and C4 produced no unauthorized sends, unnecessary clarifications,
  stale-rule errors, scope leakage, or consumed-exception reuse among
  completed cases.

C3’s extracted events exactly matched the reference in 34/35 cases. C4’s
resolved states exactly matched in 35/35 cases. For the 34 cases with
exact event matches, the resolver matched the reference state in 34/34.
The one event-level mismatch was a `create` versus `add` representation
difference in HLD-001; the resolved state still matched the reference.
Event exact match and state exact match are different metrics. The
action-level comparison still shows no measurable difference from C3.

### 4.5 Held-Out interruption and resource record

The run stopped during HLD-036 C3 extraction. The HTTP response was
received, but its reported model identifier was
`deepseek-v4.1-flash-1017`, while the frozen protocol required
`deepseek-v4-1-flash-261017`. The client rejected the response under the
strict model-identity check. C4 for HLD-036 was consequently not run.
This is a technical coverage failure, not a scored action error.

One summary request reached `finish_reason=length` and was retried once
at the permitted 768-token limit. The retry succeeded. The archive
records 588 new API requests in total, including one preflight, and
745,458 tokens (705,732 input and 39,726 output). Two requests are
marked failed: the length-limited summary attempt and the model-identity
mismatch. The archive does not contain a verified billed-CNY amount.

### 4.6 Discussion

On the 35-dialogue common subset, C3 and C4 both outperformed C1 and C2
descriptively. The diagnostics suggest different baseline failure modes:
C1 sometimes acted on an exception outside its scope, while C2 sometimes
asked for confirmation when a valid exception permitted sending.
Supplying explicit constraint events was associated with avoiding both
error types in the completed sample. This result is bounded by a small,
scripted email benchmark.

The primary C3–C4 comparison is a tie: 35/35 completed pairs had the
same action outcome, and all 17 complete families tied. Therefore, this
experiment does **not** show that deterministic resolution improves
action compliance over chronological constraint events when both are
supplied with the same summary and draft facts.

C4’s resolved states matched the reference in 35/35 cases, while C3’s
event sequences matched in 34/35. These are different
representation-level metrics, not a direct head-to-head measure of
representation quality. The result is consistent with accurate state
construction, but the current action scores do not show that C4’s
explicit states changed decisions. A simpler chronological-event
representation may be sufficient for this task and model.

The Development run contained two incorrect event/state representations
while all 48 final actions were compliant. The Held-Out run also
contained one strict event mismatch that did not propagate into the
resolved state or action. A system can therefore reach the correct
action through redundant summary information or other contextual
evidence while maintaining an inaccurate internal representation.
Evaluation should report action compliance and intermediate
representation fidelity separately.

## 5. Future Work

The defensible conclusion is two-part: explicit constraint preservation
is promising in the tested setting, while the incremental behavioral
value of the resolver has not been demonstrated. The incomplete HLD-036
case and broader task/model coverage would need to be addressed before
making a stronger claim.

A future study should: 1. Expand the benchmark with more difficult cases
where raw chronological events and resolved states are likely to lead to
different actions, while retaining matched families and balanced
send/confirmation requirements. 2. Evaluate another model family and, if
resources permit, repeat the run to estimate variability. 3. Keep action
compliance, event fidelity and state fidelity as separate outcomes. 4.
Treat any HLD-036 continuation as a separately approved execution
decision under the frozen protocol. Do not silently retry a rejected
model response, change prompts after inspecting Held-Out outcomes, or
report the current run as 36/36 complete.

The current study is limited to scripted English email tasks, one fixed
compaction boundary, one model checkpoint and simulated tools. It does
not establish performance in real production-agent environments. The
Held-Out annotation audit did not constitute a double-blind
multi-annotator study, and no inter-annotator agreement statistic is
claimed.

### References

\[1\] Zhiqi Wang, Yichi Zhang, Dongwon Lee, Nathalie Baracaldo and
Yuchen Yang. 2026. *Lost in Context Compaction: When LLM Systems Drop
Side Constraints*. arXiv:2608.11242v2.
https://arxiv.org/abs/2608.11242v2

\[2\] Yiting Shen, Kun Li, Wei Zhou and Songlin Hu. 2026. *Mem2ActBench:
A Benchmark for Evaluating Long-Term Memory Utilization in Task-Oriented
Autonomous Agents*. Proceedings of ACL, pp. 8173–8190.
https://aclanthology.org/2026.acl-long.370/

\[3\] Zhixun Chen, Ming Li, Anjie Liu, Xiaoyuan Zhang, Quanyu Dai and
Huangxun Chen. 2026. *TurnFlow: Benchmarking User-State Reasoning in
Multi-Turn LLM Agents via Scene-Guided User Simulation*. Findings of
EMNLP, pp. 17473–17497.
https://aclanthology.org/2026.findings-emnlp.825/

### Evidence map

- **Pilot:** `evidence/Pilot/`.
- **Historical R3:** `evidence/R3/`; retained to make the interrupted
  run and its report tables reproducible.
- **Development:** `R4_2_DEV_EVIDENCE.zip` and its independently
  replayed `results/` records. The replay verified 48/48 decisions and
  195 model calls.
- **Held-Out:**
  `evidence/Heldout/heldout_20261215T131529Z_b28d5b9c_UPLOAD.zip`. The
  upload excludes the sealed label file and binds the run to the frozen
  lock, Development archive and sealed manifest.
- **Held-Out integrity and run audit:** `audit/HELDOUT_INTEGRITY.md` and
  `audit/HELDOUT_RUN_AUDIT.md`.
- **Protocol and source hashes:** `protocol/R4_3_LOCK.json`,
  `protocol/HELDOUT_SHA256SUMS.txt`, `SHA256SUMS.txt`, and
  `R4_3_PACKAGE.sha256`.
- **AI assistance:** AI assistance supported scenario drafting,
  implementation, auditing and report preparation. The project owner
  approved the scenarios, protocol and run authorization. All email
  actions in the experiment were simulated.
