# Ullavox PR review standard v1

The delivery peer reviewer applies `ullavox-pr-review-v1`. Its runtime
instructions live in `.github/workflows/shared/roles/reviewer.md`; the trusted
collector checks the report version and structure in `Scripts/delivery/core.py`.
This governs the delivery reviewer, not separately configured GitHub/Copilot
review services or human approvals.

## Review basis

Review the current implementation SHA against the approved spec, decisions,
implementation/test plans, current CI evidence, and QE assessment. Inspect the
diff and affected dependencies. Assess required behavior, regressions, money and
locale correctness, Java concurrency/transaction isolation, API validation/error handling,
stored-data/sync integrity, privacy, and meaningful verification.

QE owns the complete AC-to-test assessment. The peer reviewer checks its evidence
and investigates gaps or contradictions without duplicating that entire report.
Disclosed manual cases still require human QE signoff. Nothing in an agent
report substitutes for the owner's code approval or authorizes a merge.

## Finding threshold

| Priority | Meaning | Action |
| --- | --- | --- |
| P1 | Crash, data loss/corruption, security/privacy exposure, broken core flow | Request changes |
| P2 | Demonstrable required-behavior gap, regression, incorrect result, concurrency defect, or required verification gap | Request changes |
| P3 | Minor evidenced issue outside required behavior | Nonblocking observation; at most two |

A finding needs a current file/line, a trigger or reproduction, observable
impact, and a focused correction. State what the code does and which approved
behavior or invariant it violates. Report each defect once. There is no finding
quota. Do not invent requirements or spend revision rounds on style preferences,
optional abstractions, unrelated cleanup, or speculative concerns.

Pass means no evidenced blocking defect remains and required context is current
and adequate. Missing critical context produces a blocked verdict with the exact
missing evidence or decision. A green test count alone does not establish a pass.

## Report and automation

`review.json` identifies the standard version and source SHA, verdict, summary
(80 words maximum), P1/P2 `findings`, and optional P3 `observations`. Each item
has a supported Java path, positive current line, priority, and message
(100 words maximum). A passing report has no blocking findings. Request changes
requires at least one. P3 observations remain visible without automatically
starting paid engineer/test/review work.

The controller publishes the standard version with the review. Existing SHA,
CI, QE, approval, signoff, budget, and revision gates remain in force. Changes
to the rubric are reviewed runtime changes and receive a new version when the
blocking or evidence requirements change.
