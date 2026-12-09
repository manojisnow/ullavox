# Delivery cost controls

Model usage and GitHub runner usage are separate. Controller state updates,
Jira commands and GitHub comments make no model calls.

| Control | Effect |
| --- | --- |
| Ubuntu validation, Java backend scope | Removes macOS, signing and simulator dependencies |
| Cached Maven dependencies | Avoids downloading unchanged dependencies on every validation |
| One `clean verify` invocation, ten-minute process limit | Builds and tests once; preserves Maven and quality gates |
| Baseline preflight and exact-SHA/profile cache | Stops unrelated baseline failures before implementation spend; reuses proven baseline |
| No automatic Maven failure retry | A failing build/test/timeout needs inspection and explicit recovery |
| Concise role outputs, bounded source snapshots, role-specific evidence | Reduces repeated context and oversized documents |
| Scoped planning revisions | QE-only or design-only comments avoid rerunning unaffected upstream roles |
| Current-SHA approvals and signoff | Prevents reuse of obsolete review/evidence |
| Verified usage by task, reserve before dispatch | Avoids ambiguous dispatches spending twice |
| Queue reservation recovery | Releases only proven unstarted jobs, once; does not reset executed-job accounting |
| Two-hour fallback polling and event reconciliation | Avoids frequent empty controller runs |
| Short raw-artifact retention | Limits long-lived large evidence artifacts |

Threat detection remains on. Peer review uses `ullavox-pr-review-v1`: evidenced
P1/P2 defects block; at most two P3 observations are nonblocking. Style preferences
do not trigger paid revision loops. Required existing Maven style/quality checks
still apply to changes.

The initial inherited limits remain 12 AI tasks, 2 revision rounds, 6 CI jobs and
500 framework AI credits per item. These ceilings are not a prediction of cost.
The workflow does not raise billing limits or provider budgets. Inspect per-task
agent/detection usage and actual provider billing after the first feature.
