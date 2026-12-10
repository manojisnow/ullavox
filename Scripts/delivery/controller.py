"""Deterministic, event-reconciled delivery controller. Never executes agent code."""

import json
import hashlib
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid

from ci_reservations import checkpoint as ci_checkpoint, unstarted_proof
from planning import clean_main_merges

from core import (CI_PROFILE, CI_JAVA, DeliveryError, DOCS, GitHub, Jira, STATE_BRANCH, WORKFLOW, adf_text,
                  approved_review, clean_detection, commit_sha, issue_key, new_task,
                  patch_paths, require, safe_text, validate_documents, validate_plan_coverage)


def planning_revision_role(key, reviews, comments):
    # Unscoped prose is never guessed at: retain the full planning chain.
    scoped = {'', 'see inline comments', 'see inline comments.', 'please address the inline comments.'}
    if not comments or any(r.get('body', '').strip().lower() not in scoped for r in reviews):
        return 'analyst'
    paths = {c.get('path') for c in comments}
    prefix = 'docs/work-items/' + key + '/'
    if paths == {prefix + 'test-plan.md'}:
        return 'qe-strategy'
    if paths <= {prefix + 'implementation-plan.md', prefix + 'test-plan.md'}:
        return 'designer'
    return 'analyst'


class Controller:
    def __init__(self, gh=None, jira=None):
        self.gh = gh or GitHub()
        self.jira = jira or Jira()
        self.control = self.gh.main()
        self.approvers = set(os.environ.get('DELIVERY_APPROVERS', 'manojisnow').split(','))
        self.approvers = {a.strip() for a in self.approvers if a.strip()}
        self.app = os.environ.get('DELIVERY_APP_SLUG', '') + '[bot]'
        raw = self.gh.content('state.json', STATE_BRANCH, optional=True)
        self.state = json.loads(raw) if raw else {'version': 1, 'items': {}}
        require(self.state['version'] == 1, 'Unsupported delivery state version')
        self.saved_state = json.dumps(self.state, sort_keys=True)

    def save(self, extra=None):
        serialized = json.dumps(self.state, sort_keys=True)
        if serialized == self.saved_state and not extra:
            return
        files = {'state.json': json.dumps(self.state, indent=2) + '\n'}
        files.update(extra or {})
        self.gh.commit_files(STATE_BRANCH, files, 'Record hosted delivery progress')
        self.saved_state = serialized

    def allowed(self, login):
        if login not in self.approvers:
            return False
        permission = self.gh.get('collaborators/' + login + '/permission')['permission']
        return permission in ('admin', 'maintain', 'write')

    def authorized_reviews(self, number):
        reviews = self.gh.pages('pulls/' + str(number) + '/reviews')
        permitted = {r.get('user', {}).get('login') for r in reviews
                     if r.get('user', {}).get('type') == 'User'
                     and self.allowed(r.get('user', {}).get('login'))}
        return reviews, permitted

    def block(self, record, reason):
        reason = reason.encode()[:3000].decode(errors='ignore')
        if record['status'] != 'blocked':
            record['blocked_stage'] = record['status']
        if record.get('task'):
            record['resume_role'] = record['task']['role']
        record['status'] = 'blocked'
        record['blocked_reason'] = safe_text(reason, 4000)
        record.pop('task', None)
        self.save()
        number = record.get('code_pr') or record.get('plan_pr')
        if number:
            self.gh.comment(number, 'status', 'Automation paused: ' + reason +
                '\n\nResolve the cause, then use Actions → Ullavox delivery controller → Run workflow '
                'with this Jira key and action `resume`. No automatic paid retries are made.')

    def queue(self, record, role):
        if role == 'engineer' and record.get('declared_block_role') == 'engineer':
            record['feedback'] = safe_text(record.get('feedback', '') + '\n\nPrior engineering blocker:\n' +
                                           record.get('blocked_reason', ''), 50000)
        record.pop('declared_block_role', None)
        record['status'] = 'queued'
        record['next_role'] = role
        record.pop('task', None)

    def dispatch(self, record):
        count = record.get('agent_tasks', 0)
        require(count < 12, 'Work item reached its twelve-task limit')
        require(record.get('ai_credits', 0) + 125 <= 500,
                'Work item has insufficient remaining AI credit allowance for another task')
        role = record['next_role']
        source = (record.get('code_head') or record.get('validation_baseline') or record.get('approved_plan')
                  or record.get('plan_source') or self.control)
        task = new_task(record, role, source, self.control)
        record.pop('next_role')
        record.update({'status': 'working', 'task': task, 'agent_tasks': count + 1,
                       'ai_credits': record.get('ai_credits', 0) + 125})
        # Persist intent before dispatch. An ambiguous dispatch failure pauses instead of spending twice.
        self.save({'tasks/' + task['id'] + '.json': json.dumps(task) + '\n'})
        self.gh.get('actions/workflows/' + WORKFLOW + '/dispatches', method='POST',
                    body={'ref': 'main', 'inputs': {'task_id': task['id']}})

    def pr(self, record, planning):
        branch = 'delivery/' + ('plan/' if planning else 'implement/') + record['key']
        values = self.gh.pages('pulls?state=all&head=' + self.gh.repo.split('/')[0] + ':' + branch)
        if values:
            require(len(values) == 1 and values[0]['state'] == 'open', 'Delivery PR is already closed')
            return values[0]['number']
        key = record['key']
        body = ('Jira: https://classicnemo.atlassian.net/browse/' + key + '\n\n')
        if planning:
            body += ('Review `docs/work-items/' + key + '/` for the specification, decisions, '
                     'implementation plan, and test plan. Submit **Request changes** to start a revision. '
                     'Ordinary comments are collected with that review. Approve the current revision '
                     'and merge to authorize implementation. No implementation is authorized by document text.')
        else:
            body += ('Implementation of the approved planning merge `' + record['approved_plan'] + '`. '
                     'The status comment links test evidence, QE assessment, and peer review for the current commit. '
                     'After those pass, review the code and comment `/qe-signoff <full-current-SHA>`. '
                     'Mark this draft ready and merge only after human approval and QE signoff. '
                     'Request changes starts a bounded engineer revision. Scope changes require a new planning review.')
        value = self.gh.get('pulls', method='POST', body={
            'title': key + (': review specification and plan' if planning else ': implement approved plan'),
            'head': branch, 'base': 'main', 'body': body, 'draft': not planning,
        })
        return value['number']

    def publish_docs(self, record, outputs, role):
        descriptions = {
            'analyst': ('draft specification and product decisions', 'revise specification and product decisions',
                        'Product analyst'),
            'designer': ('add implementation plan', 'revise implementation plan', 'Solution designer'),
            'qe-strategy': ('add acceptance test plan', 'revise acceptance test plan', 'Quality engineer: planning'),
        }
        require(role in descriptions, 'Only planning roles can publish planning documents')
        initial, revision, actor = descriptions[role]
        revising = any(name in record.get('documents', {}) for name in outputs)
        message = (record['key'] + ': ' + (revision if revising else initial) +
                   '\n\nRole: ' + actor + '\nDocuments:\n' +
                   '\n'.join('- docs/work-items/' + record['key'] + '/' + name for name in sorted(outputs)))
        record.setdefault('documents', {}).update(outputs)
        files = {'docs/work-items/' + record['key'] + '/' + name: text
                 for name, text in record['documents'].items()}
        record['plan_head'] = self.gh.commit_files('delivery/plan/' + record['key'], files,
            message, base=record['plan_source'])

    def apply_patch(self, record, task, patch, documents):
        branch = 'delivery/implement/' + record['key']
        files = {}
        if patch:
            paths = patch_paths(patch, task['role'] == 'qe-tests')
            # Build a scratch index using blobs read through the App. No checkout, hooks, build, or agent script.
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                subprocess.run(['git', 'init', '--quiet', folder], check=True, capture_output=True)
                for path in paths:
                    text = self.gh.content(path, task['source_sha'], optional=True)
                    if text is not None:
                        target = root / path
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_text(text)
                result = subprocess.run(['git', '-C', folder, 'apply', '--whitespace=nowarn', '-'],
                                        input=patch.encode(), capture_output=True)
                require(result.returncode == 0, 'Patch cannot be applied to its assigned source revision')
                for path in paths:
                    target = root / path
                    require(target.is_file() and not target.is_symlink(),
                            'Deleting source files requires human handling in this pilot')
                    files[path] = safe_text(target.read_text(), 500000)
        files.update({'docs/work-items/' + record['key'] + '/' + name: text
                      for name, text in documents.items()})
        head = self.gh.branch(branch)
        if head and head['object']['sha'] != task['source_sha']:
            # Recover a publication that reached GitHub before its ledger save.
            published = head['object']['sha']
            commit = self.gh.get('git/commits/' + published)
            require([p['sha'] for p in commit['parents']] == [task['source_sha']]
                    and all(self.gh.content(path, published) == text for path, text in files.items()),
                    'Implementation branch changed while the agent was working')
            comparison = self.gh.get('compare/' + task['source_sha'] + '...' + published)
            require({f['filename'] for f in comparison['files']} <= set(files),
                    'Published commit contains unrelated changes')
            tree = self.gh.get('git/trees/' + commit['tree']['sha'] + '?recursive=1')
            require(not tree.get('truncated') and all(any(t['path'] == path and t['mode'] == '100644'
                    for t in tree['tree']) for path in files), 'Published files must remain regular files')
            record['code_head'] = published
        else:
            record['code_head'] = self.gh.commit_files(branch, files,
                record['key'] + ': ' + ('add acceptance tests' if task['role'] == 'qe-tests' else 'implement approved backend change') +
                '\n\nChanged files:\n' + '\n'.join('- ' + path for path in sorted(files)), base=task['source_sha'])
        record.pop('ready_head', None)

    def cached_baseline(self, record):
        value = record.get('baseline_evidence', {})
        report = value.get('report', {})
        return (report.get('source_sha') == record.get('validation_baseline', record.get('approved_plan'))
                and report.get('profile') == CI_PROFILE and report.get('java') == CI_JAVA
                and self.valid_ci_pass(report))

    @staticmethod
    def valid_ci_pass(report):
        return (report.get('status') == 'pass' and type(report.get('passed')) is int
                and report['passed'] > 0 and report.get('failed') == 0
                and report.get('java') == CI_JAVA
                and isinstance(report.get('tests'), list)
                and len(report['tests']) == report['passed'] + report.get('skipped', 0)
                and sum(t.get('result') == 'Passed' for t in report['tests']) == report['passed']
                and all(t.get('result') in ('Passed', 'Skipped') for t in report['tests']))

    def start_ci(self, record, preflight=False, retry=False):
        mode = 'baseline' if preflight else 'proposed' if self.cached_baseline(record) else 'compare'
        jobs = 2 if mode == 'compare' else 1
        consumed = record.get('ci_jobs', record.get('ci_runs', 0) * 2)
        require(consumed + jobs <= 6, 'Six validation jobs reached; review runner usage before continuing')
        record['ci_jobs'] = consumed + jobs
        record['ci_runs'] = record.get('ci_runs', 0) + 1
        record['status'] = 'validating'
        record['ci_head'] = record.get('code_head', record['approved_plan'])
        record['ci_id'] = uuid.uuid4().hex
        record['ci_control_sha'] = self.control
        record['ci_mode'] = mode
        record['ci_phase'] = 'preflight' if preflight else 'implementation'
        record.setdefault('ci_reservations', {})[record['ci_id']] = ci_checkpoint(record)
        if not retry:
            record['ci_retries'] = 0
        self.save()
        self.gh.get('actions/workflows/delivery-ci.yml/dispatches', method='POST', body={
            'ref': 'main', 'inputs': {'issue_key': record['key'], 'source_sha': record['ci_head'],
                                    'baseline_sha': record.get('validation_baseline', record['approved_plan']),
                                    'check_id': record['ci_id'], 'validation_mode': mode},
        })

    def accept_worker(self, record, run, accounted=False):
        task = record['task']
        require(run['conclusion'] == 'success', 'Agent run failed; inspect Actions before an explicit resume')
        require(run['head_sha'] == task['control_sha'] and run['head_branch'] == 'main'
                and run['actor']['login'] == self.app and run['path'] == '.github/workflows/' + WORKFLOW,
                'Worker run provenance did not match the controller task')
        detection = self.gh.artifact(run['id'], 'detection', ['detection_result.json', 'detection_usage.json'])
        require(clean_detection(json.loads(detection.get('detection_result.json', '{}'))),
                'Threat detection did not explicitly clear all three checks')
        usage = self.gh.artifact(run['id'], 'usage', ['agent_usage.json'])
        costs = [json.loads(usage.get('agent_usage.json', '{}')).get('ai_credits'),
                 json.loads(detection.get('detection_usage.json', '{}')).get('ai_credits')]
        require(all(type(v) in (float, int) and math.isfinite(v) and v >= 0 for v in costs),
                'Usage evidence is missing; stop rather than bypass the work item allowance')
        raw = self.gh.artifact(run['id'], 'delivery-result-' + str(run['id']) + '-' + str(run['run_attempt']),
                               ['result.json'])
        value = json.loads(raw['result.json'])
        require(all(value.get(k) == task[k] for k in ('id', 'key', 'role', 'source_sha', 'control_sha')),
                'Worker output does not match the active task')
        role, docs = task['role'], value['documents']
        require(set(docs) == set(DOCS[role]), 'Unexpected role deliverable')
        validate_documents(role, docs)
        require(role in ('engineer', 'qe-tests') or not value.get('patch'), 'Read-only role supplied a patch')
        if role == 'qe-strategy':
            validate_plan_coverage(record['documents']['spec.md'], docs['test-plan.md'])
        accounted = accounted or any(t['id'] == task['id'] for t in record.get('completed_tasks', []))
        if accounted:
            require(record.get('completed_tasks', [])[-1] == {'id': task['id'], 'role': role, 'run': run['id']},
                    'Recovery must match the already-accounted task')
        else:
            record['ai_credits'] = record.get('ai_credits', 0) - 125 + sum(costs)
            record.setdefault('completed_tasks', []).append({'id': task['id'], 'role': role, 'run': run['id']})
        record['pending_worker'] = {'task': task, 'run': run['id']}
        record.setdefault('usage_by_task', {})[task['id']] = {
            'role': role, 'run': run['id'], 'agent_ai_credits': costs[0], 'detection_ai_credits': costs[1]}
        self.save()
        record.pop('task', None)
        if role in ('analyst', 'designer', 'qe-strategy'):
            self.publish_docs(record, docs, role)
            if role == 'qe-strategy':
                record['plan_pr'] = self.pr(record, True)
                record['status'] = 'planning-review'
                self.gh.comment(record['plan_pr'], 'status', 'Planning is ready for human review. '
                                'Approve and merge this revision to authorize implementation.')
            else:
                self.queue(record, 'designer' if role == 'analyst' else 'qe-strategy')
        elif role in ('engineer', 'qe-tests'):
            if role == 'engineer' and not value.get('patch'):
                require('Status: Blocked' in docs['implementation.md'], 'Engineer supplied no implementation')
                record.pop('pending_worker', None)
                record['resume_role'] = 'engineer'
                record['declared_block_role'] = 'engineer'
                self.block(record, docs['implementation.md'][:3000])
                return
            self.apply_patch(record, task, value.get('patch', ''), docs)
            record['code_pr'] = self.pr(record, False)
            if role == 'engineer':
                self.gh.comment(record['code_pr'], 'engineering-update',
                                'Engineering update for `' + record['code_head'] + '`\n\n' + docs['implementation.md'])
                self.queue(record, 'qe-tests')
            else:
                self.start_ci(record)
        elif role == 'qe-assess':
            report = json.loads(docs['coverage.json'])
            require(report.get('source_sha') == record['code_head'], 'QE report refers to an outdated commit')
            criteria = re.findall(r'^### (AC-[1-9][0-9]*):', record['documents']['spec.md'], re.M)
            require(isinstance(report.get('criteria'), dict) and set(report['criteria']) == set(criteria),
                    'QE report must account for every acceptance criterion')
            record['qe'] = report
            self.gh.comment(record['code_pr'], 'qe', docs['qe-report.md'])
            if report['verdict'] == 'pass':
                require(all(v in ('automated-pass', 'manual-required') for v in report['criteria'].values()),
                        'Passing QE report includes an uncovered or failed criterion')
                self.queue(record, 'reviewer')
            elif report['verdict'] == 'changes_requested':
                self.revise(record, docs['qe-report.md'])
            else:
                self.block(record, 'QE assessment needs human input. See the QE comment.')
        else:
            report = json.loads(docs['review.json'])
            require(report.get('source_sha') == record['code_head'], 'Peer review refers to an outdated commit')
            record['peer'] = report
            self.gh.comment(record['code_pr'], 'peer-review', 'Peer review for `' + record['code_head'] + '`\n\n' +
                'Standard: `' + report['standard_version'] + '`\n\n' + report['summary'] + '\n\n' +
                '\n'.join(f['priority'] + ' ' + f['path'] + ':' + str(f['line']) + ' ' + f['message']
                          for f in report['findings']) +
                ('\n\nNonblocking observations:\n' + '\n'.join(
                    'P3 ' + f['path'] + ':' + str(f['line']) + ' ' + f['message'] for f in report['observations'])
                 if report.get('observations') else '') + '\n\nVerdict: ' + report['verdict'])
            if report['verdict'] == 'pass':
                record.update({'status': 'implementation-review', 'ready_head': record['code_head']})
                self.gh.comment(record['code_pr'], 'status', 'CI, QE assessment, and peer review completed for `' +
                    record['code_head'] + '`.\n\nEvidence: ' + record['evidence']['url'] +
                    '\n\nHuman code review and QE signoff are still required. Complete manual cases in the QE '
                    'report, then comment `/qe-signoff ' + record['code_head'] + '`. Mark the draft ready to merge.')
            elif report['verdict'] == 'changes_requested':
                self.revise(record, json.dumps(report))
            else:
                self.block(record, 'Peer review needs human input. See the peer-review comment.')
        record.pop('pending_worker', None)
        self.save()

    def revise(self, record, feedback, planning=False, start_role='analyst'):
        if not planning and record['status'] == 'queued' and record.get('next_role') == 'engineer':
            record['feedback'] = safe_text(record.get('feedback', '') + '\n\n' + feedback, 50000)
            return
        rounds = record.get('revisions', 0) + 1
        require(rounds <= 2, 'Two automatic revision rounds reached; human intervention required')
        record['revisions'] = rounds
        record['feedback'] = safe_text(feedback, 50000)
        self.queue(record, start_role if planning else 'engineer')

    def accept_ci(self, record, run):
        require(run['head_sha'] == record.get('ci_control_sha', self.control) and run['head_branch'] == 'main'
                and run['actor']['login'] == self.app and run['path'] == '.github/workflows/delivery-ci.yml',
                'CI run provenance did not match the controller')
        mode = record.get('ci_mode', 'compare')
        baseline = record.get('validation_baseline', record['approved_plan'])
        reports = {}
        if mode == 'proposed':
            require(self.cached_baseline(record), 'Cached baseline is missing or outdated; rerun baseline validation')
            reports['baseline'] = record['baseline_evidence']['report']
        for kind, sha in (('baseline', baseline), ('proposed', record['ci_head'])):
            if mode != 'compare' and kind != mode:
                continue
            value = self.gh.artifact(run['id'], 'delivery-ci-report-' + kind + '-' + str(run['id']) + '-' +
                                     str(run['run_attempt']), ['summary.json'])
            report = json.loads(value['summary.json'])
            require(report.get('source_sha') == sha and report.get('mode') == kind
                    and report.get('check_id') == record['ci_id'],
                    'CI evidence has an unexpected source revision')
            require(not record.get('ci_control_sha') or report.get('profile') == CI_PROFILE,
                    'CI evidence uses a different toolchain/profile')
            require(not record.get('ci_control_sha') or report.get('status') != 'pass' or report.get('java') == CI_JAVA,
                    'Passing CI evidence does not use the pinned Java version')
            reports[kind] = report
        values = list(reports.values())
        record['evidence'] = {'run': run['id'], 'url': 'https://github.com/' + self.gh.repo +
                              '/actions/runs/' + str(run['id']), 'reports': values,
                              'source_sha': record['ci_head'],
                              'baseline_url': record.get('baseline_evidence', {}).get('url')}
        number = record.get('code_pr') or record.get('plan_pr')
        if number:
            self.gh.comment(number, 'evidence', 'Test evidence for `' + record['ci_head'] + '`\n\n' +
                        record['evidence']['url'] + '\n\n' + '\n'.join(
                            r['mode'] + ': ' + str(r.get('passed', 0)) + ' passed, ' +
                            str(r.get('failed', 0)) + ' failed, ' + str(r.get('skipped', 0)) + ' skipped; ' +
                            r.get('status', 'missing') + '\n' + r.get('reason', '') + '\n' +
                            '\n'.join((r.get('build_errors', []) + r.get('quality_errors', []))[:6]) for r in values) +
                        ('\n\nBaseline evidence: ' + record['baseline_evidence']['url']
                         if mode == 'proposed' else '') +
                        '\n\nDownload the JUnit XML reports for detailed test results and attachments.')
        require(all(type(r.get(k)) is int and r[k] >= 0 for r in values
                    for k in ('passed', 'failed', 'skipped')), 'Invalid CI test counts')
        require(all(r.get('status') != 'pass' or self.valid_ci_pass(r) for r in values),
                'CI cannot pass without successful tests')
        base = reports['baseline']
        if self.valid_ci_pass(base) and base.get('profile') == CI_PROFILE and base.get('java') == CI_JAVA:
            if mode != 'proposed':
                record['baseline_evidence'] = {'report': base, 'url': record['evidence']['url'],
                                               'control_sha': record.get('ci_control_sha', self.control)}
                self.save()
        failures = [r for r in values if r['status'] != 'pass']
        if base.get('status') != 'pass':
            self.block(record, 'Baseline CI is not green; repair the baseline before resuming. ' +
                       base.get('reason', '') + '\n' + '\n'.join(base.get('build_errors', [])[:6]) +
                       '\nEvidence: ' + record['evidence']['url'])
            return
        if mode == 'baseline':
            require(run['conclusion'] == 'success', 'Baseline job did not complete successfully')
            if record.get('code_head'):
                self.start_ci(record)
            else:
                self.queue(record, 'engineer')
            self.save()
            return
        proposed = reports['proposed']
        if proposed.get('status') == 'pass' and run['conclusion'] == 'success':
            baseline_passed = {(t['bundle'], t['name']) for t in base.get('tests', []) if t['result'] == 'Passed'}
            proposed_passed = {(t['bundle'], t['name']) for t in proposed.get('tests', []) if t['result'] == 'Passed'}
            require(baseline_passed and baseline_passed <= proposed_passed,
                    'Proposed tests removed, renamed, or skipped passing baseline cases; reconcile with a human')
            record['evidence']['baseline_tests_preserved'] = True
            self.queue(record, 'qe-assess')
        elif proposed.get('status') in ('test-failure', 'build-failure', 'validation-timeout') or proposed.get('build_errors'):
            # Only the failed revision's diagnostics are needed for a code repair.
            self.revise(record, 'Repair this approved-scope build/test failure: ' + json.dumps({
                'source_sha': record['ci_head'], 'url': record['evidence']['url'],
                'status': proposed['status'], 'build_errors': proposed.get('build_errors', []),
                'quality_errors': proposed.get('quality_errors', []), 'last_test': proposed.get('last_test'),
                'phase': proposed.get('phase'), 'failure_lines': proposed.get('failure_lines', []),
                'failed_tests': [t for t in proposed.get('tests', []) if t['result'] != 'Passed'][:30]}))
        else:
            self.block(record, 'Build or runner setup failed. Inspect the attached CI evidence before resuming.')
        self.save()

    def review(self, record, planning, revision_only=False):
        number = record['plan_pr' if planning else 'code_pr']
        pr = self.gh.get('pulls/' + str(number))
        if revision_only and (pr.get('merged') or pr.get('state') != 'open'):
            return
        head = record['plan_head' if planning else 'code_head']
        if pr['head']['sha'] != head:
            require(planning or (revision_only and record['status'] == 'blocked'),
                    'PR branch changed outside the controller; reconcile it manually')
            branch = 'delivery/' + ('plan/' if planning else 'implement/') + record['key']
            require(pr['head'].get('repo', {}).get('full_name') == self.gh.repo
                    and pr['head'].get('ref') == branch
                    and pr['base'].get('repo', {}).get('full_name') == self.gh.repo
                    and pr['base'].get('ref') == 'main', 'Delivery PR repository or branch changed')
            updates = clean_main_merges(self.gh, head, pr['head']['sha'], self.control, record['key'],
                                        infrastructure_only=not planning)
            head = commit_sha(pr['head']['sha'])
            if planning:
                record['plan_head'] = head
                record['plan_source'] = updates[-1]['main_parent']
                record.setdefault('planning_main_updates', []).extend(updates)
            else:
                record['code_head'] = head
                record.setdefault('implementation_main_updates', []).extend(updates)
                for name in ('ready_head', 'qe', 'peer'):
                    record.pop(name, None)
            self.save()
        reviews, permitted = self.authorized_reviews(number)
        approved = approved_review(reviews, head, permitted)
        if pr['merged']:
            if planning:
                require(approved, 'Planning PR was merged without approval of its current revision')
                record['approved_plan'] = commit_sha(pr['merge_commit_sha'])
                record['plan_approved_head'] = head
                self.start_ci(record, preflight=True)
            else:
                require(approved and self.qe_signoff(number, head) and record.get('ready_head') == head,
                        'Implementation was merged without all current-revision gates; not marked delivered')
                record['status'] = 'delivered'
            self.save()
            return
        if pr['state'] == 'closed':
            record['status'] = 'closed'
            self.save()
            return
        latest = {}
        for review in reviews:
            login = review.get('user', {}).get('login')
            if (login in permitted and review.get('user', {}).get('type') == 'User'
                    and review.get('state') in ('APPROVED', 'CHANGES_REQUESTED', 'DISMISSED')):
                latest[login] = review
        changes = [r for r in latest.values() if r.get('state') == 'CHANGES_REQUESTED'
                   and r.get('commit_id') == head and r['id'] > record.get('handled_review', 0)]
        if not changes:
            return
        comments = self.gh.pages('issues/' + str(number) + '/comments')
        inline = self.gh.pages('pulls/' + str(number) + '/comments')
        selected = [{'body': c.get('body', ''), 'path': c.get('path'), 'line': c.get('line')}
                    for c in comments + inline if c.get('user', {}).get('login') in permitted
                    and c.get('user', {}).get('type') == 'User'
                    and c.get('created_at', '') >= record.get('feedback_since', '')][-50:]
        feedback = json.dumps({'reviews': [r.get('body', '') for r in changes], 'comments': selected})
        start_role = planning_revision_role(record['key'], changes, selected) if planning else 'analyst'
        self.revise(record, feedback, planning, start_role=start_role)
        record['handled_review'] = max(r['id'] for r in changes)
        record['feedback_since'] = max(r.get('submitted_at', '') for r in changes)
        for name in ('blocked_reason', 'blocked_stage', 'resume_role', 'ready_head', 'qe', 'peer'):
            record.pop(name, None)
        self.save()
        self.gh.comment(number, 'status', 'Revision requested. The responsible agent is updating this PR; '
                        'wait for the new planning or implementation review-ready status before approving or merging.')

    def qe_signoff(self, number, head):
        comments = self.gh.pages('issues/' + str(number) + '/comments')
        return any(c.get('body', '').strip() == '/qe-signoff ' + head and
                   c.get('user', {}).get('type') == 'User' and self.allowed(c['user']['login']) for c in comments)

    def runs(self, workflow):
        return self.gh.get('actions/workflows/' + workflow + '/runs?branch=main&event=workflow_dispatch&per_page=100')['workflow_runs']

    def reconcile(self, record):
        if record['status'] == 'working':
            matches = [r for r in self.runs(WORKFLOW) if r['display_title'] == 'Delivery task ' + record['task']['id']]
            require(len(matches) <= 1, 'Duplicate task runs detected; stop rather than accept ambiguous output')
            if matches and matches[0]['status'] == 'completed':
                self.accept_worker(record, matches[0])
        elif record['status'] == 'validating':
            title = 'Delivery CI ' + record['ci_id']
            matches = [r for r in self.runs('delivery-ci.yml') if r['display_title'] == title]
            require(len(matches) <= 1, 'Duplicate validation runs require human reconciliation')
            # Explicit resume may repeat CI; use the newest attempt for the same immutable head.
            if matches and matches[0]['status'] == 'completed':
                if self.release_capacity_failure(record, matches[0]):
                    return
                self.accept_ci(record, matches[0])
                # Current-head human feedback takes precedence over spending on
                # assessment/review. Batch it into an already queued CI repair.
                if (record['status'] == 'queued' and record.get('next_role') in ('engineer', 'qe-assess')
                        and record.get('code_pr') and record.get('code_head')):
                    self.review(record, False, revision_only=True)
        elif record['status'] in ('planning-review', 'implementation-review'):
            self.review(record, record['status'] == 'planning-review')
        elif (record['status'] == 'blocked' and (record.get('blocked_stage') in ('validating', 'implementation-review')
                  or (record.get('blocked_stage') == 'working' and record.get('declared_block_role') == 'engineer'))
              and record.get('approved_plan') and record.get('code_pr') and record.get('code_head')
              and not record.get('pending_worker') and not record.get('task')
              and record.get('ci_mode') != 'baseline'
              and not any(r.get('mode') == 'baseline' and r.get('status') != 'pass'
                          for r in record.get('evidence', {}).get('reports', []))):
            # Never cancel or race an active validation job to service a review.
            if record.get('ci_id'):
                runs = [r for r in self.runs('delivery-ci.yml')
                        if r['display_title'] == 'Delivery CI ' + record['ci_id']]
                require(len(runs) <= 1, 'Duplicate validation runs require human reconciliation')
                if not runs or runs[0]['status'] != 'completed':
                    return
            self.review(record, False, revision_only=True)

    def intake(self):
        # One work item at a time for the pilot, including time waiting for human review.
        active = [r for r in self.state['items'].values() if r['status'] not in ('delivered', 'closed')]
        if active:
            return
        for issue in self.jira.issues():
            key = issue_key(issue['key'])
            if key in self.state['items']:
                continue
            fields = issue['fields']
            record = {'key': key, 'status': 'queued', 'next_role': 'analyst', 'plan_source': self.control,
                      'issue': {'key': key, 'title': safe_text(fields['summary'], 1000),
                                'description': safe_text(adf_text(fields.get('description')), 30000)},
                      'documents': {}, 'agent_tasks': 0, 'ai_credits': 0, 'revisions': 0}
            self.state['items'][key] = record
            self.save()
            break

    def jira_milestone(self, record):
        status = record['status']
        role = record.get('task', {}).get('role') or record.get('next_role')
        target, stage, text = None, status, ''
        if status in ('working', 'queued'):
            if role in ('analyst', 'designer', 'qe-strategy'):
                target, stage = 'In Progress', 'planning'
                text = 'Planning revision started.' if record.get('revisions') else 'Planning started.'
            elif role == 'engineer':
                target, stage = 'In Progress', 'implementation'
                text = 'Approved plan merged. Implementation started.'
                if record.get('code_pr'):
                    text = 'Implementation revision started.'
            elif role == 'qe-tests':
                target, stage, text = 'In Progress', 'test-authoring', 'Implementation PR opened. Automated tests are being added.'
            elif role == 'qe-assess':
                target, stage, text = 'In Validation', 'qe-assessment', 'Test execution completed. QE is assessing acceptance coverage.'
            elif role == 'reviewer':
                target, stage, text = 'In Review', 'peer-review', 'QE assessment completed. Independent peer review started.'
        elif status == 'planning-review':
            target, text = 'In Review', 'Plan ready for review. Approve and merge the planning PR to authorize implementation.'
        elif status == 'validating':
            target = 'In Validation'
            text = ('Approved plan merged. Baseline tests are running before implementation starts.'
                    if record.get('ci_phase') == 'preflight' else 'Implementation tests are running against the validated baseline.')
            if record.get('ci_retries'):
                text += ' Retrying a temporary validation failure once.'
        elif status == 'implementation-review':
            target, text = 'In Review', 'Implementation ready for human review. Review the evidence, complete manual tests, and give QE signoff before merging.'
        elif status == 'delivered':
            target, text = 'Done', 'Implementation merged after the required delivery gates passed.'
        elif status == 'blocked':
            target = {'validating': 'In Validation', 'planning-review': 'In Review',
                      'implementation-review': 'In Review'}.get(record.get('blocked_stage'))
            text = 'Automation paused: ' + record.get('blocked_reason', 'Human input required.')
            text += ' Resolve the cause, then resume this Jira key from the Ullavox delivery controller.'
        elif status == 'closed':
            text = 'Automation closed without delivery. Jira status is unchanged.'
        require(bool(text), 'Unknown delivery milestone')
        links = []
        for field, label in (('plan_pr', 'Plan'), ('code_pr', 'Implementation')):
            if record.get(field):
                links.append(label + ': https://github.com/' + self.gh.repo + '/pull/' + str(record[field]))
        if record.get('evidence', {}).get('url'):
            links.append('Test evidence: ' + record['evidence']['url'])
        if links:
            text += '\n\n' + '\n'.join(links)
        identity = [stage, record.get('revisions', 0), record.get('resumes', 0), text]
        if status in ('planning-review', 'implementation-review', 'validating'):
            identity.append(record.get('plan_head') if status == 'planning-review' else record.get('code_head'))
        if stage == 'implementation':
            identity.append(record.get('task', {}).get('id'))
        event = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        return event, target, text

    def sync_jira(self, record):
        # Jira reporting is independent of paid work. A rejected comment/transition
        # retries on reconciliation without blocking or redispatching an agent.
        try:
            event, target, text = self.jira_milestone(record)
            pending = record.setdefault('jira_pending_events', [])
            if record.get('jira_event') != event and not any(e['id'] == event for e in pending):
                require(len(pending) < 100, 'Jira reporting backlog reached its event limit')
                pending.append({'id': event, 'text': text})
                self.save()
            # Persist milestones before delivery so a Jira outage cannot erase
            # intermediate phases. A remote marker makes replay idempotent.
            comment_error = None
            try:
                for _ in range(min(len(pending), 10)):
                    message = pending[0]
                    self.jira.announce(record['key'], message['text'], event=message['id'])
                    record['jira_event'] = message['id']
                    pending.pop(0)
                    self.save()
            except DeliveryError as error:
                comment_error = error
            if pending and comment_error is None:
                return
            # Keep the board current even when comment delivery is unavailable.
            # Queued comments retain their original ordering and event markers.
            if target:
                self.jira.transition(record['key'], target)
            if comment_error is not None:
                raise comment_error
            if record.pop('jira_sync_error', None):
                self.save()
        except (DeliveryError, KeyError, ValueError, OSError) as error:
            message = (safe_text(str(error), 4000) if isinstance(error, DeliveryError)
                       else 'Jira progress response was invalid or unavailable; retry reconciliation')
            if record.get('jira_sync_error') != message:
                record['jira_sync_error'] = message
                self.save()
            print('::warning::Jira progress sync needs attention for ' + record['key'] + ': ' + message.replace('\n', ' '))

    def adopt_baseline(self, record, sha):
        require(record['status'] == 'blocked', 'Only a blocked item can adopt a repaired baseline')
        require(record.get('ci_jobs', record.get('ci_runs', 0) * 2) + 2 <= 6,
                'Baseline adoption needs room for baseline and proposed validation; review runner allowance')
        sha = commit_sha(sha)
        require(sha == self.control, 'Select the current reviewed main commit as the repaired baseline')
        previous = record.get('validation_baseline', record['approved_plan'])
        require(sha != previous, 'Baseline has not changed; rerunning the same compile failure will not repair it')
        comparison = self.gh.get('compare/' + previous + '...' + sha)
        require(comparison.get('merge_base_commit', {}).get('sha') == previous
                and comparison.get('status') == 'ahead', 'Repaired baseline must descend from the existing baseline')
        changed = comparison.get('files', [])
        require(0 < len(changed) < 100, 'Baseline repair is empty or too large for automatic adoption')
        repairs = {}
        test_paths = []
        for item in changed:
            path = item['filename']
            test = path.startswith(('backend/chatapp/src/test/java/', 'backend/chatapp/src/test/java/ui/')) and path.endswith('.java')
            infrastructure = (path.startswith(('Scripts/delivery/', '.github/workflows/shared/roles/', '.github/actions/delivery-jira-access/'))
                              or path in ('.github/workflows/delivery-controller.yml', '.github/workflows/delivery-ci.yml',
                                          '.github/workflows/delivery-agent.md', '.github/workflows/delivery-agent.lock.yml',
                                          '.github/workflows/delivery-review-event.yml', '.github/workflows/aw.json'))
            require((test and item['status'] == 'modified') or
                    (infrastructure and item['status'] in ('modified', 'added')),
                    'Baseline repair changes product scope or file structure; use a new planning review')
            if test:
                test_paths.append(path)
            if test and record.get('code_head'):
                original = self.gh.content(path, previous)
                repaired = self.gh.content(path, sha)
                require(self.gh.content(path, record['code_head']) in (original, repaired),
                        'Baseline test repair conflicts with implementation changes; reconcile manually')
                repairs[path] = repaired
        if test_paths:
            tree_sha = self.gh.get('git/commits/' + sha)['tree']['sha']
            tree = self.gh.get('git/trees/' + tree_sha + '?recursive=1')
            require(not tree.get('truncated') and all(any(t['path'] == path and t['mode'] == '100644'
                    for t in tree['tree']) for path in test_paths), 'Baseline repair must contain regular Java test files')
        if repairs:
            branch = 'delivery/implement/' + record['key']
            require(self.gh.branch(branch)['object']['sha'] == record['code_head'],
                    'Implementation branch changed; reconcile before adopting the baseline')
            record['code_head'] = self.gh.commit_files(branch, repairs,
                record['key'] + ': apply reviewed baseline test repair', base=record['code_head'])
        record['validation_baseline'] = sha
        record.setdefault('baseline_history', []).append({'previous': previous, 'sha': sha,
                                                         'actor': os.environ['GITHUB_ACTOR']})
        for field in ('baseline_evidence', 'ready_head', 'qe', 'peer', 'pending_worker', 'resume_role', 'blocked_reason'):
            record.pop(field, None)
        self.save()
        self.start_ci(record, preflight=True)

    def ci_reservation_checkpoints(self, record, needed):
        values = dict(record.get('ci_reservations', {}))
        if record.get('ci_mode') and record.get('ci_control_sha'):
            values.setdefault(record['ci_id'], ci_checkpoint(record))
        if needed <= set(values):
            return values
        # Older dispatches predate the journal. Recover their immutable checkpoint
        # from a bounded history of this ledger, never from user-supplied values.
        commits = self.gh.get('commits?sha=' + STATE_BRANCH + '&path=state.json&per_page=50')
        for commit in commits:
            snapshot = json.loads(self.gh.content('state.json', commit_sha(commit['sha'])))
            old = snapshot.get('items', {}).get(record['key'], {})
            if old.get('ci_id') in needed and old.get('ci_mode') and old.get('ci_control_sha'):
                values.setdefault(old['ci_id'], ci_checkpoint(old))
            if needed <= set(values):
                break
        require(needed <= set(values), 'CI run has no verifiable reservation in this work item history')
        return values

    def release_ci_reservations(self, record, run_ids):
        require(1 <= len(run_ids) <= 5 and len(set(run_ids)) == len(run_ids)
                and all(type(r) is int and r > 0 for r in run_ids), 'Select one to five distinct CI run IDs')
        previous = record.get('ci_releases', {})
        runs = [self.gh.get('actions/runs/' + str(r)) for r in run_ids if str(r) not in previous]
        needed = set()
        for run in runs:
            match = re.fullmatch(r'Delivery CI ([0-9a-f]{32})', run.get('display_title', ''))
            require(bool(match), 'Selected run is not a recorded delivery CI checkpoint')
            needed.add(match[1])
        checkpoints = self.ci_reservation_checkpoints(record, needed)
        available = self.runs('delivery-ci.yml') if runs else []
        proofs = []
        for run in runs:
            matches = [r for r in available if r.get('display_title') == run['display_title']]
            require(len(matches) == 1 and matches[0]['id'] == run['id'], 'Duplicate or missing CI runs require manual reconciliation')
            reservation = checkpoints[run['display_title'].removeprefix('Delivery CI ')]
            require(reservation['key'] == record['key'], 'Reservation belongs to another work item')
            require(not any(p['checkpoint'] == reservation['id'] for p in previous.values()),
                    'This checkpoint reservation was already released for a different run')
            proofs.append(unstarted_proof(self.gh, self.app, run, reservation))
        released = sum(p['slots'] for p in proofs)
        consumed = record.get('ci_jobs', record.get('ci_runs', 0) * 2)
        require(type(consumed) is int and consumed >= released, 'CI accounting would become negative')
        # Apply only after every requested proof passed. A repeat is a no-op.
        if released:
            record['ci_jobs'] = consumed - released
            for proof in proofs:
                proof.update({'released_by': os.environ['GITHUB_ACTOR'],
                              'release_workflow_run': os.environ.get('GITHUB_RUN_ID'),
                              'accounting_before': consumed, 'accounting_after': consumed - released})
                record.setdefault('ci_releases', {})[str(proof['run'])] = proof
                record.setdefault('ci_reservations', {}).setdefault(proof['checkpoint'], checkpoints[proof['checkpoint']])
            if any(p['checkpoint'] == record.get('ci_id') for p in proofs) and record['status'] == 'blocked':
                record['blocked_reason'] = 'CI ended before a runner was assigned. Verified unstarted reservations released; resume explicitly when ready.'
            self.save()
        print('Released ' + str(released) + ' verified unstarted validation reservation(s); no validation or AI work dispatched')
        return released

    def release_capacity_failure(self, record, run, block=True):
        if run.get('conclusion') not in ('failure', 'cancelled'):
            return False
        page = self.gh.get('actions/runs/' + str(run['id']) + '/attempts/' + str(run['run_attempt']) + '/jobs?per_page=100')
        jobs = [j for j in page.get('jobs', []) if j.get('name', '').startswith('validation (')]
        if not jobs or any(j.get('runner_id') != 0 or j.get('steps') != [] for j in jobs):
            return False
        self.release_ci_reservations(record, [run['id']])
        if block:
            self.block(record, 'CI ended before a runner was assigned; no steps ran. '
                       'The CI reservation was released. Resume explicitly when ready.')
        return True

    def command(self):
        if os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch':
            return
        event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
        inputs = event.get('inputs', {})
        action = inputs.get('action', 'reconcile')
        require(action in ('reconcile', 'resume', 'close', 'recover-planning', 'adopt-baseline',
                           'release-ci-reservations'), 'Unsupported controller action')
        if action == 'reconcile':
            return
        require(self.allowed(os.environ['GITHUB_ACTOR']), 'Only an authorized human can resume or close a work item')
        record = self.state['items'][issue_key(inputs.get('issue_key', ''))]
        if action == 'release-ci-reservations':
            require(record['status'] == 'blocked', 'Only a blocked item can reconcile CI reservations')
            raw = inputs.get('ci_run_ids', '')
            require(bool(re.fullmatch(r'[0-9]{1,15}(?:,[0-9]{1,15}){0,4}', raw)), 'Provide comma-separated numeric CI run IDs')
            self.release_ci_reservations(record, [int(r) for r in raw.split(',')])
            return
        elif action == 'adopt-baseline':
            self.adopt_baseline(record, inputs.get('baseline_sha', ''))
            return
        elif action == 'recover-planning':
            self.recover_planning(record)
            return
        elif action == 'close':
            require(record['status'] not in ('working', 'validating'), 'Cancel active runs before closing')
            record['status'] = 'closed'
        else:
            require(record['status'] == 'blocked', 'Only a blocked work item can be resumed')
            require(record.get('blocked_reason') != 'Test plan must trace to every spec acceptance criterion'
                    or record.get('resume_role'),
                    'Use recover-planning to publish the already-accounted QE result before review')
            # Accounting is never reset. dispatch/revise enforce paid-work limits;
            # recovering a saved output or CI checkpoint must not consume a task.
            record['resumes'] = record.get('resumes', 0) + 1
            if record.get('pending_worker') and record.get('blocked_stage') != 'validating':
                pending = record['pending_worker']
                record['task'] = pending['task']
                run = self.gh.get('actions/runs/' + str(pending['run']))
                require(run['conclusion'] == 'success', 'Saved worker did not succeed; inspect it before a paid retry')
                self.accept_worker(record, run)
                record.pop('resume_role', None)
            elif record.get('blocked_stage') == 'validating' and record.get('ci_id'):
                require(not any(r.get('mode') == 'baseline' and r.get('build_errors')
                                for r in record.get('evidence', {}).get('reports', [])),
                        'Baseline compile errors need a reviewed repair; use adopt-baseline instead of rerunning unchanged code')
                matches = [r for r in self.runs('delivery-ci.yml')
                           if r['display_title'] == 'Delivery CI ' + record['ci_id']]
                require(len(matches) <= 1, 'Duplicate validation runs require human reconciliation')
                if matches and matches[0]['status'] != 'completed':
                    record['status'] = 'validating'
                else:
                    if matches:
                        self.release_capacity_failure(record, matches[0], block=False)
                    self.start_ci(record, preflight=record.get('ci_phase') == 'preflight')
            elif record.get('resume_role'):
                self.queue(record, record.pop('resume_role'))
            elif record.get('code_head'):
                self.start_ci(record)
            elif record.get('approved_plan'):
                self.start_ci(record, preflight=True)
            elif record.get('plan_pr'):
                record['status'] = 'planning-review'
            else:
                self.queue(record, 'analyst')
            record.pop('blocked_reason', None)
        self.save()

    def recover_planning(self, record):
        require(record['status'] == 'blocked' and record.get('blocked_reason') ==
                'Test plan must trace to every spec acceptance criterion', 'Only a coverage-blocked planning result can be recovered')
        previous = record.get('completed_tasks', [])
        require(previous and previous[-1]['role'] == 'qe-strategy', 'No completed QE planning result is available')
        entry = previous[-1]
        if record.get('plan_pr'):
            pr = self.gh.get('pulls/' + str(record['plan_pr']))
            require(pr['state'] == 'open' and not pr['merged'] and pr['head']['sha'] == record['plan_head'],
                    'Planning PR changed; reconcile it before recovering the result')
        task = json.loads(self.gh.content('tasks/' + entry['id'] + '.json', STATE_BRANCH))
        require(task['key'] == record['key'] and task['role'] == 'qe-strategy' and task['id'] == entry['id'],
                'Recovery task does not match the blocked work item')
        run = self.gh.get('actions/runs/' + str(entry['run']))
        record['task'] = task
        try:
            # Recheck provenance, detection, documents, and coverage; do not dispatch or charge another task.
            self.accept_worker(record, run, accounted=True)
        except DeliveryError as error:
            self.block(record, str(error))
            raise
        record.pop('blocked_reason', None)
        record.pop('resume_role', None)
        self.save()

    def tick(self):
        self.command()
        for record in list(self.state['items'].values()):
            try:
                self.reconcile(record)
                if record['status'] == 'queued':
                    self.dispatch(record)
            except DeliveryError as error:
                self.block(record, str(error))
                self.sync_jira(record)
                raise
            self.sync_jira(record)
        self.intake()
        # Intake persists the task before any paid dispatch.
        for record in self.state['items'].values():
            if record['status'] == 'queued':
                try:
                    self.dispatch(record)
                except DeliveryError as error:
                    self.block(record, str(error))
                    self.sync_jira(record)
                    raise
                self.sync_jira(record)
        print('Delivery reconciliation completed; ' + str(len(self.state['items'])) + ' work item(s) recorded')
        for record in self.state['items'].values():
            usage = list(record.get('usage_by_task', {}).values())
            verified = sum(u['agent_ai_credits'] + u['detection_ai_credits'] for u in usage)
            print(record['key'] + ': ' + str(record.get('agent_tasks', 0)) + '/12 AI tasks; ' +
                  str(record.get('ci_jobs', record.get('ci_runs', 0) * 2)) + '/6 validation jobs; ' +
                  str(round(verified, 4)) + ' AIC from ' + str(len(usage)) +
                  ' per-task usage records (legacy entries may be absent); ledger used/reserved ' +
                  str(round(record.get('ai_credits', 0), 4)) + ' AIC')


if __name__ == '__main__':
    try:
        require(os.environ.get('DELIVERY_ENABLED') == 'true', 'Delivery is disabled')
        require(os.environ.get('DELIVERY_AGENT_LIMIT') == '100' and os.environ.get('DELIVERY_DETECTION_LIMIT') == '25',
                'Set GH_AW_DEFAULT_MAX_AI_CREDITS=100 and GH_AW_DEFAULT_DETECTION_MAX_AI_CREDITS=25 before enabling')
        require(os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
                or os.environ.get('GITHUB_REF') == 'refs/heads/main', 'Dispatch the controller from main')
        Controller().tick()
    except (DeliveryError, KeyError, ValueError, OSError, subprocess.SubprocessError) as error:
        # No raw network, subprocess, or JSON exception can enter an Actions log.
        print('Delivery controller stopped: ' + (str(error) if isinstance(error, DeliveryError)
              else 'invalid state or service response; inspect non-sensitive setup and retry explicitly'), file=sys.stderr)
        sys.exit(1)
