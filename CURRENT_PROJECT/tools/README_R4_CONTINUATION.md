# R4 Continuation Patch

This is an overlay patch for the existing `Team98_R4_WORK_PACKAGE`.
It does **not** modify any locked R4 source file, prompt, schema, model setting,
approved label, protocol, or held-out file.

## Why this exists

The original R4 clean run stopped during DEV-008 / C3 extraction after:
- 116 successful model calls, including the successful preflight;
- 115 successful experiment calls;
- one failed DEV-008 C3 extraction transport request;
- 30/48 completed final decisions.

The original incomplete run is preserved and never modified.

## What the continuation does

- Replays the 116 successful source responses locally, without API requests.
- Verifies the old failed request is exactly the next expected DEV-008 C3 extraction request.
- Reissues that failed request once.
- Continues the remaining frozen Development run.
- Caps new API requests at 79:
  - 4 compaction
  - 57 extraction (including the one retry)
  - 18 final decisions
- Keeps the same model, prompts, schemas, settings, approved labels, and R4 lock.
- Does not access or run Held-out.
- Does not use Ollama.
- Makes no automatic retries.
- Archives the original incomplete run inside the continuation result.

The combined full-generation evidence is explicitly labelled with continuation lineage.
It must not be described as a fresh uninterrupted run. The original failed attempt
remains preserved in `source_incomplete_run.zip` and `recovery_attempts.jsonl`.

## Install

Extract this patch into the **existing package root**:

`D:\HKU\R4\Team98_R4_WORK_PACKAGE`

Allow the `CURRENT_PROJECT\tools` folder to merge. No existing file should be overwritten.

## Step 1 — Offline plan only

From the package root, run:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\CURRENT_PROJECT\tools\RUN_R4_CONTINUATION.ps1"
```

This performs release/hash checks and an exact offline replay of the incomplete source run.
It does not ask for an API key and does not send any network request.

Expected plan:
- 116 successful calls to replay;
- 30/48 decisions already completed;
- at most 79 new API requests;
- one retry of the failed DEV-008 C3 extraction;
- 4 compaction + 57 extraction + 18 final-decision calls.

If the source run cannot be verified exactly, the script stops before any API request.

## Step 2 — Execute only after reviewing the plan

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\CURRENT_PROJECT\tools\RUN_R4_CONTINUATION.ps1" -Execute
```

The script asks for the exact phrase:

`APPROVE R4 CONTINUATION 79`

Only after that does it request the AIHubMix API key using hidden input.

The key is not written to the package or logs. The script removes it from the process
environment when finished.

## Output

A new folder and ZIP are created under:

`runs\continuation_<timestamp>_<id>`

The source `runs\clean_...` folder is not changed.

A successful run should report:
- `R4 CONTINUATION VERIFIED`
- 116 replayed successful calls
- 79 new API requests
- 48/48 completed decisions

If a new request fails, the run stops without automatic retry and creates an
`INCOMPLETE` result ZIP for inspection.

## Important

Do not run `RUN_DEV12.ps1 -ReviewAndRun` or `RUN_DEV12.ps1 -Recover` for this continuation.
The existing `-Recover` mode replays historical R3 calls; it is not this R4 continuation.
