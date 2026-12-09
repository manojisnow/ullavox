# Ullavox hosted delivery pilot

Jira project **ULLVX** drives a bounded Java-backend delivery workflow in this
repository. GitHub Actions hosts the controller, gh-aw/Codex workers, and Linux
validation. No developer laptop is needed after hosted access is configured.
Delivery stays off unless the user sets `DELIVERY_ENABLED=true`.

## Roles and review loop

| Role | Output |
| --- | --- |
| Product analyst | `spec.md`, `decisions.md` |
| Solution designer | `implementation-plan.md` |
| QE planning | `test-plan.md` with AC/TC links |
| Software engineer | Java patch, developer tests, `implementation.md` |
| QE test author | Independent Java tests, `test-authoring.md` |
| QE assessor | `qe-report.md`, `coverage.json` based on real CI evidence |
| Independent peer reviewer | `review.json` using [the review standard](review-standard.md) |

Runtime role instructions live in `.github/workflows/shared/roles/`. The
controller is deterministic Python; role execution and threat detection call
models. The state ledger lives on this repository's `automation/delivery-state`
branch, independently of Budgetor's ledger.

1. Create a small backend issue in ULLVX. Once routing is tested, add `ai-ready`.
   Intake always requires project ULLVX, that label, and a non-completed status.
   One item runs at a time. Requests are snapshotted at intake.
2. Analyst, designer, and QE planner write to `delivery/plan/ULLVX-N`. The
   planning PR contains `docs/work-items/ULLVX-N/` for human review.
3. Submit **Request changes** to start a bounded revision. Ordinary comments
   alone do not trigger paid work; include them in a decisive review.
4. Approve the current planning revision and merge it. The controller validates
   that exact baseline before spending on implementation. A failed baseline stops
   the flow rather than asking an agent to repair unrelated failures.
5. The engineer opens a draft implementation PR on `delivery/implement/ULLVX-N`.
   The independent QE adds missing tests. Secret-free Linux CI runs Maven verify,
   then QE assessment and peer review consume the recorded evidence.
6. Review code and evidence, complete disclosed manual checks, and comment
   `/qe-signoff <full-current-SHA>`. Human code approval and QE signoff must match
   the current code SHA. Mark the draft ready and merge after those gates pass.

The controller appends deduplicated milestone comments to GitHub and Jira.
Jira transitions are requested by status name: In Progress, In Review,
In Validation, Done. Blocked work stays in its current lane with an explanation.
ACLI does not expose the old adapter's custom issue-property operation, so the
state ledger and linked comments hold detailed progress. No REST fallback is used.

## Java scope and evidence

Agents may change only Java files in `backend/chatapp/src/main/java/` and
`backend/chatapp/src/test/java/`. QE test authors may change only the latter.
Frontend, POM, resource, migration, dependency, workflow and configuration changes
need a separate human-reviewed change. Start with a feature that fits this scope.

Validation uses JDK 25 and `mvn clean verify` from `backend/pom.xml` on Ubuntu.
Existing JUnit/Mockito and container-backed tests remain enabled. New acceptance
tests should mock model and search responses; they must not require live Ollama
or paid model calls. This pilot does not attest browser UI behavior or Docker
release readiness. The repository's existing full CI remains separate.

A successful Maven exit and complete JUnit XML are both required. Empty,
inconsistent, duplicate, malformed and symlinked reports cannot pass. Proposed
results must preserve every passing baseline case. The baseline cache is tied
to the exact source SHA and Java validation profile. Failed/partial runs never
become green evidence, and no Java build/test failure automatically retries.

CI attaches a compact JSON report for 30 days and JUnit XML, Maven logs and quality
reports for 7 days. gh-aw retains its execution artifacts for 14 days. Archive
important evidence before it expires.

## Recovery and costs

See [cost controls](cost-controls.md) and [setup](setup.md). The inherited pilot
limits are twelve AI tasks, two revision rounds, six CI job reservations and
500 framework AI credits per work item. Credits are a framework allowance, not a
provider invoice or guaranteed feature cost. A task reserves 125 credits before
its agent/detection runs; verified usage replaces that reservation afterward.

On a blocked item, inspect evidence and use the controller's explicit `resume`
action with its Jira key. Active runs are reattached, not redispatched. Saved
verified outputs can be recovered without a second model call. `adopt-baseline`
accepts a reviewed current-main test/infrastructure repair without changing
approved product scope. `recover-planning` recovers an already-accounted planning
result. Neither operation resets budgets. `close` ends inactive work without delivery.

CI slots are reserved before dispatch. Proven queue failures with zero assigned
runners, zero steps and zero artifacts can release a reservation once, with an
audit trail. Executed, partial or ambiguous jobs retain their slots. Recovery
never starts another job automatically. `release-ci-reservations` takes a blocked
Jira key and up to five comma-separated run IDs; `resume` remains a separate action.

Polling runs every two hours; GitHub review/completion events reconcile sooner.
No external Jira webhook or paid Jira automation rule is required.
