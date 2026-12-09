# Configure the Ullavox delivery pilot

Merge the workflow PR after reviewing its checks. Configure access directly in
GitHub and Atlassian. Do not copy secret values into Jira, PRs or chat. Nothing in
this port initiates Jira login or imports Budgetor's credentials or state.

## Jira project and board

Use `classicnemo.atlassian.net`, project **ULLVX**. The project owns the issues;
the board is a view of them. A separate board alone does not isolate routing.
Create statuses/transitions named **In Progress**, **In Review**, **In Validation**
and **Done**, alongside To Do. The configured Jira account needs permission to
browse ULLVX issues, add comments and transition them. A paid automation rule is
not needed for this polling design.

## Hosted Atlassian CLI

The user-owned setup point is `.github/actions/delivery-jira-access/action.yml`.
It currently checks for an installed, authenticated `acli` and fails closed if
access is unavailable. Before enabling delivery, supply the CLI installation and
per-run authentication steps in that action yourself, following Atlassian's
[official CI guide](https://developer.atlassian.com/cloud/acli/guides/use-acli-on-ci/).
Do not put credential values in that file. Reference secrets configured directly
in repository settings; `JIRA_API_TOKEN` and `JIRA_USER_EMAIL` can retain their
existing names if your setup uses them.

GitHub-hosted jobs start on fresh runners. Your setup executes once per controller
job, before Jira work; it cannot depend on a laptop's CLI session. Authentication
belongs to this configured CLI, not to the Python adapter. The Python controller
only calls work-item search/view/comment/transition commands. There is no custom
HTTP authentication, token exchange or alternative credential route.

ACLI remains supported, although Atlassian now recommends Teamwork Graph CLI for
new tooling. This pilot uses the documented ACLI work-item interface; changes to
that interface should be reviewed and tested before upgrading it.

## GitHub and model access

Install a repository-scoped GitHub App on **ullavox**. You can extend the existing
delivery App's selected repositories yourself, or configure a separate App. It
needs Contents, Pull requests, Issues and Actions read/write permissions. Its
installation token is issued internally by the standard GitHub App action.
Configure the following directly in Ullavox's repository settings:

| Kind | Name | Purpose |
| --- | --- | --- |
| Secret | `DELIVERY_APP_PRIVATE_KEY` | Configured GitHub App action |
| Secret | `CODEX_API_KEY` | gh-aw model gateway; `OPENAI_API_KEY` is an optional generated fallback, not an additional required key |
| Variable | `DELIVERY_APP_CLIENT_ID` | GitHub App client ID |
| Variable | `DELIVERY_APP_SLUG` | App slug without `[bot]` |
| Variable | `DELIVERY_APPROVERS` | Comma-separated human GitHub logins allowed to approve/resume/sign off |
| Variable | `GH_AW_DEFAULT_MAX_AI_CREDITS` | `100` per agent task |
| Variable | `GH_AW_DEFAULT_DETECTION_MAX_AI_CREDITS` | `25` per detection task |
| Variable | `JIRA_DELIVERY_JQL` | Optional extra predicates, initially `key = ULLVX-1`; omit ORDER BY |
| Variable | `DELIVERY_ENABLED` | Leave unset or `false` until setup is complete |

These are repository-specific settings. Budgetor's settings are not automatically
available in Ullavox. Only the controller gets App/Jira access. Model roles have
no Jira credentials or publishing token. Java validation jobs receive no App,
Jira or model secrets. The user-managed Jira action is the only place to configure
Jira authentication; its secret references depend on your chosen setup.

## Enable one issue deliberately

1. Confirm the port's contract checks and the repository's existing Java CI pass.
2. Finish the hosted ACLI setup above. Add one small Java-backend issue in ULLVX.
   Initially leave `ai-ready` off and restrict JQL to that issue key.
3. Set `DELIVERY_ENABLED=true` yourself and run **Ullavox delivery controller**
   on **main**, action `reconcile`. With no matching ready issues, this checks
   connectivity without starting paid model work.
4. After that succeeds, add `ai-ready` and reconcile again. This starts planning.
   Review the planning PR before authorizing implementation.

Merging this PR does not configure credentials, enable delivery or dispatch an
agent. Existing repository CI still runs normally. An offline test pass proves
controller contracts, not live Jira access or a completed agent delivery cycle.
