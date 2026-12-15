# GitHub Publication Scope and Safety Check

Audit scope: the exact consolidated `Team98_R4_WORK_PACKAGE.zip`
prepared on 15 December 2026.

## Findings

- The package and its nested ZIP archives were recursively inspected
  (546 files including nested archive members).
- No OpenAI-style API key, GitHub token, GitHub fine-grained PAT, or
  bearer-token pattern was found.
- The only generic secret-pattern match was the explicit test
  placeholder `FAKE-KEY-for-offline-regression-only` in an offline unit
  test; it is not a credential.
- Eight nested `labels.approved.jsonl` copies were found. All contain
  only Development episode IDs `DEV-001` through `DEV-012`; no Held-Out
  (`HLD-*`) label file was found.
- The Held-Out upload at
  `evidence/Heldout/heldout_20261215T131529Z_b28d5b9c_UPLOAD.zip`
  excludes the sealed labels and source dialogues.
- The original archives are retained unchanged for evidence integrity.

## Publication recommendation

The project may be pushed as a repository after the owner reviews the
repository visibility and the course’s sharing requirements. Start with
a private repository. If a public link is required, make the repository
public only after confirming that public release of the Development
examples, raw model outputs, and project implementation is permitted.

The current report does not contain a GitHub URL because the repository
has not yet been created and the first push has not been verified.
