"""Offline safety and lifecycle tests. No credentials, models, or services are used."""

import io
import ci
from contextlib import redirect_stdout
import json
from pathlib import Path
import tempfile
import tarfile
import sys
import unittest
from unittest.mock import patch
import zipfile

from controller import Controller, planning_revision_role
from ci_reservations import checkpoint as ci_checkpoint, unstarted_proof
from core import (CI_PROFILE, CI_JAVA, REVIEW_STANDARD, DOCS, DeliveryError, GitHub, Jira, STATE_BRANCH, WORKFLOW, approved_review, clean_detection,
                  new_task, patch_paths, unpack_json_archive, validate_documents, validate_plan_coverage)
from worker import collect_patch, detection_envelope, implementation_diff, regular_file, source_snapshot

MAIN = 'a' * 40
MERGE = 'b' * 40
PATCH = ('diff --git a/backend/chatapp/src/main/java/Example.java b/backend/chatapp/src/main/java/Example.java\n'
         '--- a/backend/chatapp/src/main/java/Example.java\n+++ b/backend/chatapp/src/main/java/Example.java\n@@ -1 +1 @@\n-let value = 1\n+let value = 2\n')


class FakeJira:
    def __init__(self):
        self.notifications = []
        self.transitions = []
        self.events = set()

    def issues(self):
        return [{'key': 'ULLVX-4', 'fields': {'summary': 'A real feature', 'description': 'Requested behavior'}}]

    def announce(self, key, text, event=None):
        if event not in self.events:
            self.notifications.append((key, text))
            self.events.add(event)

    def transition(self, key, target):
        self.transitions.append((key, target))

    def progress(self, key, value):
        pass


class FakeGitHub:
    repo = 'example/ullavox'

    def __init__(self):
        self.files = {}
        self.branches = {}
        self.pulls = {}
        self.reviews = {}
        self.comments = {}
        self.artifacts = {}
        self.dispatched = []
        self.published = []
        self.runs = {}
        self.responses = {}
        self.commit_data = {}
        self.number = 0

    def main(self):
        return MAIN

    def content(self, path, ref, optional=False):
        if (ref, path) in self.files:
            return self.files[ref, path]
        if path == 'backend/chatapp/src/main/java/Example.java':
            return 'let value = 1\n'
        return self.files.get((ref, path))

    def branch(self, name):
        return {'object': {'sha': self.branches[name]}} if name in self.branches else None

    def commit_files(self, branch, files, message, base=None):
        parent = self.branches.get(branch, base or MAIN)
        self.number += 1
        sha = f'{self.number:040x}'
        self.branches[branch] = sha
        self.commit_data[sha] = {'parents': [{'sha': parent}], 'tree': {'sha': sha},
                                 'files': [{'filename': p} for p in files]}
        for path, text in files.items():
            self.files[branch, path] = text
            self.files[sha, path] = text
        return sha

    def pages(self, path):
        if path.startswith('pulls?'):
            branch = path.split(':', 1)[1]
            return [p for p in self.pulls.values() if p.get('branch') == branch]
        parts = path.split('/')
        if path.startswith('pulls/') and path.endswith('/reviews'):
            return self.reviews.get(int(parts[1]), [])
        if path.startswith('issues/') and path.endswith('/comments'):
            return self.comments.get(int(parts[1]), [])
        return []

    def get(self, path, method='GET', body=None, **kwargs):
        if path in self.responses:
            return self.responses[path]
        if path.startswith('git/commits/'):
            return self.commit_data[path.rsplit('/', 1)[1]]
        if path.startswith('git/trees/'):
            sha = path.split('/')[2].split('?')[0]
            return {'tree': [{'path': f['filename'], 'mode': '100644'} for f in self.commit_data[sha]['files']]}
        if path.startswith('compare/'):
            return self.commit_data[path.rsplit('...', 1)[1]]
        if path.endswith('/dispatches'):
            self.dispatched.append((path, body))
            return None
        if path == 'pulls' and method == 'POST':
            number = len(self.pulls) + 1
            self.pulls[number] = {'number': number, 'state': 'open', 'merged': False,
                                  'head': {'sha': self.branches[body['head']]}, 'branch': body['head'], **body}
            self.pulls[number]['head'] = {'sha': self.branches[body['head']]}
            return self.pulls[number]
        if path.startswith('pulls/'):
            value = self.pulls[int(path.split('/')[1])]
            if value.get('branch'):
                value['head'] = {'sha': self.branches[value['branch']]}
            return value
        if path.startswith('collaborators/'):
            return {'permission': 'admin'}
        if path.startswith('actions/runs/'):
            return self.runs[int(path.split('/')[2])]
        raise AssertionError('Unexpected fake service operation: ' + path)

    def comment(self, number, marker, body):
        self.published.append((number, marker, body))

    def artifact(self, run, name, files):
        return self.artifacts[run, name]


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.gh = FakeGitHub()
        self.jira = FakeJira()
        self.controller = Controller(self.gh, self.jira)
        self.controller.approvers = {'owner'}
        self.controller.app = 'delivery[bot]'

    def record(self):
        self.controller.intake()
        return self.controller.state['items']['ULLVX-4']

    def worker_result(self, record, role, documents=None, patch=''):
        record['next_role'] = role
        self.controller.dispatch(record)
        task = record['task']
        run = {'id': len(record.get('completed_tasks', [])) + 1, 'run_attempt': 1, 'conclusion': 'success',
               'head_sha': MAIN, 'head_branch': 'main', 'actor': {'login': 'delivery[bot]'},
               'path': '.github/workflows/' + WORKFLOW}
        docs = documents or {name: 'Detailed planning content for ULLVX-4. ' * 3 for name in DOCS[role]}
        if role == 'qe-strategy' and documents is None:
            docs['test-plan.md'] += '\n### TC-1: Behavior\nCovers: AC-1\n'
        value = {k: task[k] for k in ('id', 'key', 'role', 'source_sha', 'control_sha')}
        value.update({'documents': docs, 'patch': patch})
        self.gh.artifacts[run['id'], 'delivery-result-' + str(run['id']) + '-1'] = {'result.json': json.dumps(value)}
        self.gh.artifacts[run['id'], 'detection'] = {
            'detection_result.json': json.dumps(dict.fromkeys(('prompt_injection', 'secret_leak', 'malicious_patch'), False)),
            'detection_usage.json': json.dumps({'ai_credits': 1}),
        }
        self.gh.artifacts[run['id'], 'usage'] = {'agent_usage.json': json.dumps({'ai_credits': 9})}
        return run

    def review(self, head, state='APPROVED', ident=1):
        return {'id': ident, 'state': state, 'commit_id': head, 'body': 'Please correct the behavior',
                'user': {'login': 'owner', 'type': 'User'}}

    def ci_result(self, record, mode='baseline', status='pass', errors=None, temporary=False):
        run = {'id': 100 + record['ci_runs'], 'run_attempt': 1, 'head_sha': MAIN, 'head_branch': 'main',
               'actor': {'login': 'delivery[bot]'}, 'path': '.github/workflows/delivery-ci.yml',
               'conclusion': 'success' if status == 'pass' else 'failure'}
        report = {'source_sha': record.get('validation_baseline', record['approved_plan']) if mode == 'baseline' else record['ci_head'],
                  'mode': mode, 'check_id': record['ci_id'], 'profile': CI_PROFILE, 'java': CI_JAVA,
                  'status': status, 'passed': 2 if status == 'pass' else 0, 'failed': 0, 'skipped': 0,
                  'tests': [{'bundle': b, 'name': 'testBehavior', 'result': 'Passed'}
                            for b in ('ChatUnitTests', 'ChatIntegrationTests')] if status == 'pass' else [],
                  'failure_kind': 'infrastructure' if temporary else 'build', 'retryable': temporary,
                  'phase': 'boot' if temporary else 'build',
                  'reason': 'Simulator boot interrupted' if temporary else 'Compile error',
                  'build_errors': errors or []}
        self.gh.artifacts[run['id'], 'delivery-ci-report-' + mode + '-' + str(run['id']) + '-1'] = {
            'summary.json': json.dumps(report)}
        return run

    def test_baseline_preflight_blocks_before_any_implementation_spend(self):
        record = self.record()
        record.update(approved_plan=MERGE, plan_pr=22)
        self.controller.start_ci(record, preflight=True)
        self.controller.accept_ci(record, self.ci_result(record, status='build-failure',
                                  errors=['backend/chatapp/src/test/java/Existing.java:1:1: error: isolation']))
        self.assertEqual(record['status'], 'blocked')
        self.assertEqual(record['agent_tasks'], 0)
        self.assertIn('Existing.java', record['blocked_reason'])
        self.assertEqual(len(self.gh.dispatched), 1)  # Only the deterministic CI workflow.


    def test_changed_baseline_or_profile_cannot_reuse_old_evidence(self):
        record = self.record()
        record.update(approved_plan=MERGE)
        self.controller.start_ci(record, preflight=True)
        self.controller.accept_ci(record, self.ci_result(record))
        self.assertTrue(self.controller.cached_baseline(record))
        record['validation_baseline'] = MAIN
        self.assertFalse(self.controller.cached_baseline(record))
        record['validation_baseline'] = MERGE
        record['baseline_evidence']['report']['profile'] = 'old'
        self.assertFalse(self.controller.cached_baseline(record))

    def test_compile_error_routes_to_engineer_without_repeating_baseline(self):
        record = self.record()
        record.update(approved_plan=MERGE, code_head=MAIN)
        self.controller.start_ci(record)
        self.ci_result(record, 'baseline')
        run = self.ci_result(record, 'proposed', 'build-failure', errors=['Filter.java:42:1: error: incorrect type'])
        self.controller.accept_ci(record, run)
        self.assertEqual(record['next_role'], 'engineer')
        self.assertEqual(record['revisions'], 1)
        self.assertIn('Filter.java', record['feedback'])
        self.assertTrue(self.controller.cached_baseline(record))

    def test_controller_update_does_not_invalidate_in_flight_ci_provenance(self):
        record = self.record()
        record['approved_plan'] = MERGE
        self.controller.start_ci(record, preflight=True)
        run = self.ci_result(record)
        self.controller.control = 'c' * 40
        self.controller.accept_ci(record, run)
        self.assertEqual(record['next_role'], 'engineer')

    def test_passing_report_with_wrong_java_is_rejected(self):
        record = self.record()
        record['approved_plan'] = MERGE
        self.controller.start_ci(record, preflight=True)
        run = self.ci_result(record)
        name = 'delivery-ci-report-baseline-' + str(run['id']) + '-1'
        report = json.loads(self.gh.artifacts[run['id'], name]['summary.json'])
        report['java'] = '21'
        self.gh.artifacts[run['id'], name]['summary.json'] = json.dumps(report)
        with self.assertRaises(DeliveryError): self.controller.accept_ci(record, run)
        self.assertNotIn('baseline_evidence', record)

    def test_legacy_unclassified_timeout_does_not_spend_on_an_automatic_retry(self):
        record = self.record()
        record['approved_plan'] = MERGE
        self.controller.start_ci(record, preflight=True)
        run = self.ci_result(record, status='infrastructure-failure', temporary=True)
        name = 'delivery-ci-report-baseline-' + str(run['id']) + '-1'
        report = json.loads(self.gh.artifacts[run['id'], name]['summary.json'])
        report.pop('phase')
        self.gh.artifacts[run['id'], name]['summary.json'] = json.dumps(report)
        self.controller.accept_ci(record, run)
        self.assertEqual(record['status'], 'blocked')
        self.assertEqual(len(self.gh.dispatched), 1)

    def test_resume_reattaches_running_ci_instead_of_dispatching_it_again(self):
        record = self.record()
        record.update(approved_plan=MERGE, code_head=MAIN)
        self.controller.start_ci(record)
        self.controller.block(record, 'Could not collect run status')
        self.controller.runs = lambda workflow: [{'display_title': 'Delivery CI ' + record['ci_id'],
                                                  'status': 'in_progress'}]
        with tempfile.TemporaryDirectory() as folder:
            event = Path(folder) / 'event.json'
            event.write_text(json.dumps({'inputs': {'action': 'resume', 'issue_key': 'ULLVX-4'}}))
            with patch.dict('os.environ', {'GITHUB_EVENT_NAME': 'workflow_dispatch',
                            'GITHUB_EVENT_PATH': str(event), 'GITHUB_ACTOR': 'owner'}):
                self.controller.command()
        self.assertEqual(record['status'], 'validating')
        self.assertEqual(record['ci_runs'], 1)
        self.assertEqual(len(self.gh.dispatched), 1)

    def test_saved_worker_output_recovers_without_second_charge_or_agent_dispatch(self):
        record = self.record()
        record['approved_plan'] = MERGE
        run = self.worker_result(record, 'engineer', patch=PATCH)
        publish = self.gh.commit_files
        def lose_response(branch, *args, **kwargs):
            sha = publish(branch, *args, **kwargs)
            if branch.startswith('delivery/implement/'):
                raise DeliveryError('GitHub response lost after publishing')
            return sha
        self.gh.commit_files = lose_response
        with self.assertRaises(DeliveryError): self.controller.accept_worker(record, run)
        self.controller.block(record, 'Publication needs recovery')
        self.assertEqual(record['ai_credits'], 10)
        record['agent_tasks'] = 12  # Free recovery still works at the paid-task cap.
        self.gh.commit_files = publish
        self.gh.runs[run['id']] = run
        with tempfile.TemporaryDirectory() as folder:
            event = Path(folder) / 'event.json'
            event.write_text(json.dumps({'inputs': {'action': 'resume', 'issue_key': 'ULLVX-4'}}))
            with patch.dict('os.environ', {'GITHUB_EVENT_NAME': 'workflow_dispatch',
                            'GITHUB_EVENT_PATH': str(event), 'GITHUB_ACTOR': 'owner'}):
                self.controller.command()
        self.assertEqual(record['ai_credits'], 10)
        self.assertEqual(len(self.gh.dispatched), 1)
        self.assertEqual(record['next_role'], 'qe-tests')
        self.assertNotIn('pending_worker', record)


    def test_baseline_adoption_is_explicit_preserves_plan_and_rejects_product_changes(self):
        record = self.record()
        record.update(status='blocked', approved_plan=MERGE)
        self.gh.get = lambda *args, **kwargs: {
            'merge_base_commit': {'sha': MERGE}, 'status': 'ahead',
            'files': [{'filename': 'backend/chatapp/src/main/java/Models/Transaction.java', 'status': 'modified'}]}
        with patch.dict('os.environ', {'GITHUB_ACTOR': 'owner'}):
            with self.assertRaises(DeliveryError): self.controller.adopt_baseline(record, MAIN)
        self.assertNotIn('validation_baseline', record)
        self.assertEqual(self.gh.dispatched, [])
        self.assertEqual(record['approved_plan'], MERGE)

    def test_reviewed_test_baseline_can_be_adopted_without_new_agent_call(self):
        record = self.record()
        record.update(status='blocked', approved_plan=MERGE)
        get = self.gh.get
        def comparison(path, **kwargs):
            if path.startswith('compare/'):
                return {'merge_base_commit': {'sha': MERGE}, 'status': 'ahead',
                        'files': [{'filename': 'backend/chatapp/src/test/java/AI/CategorySuggesterTests.java', 'status': 'modified'}]}
            if path == 'git/commits/' + MAIN:
                return {'tree': {'sha': MAIN}}
            if path.startswith('git/trees/'):
                return {'tree': [{'path': 'backend/chatapp/src/test/java/AI/CategorySuggesterTests.java', 'mode': '100644'}]}
            return get(path, **kwargs)
        self.gh.get = comparison
        with patch.dict('os.environ', {'GITHUB_ACTOR': 'owner'}):
            self.controller.adopt_baseline(record, MAIN)
        self.assertEqual(record['validation_baseline'], MAIN)
        self.assertEqual(record['approved_plan'], MERGE)
        self.assertEqual(record['ci_mode'], 'baseline')
        self.assertEqual(record['agent_tasks'], 0)
        self.assertEqual(record['baseline_history'][0]['actor'], 'owner')

    def test_baseline_adoption_does_not_overwrite_feature_test_changes(self):
        record = self.record()
        record.update(status='blocked', approved_plan=MERGE, code_head='c' * 40)
        self.gh.get = lambda *args, **kwargs: {
            'merge_base_commit': {'sha': MERGE}, 'status': 'ahead',
            'files': [{'filename': 'backend/chatapp/src/test/java/AI/CategorySuggesterTests.java', 'status': 'modified'}]}
        self.gh.content = lambda path, ref, **kwargs: ref
        with patch.dict('os.environ', {'GITHUB_ACTOR': 'owner'}):
            with self.assertRaises(DeliveryError): self.controller.adopt_baseline(record, MAIN)
        self.assertEqual(record['code_head'], 'c' * 40)
        self.assertEqual(self.gh.dispatched, [])

    def test_existing_code_pr_adopts_test_repair_and_revalidates_without_recoding(self):
        record = self.record()
        original_code = 'c' * 40
        record.update(status='blocked', approved_plan=MERGE, code_head=original_code,
                      code_pr=26, ready_head=original_code, qe={'verdict': 'pass'}, peer={'verdict': 'pass'})
        path = 'backend/chatapp/src/test/java/AI/CategorySuggesterTests.java'
        self.gh.files[MERGE, path] = 'old test'
        self.gh.files[original_code, path] = 'old test'
        self.gh.files[MAIN, path] = 'main-actor test'
        self.gh.branches['delivery/implement/ULLVX-4'] = original_code
        get = self.gh.get
        def repairs(endpoint, **kwargs):
            if endpoint == 'compare/' + MERGE + '...' + MAIN:
                return {'merge_base_commit': {'sha': MERGE}, 'status': 'ahead',
                        'files': [{'filename': path, 'status': 'modified'}]}
            if endpoint == 'git/commits/' + MAIN:
                return {'tree': {'sha': MAIN}}
            if endpoint.startswith('git/trees/'):
                return {'tree': [{'path': path, 'mode': '100644'}], 'truncated': False}
            return get(endpoint, **kwargs)
        self.gh.get = repairs
        with patch.dict('os.environ', {'GITHUB_ACTOR': 'owner'}):
            self.controller.adopt_baseline(record, MAIN)
        self.assertNotEqual(record['code_head'], original_code)
        self.assertEqual(self.gh.content(path, record['code_head']), 'main-actor test')
        self.assertNotIn('ready_head', record)
        self.assertNotIn('qe', record)
        self.assertNotIn('peer', record)
        self.controller.accept_ci(record, self.ci_result(record))
        self.assertEqual(record['ci_mode'], 'proposed')
        self.assertEqual(record['status'], 'validating')
        self.assertEqual(record['agent_tasks'], 0)
        self.assertEqual(record['approved_plan'], MERGE)

    def test_exact_revision_and_human_identity_are_required(self):
        self.assertTrue(approved_review([self.review(MAIN)], MAIN, {'owner'}))
        self.assertFalse(approved_review([self.review(MAIN)], MERGE, {'owner'}))
        self.assertFalse(approved_review([self.review(MAIN)], MAIN, {'someone-else'}))
        bot = self.review(MAIN); bot['user']['type'] = 'Bot'
        self.assertFalse(approved_review([bot], MAIN, {'owner'}))

    def test_comment_does_not_replace_decisive_review(self):
        reviews = [self.review(MAIN), self.review(MAIN, 'COMMENTED', 2)]
        self.assertTrue(approved_review(reviews, MAIN, {'owner'}))
        reviews += [self.review(MAIN, 'DISMISSED', 3)]
        self.assertFalse(approved_review(reviews, MAIN, {'owner'}))

    def test_changes_requested_by_another_reviewer_blocks(self):
        change = self.review(MAIN, 'CHANGES_REQUESTED', 2); change['user']['login'] = 'second'
        self.assertFalse(approved_review([self.review(MAIN), change], MAIN, {'owner', 'second'}))

    def test_detection_must_explicitly_clear_every_flag(self):
        flags = dict.fromkeys(('prompt_injection', 'secret_leak', 'malicious_patch'), False)
        self.assertTrue(clean_detection(flags))
        for bad in ({}, {**flags, 'secret_leak': True}, {**flags, 'secret_leak': 0}):
            self.assertFalse(clean_detection(bad))

    def test_long_form_output_is_rejected_without_truncating_the_document(self):
        compact = {'implementation-plan.md': 'Change the range predicate and add exact boundary tests.'}
        validate_documents('designer', compact)
        verbose = {'implementation-plan.md': ('Repeated implementation narrative. ' * 1000)}
        with self.assertRaises(DeliveryError):
            validate_documents('designer', verbose)
        self.assertTrue(verbose['implementation-plan.md'].endswith('narrative. '))

    def test_compact_coverage_labels_work_in_bullets_and_tables(self):
        spec = '### AC-1: One\n### AC-2: Two\n'
        for plan in ('Covers: AC-1, AC-2', '- TC-1 (UI) Covers: AC-1, AC-2. Expected outcome.',
                     '| TC-1 | Covers: AC-1, AC-2 | Expected outcome |'):
            validate_plan_coverage(spec, plan)
        for plan in ('Covers: AC-1. Mention AC-2 in unrelated prose.', 'Covers: AC-1, AC-2, AC-3'):
            with self.assertRaises(DeliveryError): validate_plan_coverage(spec, plan)

    def test_comment_history_is_append_only_and_repeated_status_is_deduplicated(self):
        class Comments:
            def __init__(self): self.comments = []
            def pages(self, path): return list(self.comments)
            def get(self, path, method, body):
                assert method == 'POST'
                self.comments.append({'id': len(self.comments)+1, 'body': body['body'], 'user': {'type': 'Bot'}})
        client = Comments()
        for body in ('Ready', 'Blocked', 'Ready', 'Ready'):
            GitHub.comment(client, 22, 'status', body)
        self.assertEqual(len(client.comments), 3)
        self.assertTrue(client.comments[0]['body'].endswith('Ready'))
        self.assertTrue(client.comments[1]['body'].endswith('Blocked'))

    def test_coverage_failure_keeps_task_and_allowance_before_publication(self):
        record = self.record()
        record['documents']['spec.md'] = '### AC-1: One\n### AC-2: Two\n'
        run = self.worker_result(record, 'qe-strategy')
        with self.assertRaises(DeliveryError): self.controller.accept_worker(record, run)
        self.assertIn('task', record)
        self.assertEqual(record['ai_credits'], 125)
        self.assertFalse(record.get('completed_tasks'))

    def test_recovery_reuses_verified_output_without_another_dispatch_or_charge(self):
        record = self.record()
        record['documents']['spec.md'] = '### AC-1: Observable behavior\n'
        run = self.worker_result(record, 'qe-strategy', {'test-plan.md':
            '- TC-1 (UI) Covers: AC-1. Exercise the behavior and verify the exact expected outcome.'})
        task = record.pop('task')
        record.update({'status': 'blocked', 'blocked_reason': 'Test plan must trace to every spec acceptance criterion',
                       'completed_tasks': [{'id': task['id'], 'role': task['role'], 'run': run['id']}], 'ai_credits': 10})
        self.gh.runs[run['id']] = run
        before = len(self.gh.dispatched)
        self.controller.recover_planning(record)
        self.assertEqual(record['status'], 'planning-review')
        self.assertEqual(record['ai_credits'], 10)
        self.assertEqual(len(record['completed_tasks']), 1)
        self.assertEqual(len(self.gh.dispatched), before)
        self.assertIn('TC-1', record['documents']['test-plan.md'])
        with self.assertRaises(DeliveryError): self.controller.recover_planning(record)

    def test_detector_receives_the_actual_proposed_artifact(self):
        result = {'documents': {'spec.md': 'Proposed behavior'}, 'patch': PATCH}
        envelope = detection_envelope({'items': [{'type': 'noop', 'output_id': 'example', 'message': 'done'}]}, result)
        self.assertIn(PATCH, json.loads(envelope['items'][0]['message'].split('\n', 1)[1])['patch'])
        with self.assertRaises(DeliveryError): detection_envelope({'items': []}, result)

    def test_protected_patch_paths_and_modes_are_rejected(self):
        self.assertEqual(patch_paths(PATCH), ['backend/chatapp/src/main/java/Example.java'])
        for patch in (PATCH.replace('backend/chatapp/src/main/java/Example.java', '.github/workflows/agent.yml'),
                      PATCH.replace('backend/chatapp/src/main/java/Example.java', 'backend/chatapp/src/main/java/../../outside.java'),
                      'new file mode 120000\n' + PATCH,
                      'old mode 100644\nnew mode 100755\n' + PATCH,
                      PATCH.replace('diff --git a/backend/chatapp/src/main/java/Example.java', 'diff --git a/.github/hidden.java')):
            with self.subTest(patch=patch[:60]), self.assertRaises(DeliveryError):
                patch_paths(patch)
        with self.assertRaises(DeliveryError):
            patch_paths(PATCH, tests_only=True)

    def test_artifact_reader_only_reads_allowlisted_files(self):
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w') as archive:
            archive.writestr('result.json', '{}')
            archive.writestr('../../ignored.txt', 'untrusted')
        self.assertEqual(unpack_json_archive(output.getvalue(), ['result.json']), {'result.json': '{}'})

    def test_artifact_symlinks_are_rejected(self):
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w') as archive:
            link = zipfile.ZipInfo('result.json'); link.external_attr = 0o120777 << 16
            archive.writestr(link, 'elsewhere')
        with self.assertRaises(DeliveryError):
            unpack_json_archive(output.getvalue(), ['result.json'])

    def test_parent_symlink_is_rejected_before_reading(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / 'real').mkdir(); (root / 'real/file.md').write_text('ordinary data')
            (root / 'link').symlink_to(root / 'real', target_is_directory=True)
            with self.assertRaises(DeliveryError):
                regular_file(root / 'link/file.md')

    def test_collector_does_not_need_an_agent_git_index(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve(); (root / 'backend/chatapp/src/main/java').mkdir(parents=True)
            (root / 'backend/chatapp/src/main/java/Example.java').write_text('let value = 2\n')
            patch = collect_patch({'backend/chatapp/src/main/java/Example.java': 'let value = 1\n'}, root, 'engineer')
            self.assertIn('+let value = 2', patch)
            with self.assertRaises(DeliveryError):
                collect_patch({'backend/chatapp/src/main/java/Example.java': 'let value = 1\n'}, root, 'qe-tests')

    def test_intake_is_deduplicated_and_single_item(self):
        self.controller.intake(); self.controller.intake()
        self.assertEqual(len(self.controller.state['items']), 1)

    def test_dispatch_reserves_budget_before_calling_model_workflow(self):
        record = self.record(); self.controller.dispatch(record)
        self.assertEqual(record['ai_credits'], 125)
        persisted = json.loads(self.gh.files[STATE_BRANCH, 'state.json'])
        self.assertEqual(persisted['items']['ULLVX-4']['task']['id'], record['task']['id'])
        self.assertEqual(len(self.gh.dispatched), 1)

    def test_budget_and_revision_limits_stop_work(self):
        record = self.record(); record['ai_credits'] = 400
        with self.assertRaises(DeliveryError): self.controller.dispatch(record)
        record['revisions'] = 2
        with self.assertRaises(DeliveryError): self.controller.revise(record, 'more work')
        self.assertFalse(self.gh.dispatched)

    def test_failed_detection_publishes_nothing(self):
        record = self.record()
        run = self.worker_result(record, 'designer')
        self.gh.artifacts[run['id'], 'detection']['detection_result.json'] = '{}'
        with self.assertRaises(DeliveryError): self.controller.accept_worker(record, run)
        self.assertNotIn('delivery/plan/ULLVX-4', self.gh.branches)
        self.assertFalse(self.gh.published)

    def test_task_identity_and_actor_are_checked(self):
        record = self.record(); run = self.worker_result(record, 'designer')
        run['actor']['login'] = 'someone-else'
        with self.assertRaises(DeliveryError): self.controller.accept_worker(record, run)

    def test_request_changes_batches_feedback_and_revises_the_same_pr(self):
        record = self.record()
        record.update({'plan_pr': 1, 'plan_head': MAIN, 'status': 'planning-review',
                       'documents': {'spec.md': 'Prior specification'}})
        self.gh.pulls[1] = {'number': 1, 'merged': False, 'state': 'open', 'head': {'sha': MAIN}}
        self.gh.comments[1] = [{'body': 'Clarify the currency precision.',
                                'user': {'login': 'owner', 'type': 'User'}}]
        self.controller.review(record, True)
        self.assertEqual(record['status'], 'planning-review')
        self.gh.reviews[1] = [self.review(MAIN, 'CHANGES_REQUESTED', 42)]
        self.controller.review(record, True)
        self.assertEqual(record['next_role'], 'analyst')
        self.assertEqual(record['plan_pr'], 1)
        self.assertIn('currency precision', record['feedback'])
        self.assertEqual(record['handled_review'], 42)

    def test_revision_invalidates_all_previous_code_gates(self):
        record = self.record()
        record.update({'code_head': MAIN, 'ready_head': MAIN, 'approved_plan': MERGE})
        task = {'role': 'engineer', 'source_sha': MAIN}
        self.controller.apply_patch(record, task, PATCH, {'implementation.md': 'Current revision'})
        self.assertNotEqual(record['code_head'], MAIN)
        self.assertNotIn('ready_head', record)

    def test_repeated_events_do_not_redispatch_an_active_task(self):
        record = self.record()
        self.controller.dispatch(record)
        self.controller.runs = lambda workflow: []
        self.controller.reconcile(record)
        self.controller.reconcile(record)
        self.assertEqual(len(self.gh.dispatched), 1)

    def test_failed_task_retains_allowance_and_remembers_its_role(self):
        record = self.record()
        record['next_role'] = 'designer'
        self.controller.dispatch(record)
        self.controller.block(record, 'Agent run failed')
        self.assertEqual(record['ai_credits'], 125)
        self.assertEqual(record['resume_role'], 'designer')

    def test_validation_retry_limit_is_independent_of_agent_budget(self):
        record = self.record()
        record.update({'code_head': MAIN, 'approved_plan': MERGE, 'ci_runs': 3})
        with self.assertRaises(DeliveryError): self.controller.start_ci(record)

    def test_both_code_review_and_signoff_must_match_current_sha(self):
        record = self.record()
        record.update({'code_pr': 2, 'code_head': MERGE, 'ready_head': MERGE})
        self.gh.pulls[2] = {'number': 2, 'merged': True, 'head': {'sha': MERGE}}
        self.gh.reviews[2] = [self.review(MERGE)]
        self.gh.comments[2] = [{'body': '/qe-signoff ' + MAIN, 'user': {'type': 'User', 'login': 'owner'}}]
        with self.assertRaises(DeliveryError): self.controller.review(record, False)

    def test_merged_plan_without_current_approval_never_implements(self):
        record = self.record(); record.update({'plan_pr': 1, 'plan_head': MAIN, 'status': 'planning-review'})
        self.gh.pulls[1] = {'merged': True, 'head': {'sha': MAIN}, 'merge_commit_sha': MERGE}
        with self.assertRaises(DeliveryError): self.controller.review(record, True)
        self.assertNotIn('approved_plan', record)



    def test_full_lifecycle_requires_approval_and_separate_qe_signoff(self):
        record = self.record()
        analyst = {'spec.md': 'Status: Draft\nApproval: Pending human review\n### AC-1: Behavior\nGiven a request, then observe it.',
                   'decisions.md': 'Decisions for ULLVX-4. No unresolved product questions remain.'}
        for role, docs in (('analyst', analyst), ('designer', None), ('qe-strategy', None)):
            self.controller.accept_worker(record, self.worker_result(record, role, docs))
        self.assertEqual(record['status'], 'planning-review')
        self.controller.sync_jira(record)
        self.assertEqual(len(self.jira.notifications), 1)
        plan = self.gh.pulls[record['plan_pr']]
        plan.update({'merged': True, 'merge_commit_sha': MERGE})
        self.gh.reviews[record['plan_pr']] = [self.review(record['plan_head'])]
        self.controller.review(record, True)
        self.assertEqual(record['status'], 'validating')
        self.assertEqual(record['ci_mode'], 'baseline')
        self.assertEqual(record['agent_tasks'], 3)
        baseline_run = {'id': 99, 'run_attempt': 1, 'head_sha': MAIN, 'head_branch': 'main',
                        'actor': {'login': 'delivery[bot]'}, 'path': '.github/workflows/delivery-ci.yml', 'conclusion': 'success'}
        tests = [{'bundle': 'ChatUnitTests', 'name': 'testBehavior', 'result': 'Passed'},
                 {'bundle': 'ChatIntegrationTests', 'name': 'testLaunch', 'result': 'Passed'}]
        self.gh.artifacts[99, 'delivery-ci-report-baseline-99-1'] = {'summary.json': json.dumps({
            'source_sha': MERGE, 'mode': 'baseline', 'check_id': record['ci_id'], 'profile': CI_PROFILE,
            'java': CI_JAVA, 'passed': 2, 'failed': 0, 'skipped': 0, 'status': 'pass', 'tests': tests})}
        self.controller.accept_ci(record, baseline_run)
        self.assertEqual(record['next_role'], 'engineer')
        run = self.worker_result(record, 'engineer', patch=PATCH)
        self.assertEqual(record['task']['source_sha'], MERGE)
        self.controller.accept_worker(record, run)
        self.controller.accept_worker(record, self.worker_result(record, 'qe-tests'))
        self.assertEqual(record['status'], 'validating')
        ci_run = {'id': 100, 'run_attempt': 1, 'head_sha': MAIN, 'head_branch': 'main',
                  'actor': {'login': 'delivery[bot]'}, 'path': '.github/workflows/delivery-ci.yml', 'conclusion': 'success'}
        for mode, sha in (('baseline', MERGE), ('proposed', record['code_head'])):
            report = {'source_sha': sha, 'mode': mode, 'check_id': record['ci_id'],
                      'profile': CI_PROFILE, 'java': CI_JAVA,
                      'passed': 2, 'failed': 0, 'skipped': 0, 'status': 'pass',
                      'tests': [{'bundle': 'ChatUnitTests', 'name': 'testBehavior', 'result': 'Passed'},
                                {'bundle': 'ChatIntegrationTests', 'name': 'testLaunch', 'result': 'Passed'}]}
            self.gh.artifacts[100, 'delivery-ci-report-' + mode + '-100-1'] = {'summary.json': json.dumps(report)}
        self.controller.accept_ci(record, ci_run)
        qe = {'qe-report.md': 'QE report for ULLVX-4 with immutable CI evidence. Manual review required.',
              'coverage.json': json.dumps({'source_sha': record['code_head'], 'verdict': 'pass',
                                           'criteria': {'AC-1': 'manual-required'}})}
        self.controller.accept_worker(record, self.worker_result(record, 'qe-assess', qe))
        peer = {'review.json': json.dumps({'source_sha': record['code_head'], 'standard_version': REVIEW_STANDARD,
                                          'verdict': 'pass', 'findings': [], 'observations': [
                                              {'path': 'backend/chatapp/src/main/java/Example.java', 'line': 1, 'priority': 'P3',
                                               'message': 'Secondary panel navigation resets scroll position; preserving it would improve continuity.'}],
                                          'summary': 'Independent review completed.'})}
        self.controller.accept_worker(record, self.worker_result(record, 'reviewer', peer))
        self.assertEqual(record['status'], 'implementation-review')
        self.assertEqual(record['revisions'], 0)
        code = self.gh.pulls[record['code_pr']]
        code.update({'merged': True, 'merge_commit_sha': 'c' * 40, 'head': {'sha': record['code_head']}})
        self.gh.reviews[record['code_pr']] = [self.review(record['code_head'])]
        with self.assertRaises(DeliveryError): self.controller.review(record, False)
        self.gh.comments[record['code_pr']] = [{'body': '/qe-signoff ' + record['code_head'],
                                                'user': {'type': 'User', 'login': 'owner'}}]
        self.controller.review(record, False)
        self.assertEqual(record['status'], 'delivered')
        self.assertEqual(record['ai_credits'], 70)

    def test_jira_milestones_follow_roles_without_changing_delivery_state(self):
        record = self.record()
        for status, role, target in (
            ('working', 'analyst', 'In Progress'), ('working', 'designer', 'In Progress'),
            ('planning-review', None, 'In Review'), ('working', 'engineer', 'In Progress'),
            ('working', 'qe-tests', 'In Progress'), ('validating', None, 'In Validation'),
            ('working', 'qe-assess', 'In Validation'), ('working', 'reviewer', 'In Review'),
            ('implementation-review', None, 'In Review'), ('delivered', None, 'Done'),
            ('blocked', None, None), ('closed', None, None),
        ):
            record.update(status=status, task={'role': role, 'id': 'task'})
            self.assertEqual(self.controller.jira_milestone(record)[1], target)
            self.assertEqual(record['status'], status)

    def test_jira_repeated_polls_do_not_comment_but_review_revision_and_resume_do(self):
        record = self.record()
        record.update(status='planning-review', plan_pr=22, plan_head=MAIN)
        self.controller.sync_jira(record)
        self.controller.sync_jira(record)
        self.assertEqual(len(self.jira.notifications), 1)
        self.assertIn('/pull/22', self.jira.notifications[0][1])
        record['plan_head'] = MERGE
        self.controller.sync_jira(record)
        self.assertEqual(len(self.jira.notifications), 2)
        record['resumes'] = 1
        self.controller.sync_jira(record)
        self.assertEqual(len(self.jira.notifications), 3)

    def test_jira_failure_does_not_block_or_redispatch_active_agent(self):
        record = self.record()
        self.controller.dispatch(record)
        original = dict(record['task'])
        def rejected(*args):
            raise DeliveryError('Jira needs one available transition to In Progress')
        self.jira.transition = rejected
        with redirect_stdout(io.StringIO()):
            self.controller.sync_jira(record)
        self.assertEqual(record['status'], 'working')
        self.assertEqual(record['task'], original)
        self.assertEqual(len(self.gh.dispatched), 1)
        self.assertIn('jira_sync_error', record)
        self.jira.transition = lambda *args: None
        self.controller.sync_jira(record)
        self.assertNotIn('jira_sync_error', record)
        self.assertEqual(len(self.jira.notifications), 1)

    def test_jira_post_failure_retries_without_dispatch(self):
        record = self.record()
        announce = self.jira.announce
        def rejected(*args, **kwargs):
            raise DeliveryError('Jira connection failed')
        self.jira.announce = rejected
        with redirect_stdout(io.StringIO()):
            self.controller.sync_jira(record)
        self.assertNotIn('jira_event', record)
        self.jira.announce = announce
        self.controller.sync_jira(record)
        self.assertNotIn('jira_sync_error', record)
        self.assertEqual(len(self.jira.notifications), 1)
        self.assertEqual(self.gh.dispatched, [])

    def test_controller_reconciles_active_task_despite_jira_outage(self):
        record = self.record()
        self.controller.dispatch(record)
        self.controller.reconcile = lambda record: None
        def unavailable(*args, **kwargs):
            raise DeliveryError('Jira connection failed')
        self.jira.announce = unavailable
        with redirect_stdout(io.StringIO()):
            self.controller.tick()
            self.controller.tick()
        self.assertEqual(record['status'], 'working')
        self.assertEqual(record['task']['role'], 'analyst')
        self.assertEqual(len(self.gh.dispatched), 1)


class CIReservationTests(unittest.TestCase):
    def setUp(self):
        self.gh = FakeGitHub()
        self.controller = Controller(self.gh, FakeJira())
        self.controller.app = 'delivery[bot]'
        self.controller.approvers = {'owner'}
        self.record = {'key': 'ULLVX-4', 'status': 'blocked', 'blocked_stage': 'validating',
                       'blocked_reason': 'Required artifact is missing or ambiguous',
                       'ci_id': 'a' * 32, 'ci_mode': 'baseline', 'ci_phase': 'preflight',
                       'ci_control_sha': MAIN, 'ci_head': MAIN, 'code_head': MAIN,
                       'approved_plan': MERGE, 'ci_jobs': 6, 'ci_runs': 5,
                       'agent_tasks': 9, 'ai_credits': 244.625945}
        self.controller.state['items']['ULLVX-4'] = self.record
        self.controller.runs = lambda workflow: list(self.gh.runs.values())
        self.environment = patch.dict('os.environ', {'GITHUB_ACTOR': 'owner', 'GITHUB_RUN_ID': '999'})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.add_run(101, 'a' * 32)

    def add_run(self, ident, checkpoint, attempts=1):
        run = {'id': ident, 'status': 'completed', 'conclusion': 'failure', 'event': 'workflow_dispatch',
               'path': '.github/workflows/delivery-ci.yml', 'head_branch': 'main', 'head_sha': MAIN,
               'actor': {'login': 'delivery[bot]'}, 'display_title': 'Delivery CI ' + checkpoint, 'run_attempt': attempts}
        self.gh.runs[ident] = run
        for attempt in range(1, attempts + 1):
            self.gh.responses[f'actions/runs/{ident}/attempts/{attempt}/jobs?per_page=100'] = {
                'total_count': 2, 'jobs': [
                    {'id': ident * 10 + attempt, 'name': 'validation (baseline)', 'status': 'completed',
                     'conclusion': 'cancelled', 'runner_id': 0, 'runner_name': '', 'steps': []},
                    {'id': ident * 10 + 100, 'name': 'contracts', 'conclusion': 'skipped', 'steps': []}]}
        self.gh.responses[f'actions/runs/{ident}/artifacts?per_page=100'] = {'total_count': 0, 'artifacts': []}
        return run

    def historical_run(self):
        self.add_run(102, 'b' * 32)
        old = {**self.record, 'ci_id': 'b' * 32, 'ci_jobs': 5}
        self.gh.responses['commits?sha=automation/delivery-state&path=state.json&per_page=50'] = [{'sha': 'c' * 40}]
        self.gh.files['c' * 40, 'state.json'] = json.dumps({'version': 1, 'items': {'ULLVX-4': old}})

    def test_release_is_idempotent_and_does_not_change_ai_accounting_or_dispatch(self):
        self.assertEqual(self.controller.release_ci_reservations(self.record, [101]), 1)
        self.assertEqual(self.record['ci_jobs'], 5)
        self.assertEqual(self.record['ci_runs'], 5)
        self.assertEqual(self.record['agent_tasks'], 9)
        self.assertEqual(self.record['ai_credits'], 244.625945)
        self.assertEqual(self.record['status'], 'blocked')
        self.assertEqual(self.record['ci_releases']['101']['job_ids'], [1011])
        self.assertEqual(self.controller.release_ci_reservations(self.record, [101]), 0)
        self.assertEqual(self.record['ci_jobs'], 5)
        self.assertEqual(self.gh.dispatched, [])
        self.assertNotIn('baseline_evidence', self.record)

    def test_two_legacy_runs_are_verified_against_history_before_releasing_two_slots(self):
        self.historical_run()
        self.assertEqual(self.controller.release_ci_reservations(self.record, [101, 102]), 2)
        self.assertEqual(self.record['ci_jobs'], 4)
        self.assertEqual(set(self.record['ci_releases']), {'101', '102'})
        self.assertEqual(self.controller.release_ci_reservations(self.record, [102, 101]), 0)
        self.assertEqual(self.record['ci_jobs'], 4)

    def test_batch_is_atomic_when_one_run_was_assigned_a_runner(self):
        self.historical_run()
        self.gh.responses['actions/runs/102/attempts/1/jobs?per_page=100']['jobs'][0]['runner_id'] = 7
        with self.assertRaises(DeliveryError): self.controller.release_ci_reservations(self.record, [101, 102])
        self.assertEqual(self.record['ci_jobs'], 6)
        self.assertNotIn('ci_releases', self.record)
        self.assertEqual(self.gh.number, 0)

    def test_steps_artifacts_or_incomplete_pages_cannot_release_a_slot(self):
        jobs = self.gh.responses['actions/runs/101/attempts/1/jobs?per_page=100']
        jobs['jobs'][0]['steps'] = [{'name': 'Set up job'}]
        with self.assertRaises(DeliveryError): self.controller.release_ci_reservations(self.record, [101])
        jobs['jobs'][0]['steps'] = []
        jobs['total_count'] = 3
        with self.assertRaises(DeliveryError): self.controller.release_ci_reservations(self.record, [101])
        jobs['total_count'] = 2
        self.gh.responses['actions/runs/101/artifacts?per_page=100'] = {'total_count': 1, 'artifacts': [{'name': 'evidence'}]}
        with self.assertRaises(DeliveryError): self.controller.release_ci_reservations(self.record, [101])
        self.assertEqual(self.record['ci_jobs'], 6)

    def test_every_run_attempt_must_be_unstarted(self):
        run = self.add_run(101, 'a' * 32, attempts=2)
        self.gh.responses['actions/runs/101/attempts/1/jobs?per_page=100']['jobs'][0]['runner_id'] = 8
        with self.assertRaises(DeliveryError): unstarted_proof(self.gh, self.controller.app, run, ci_checkpoint(self.record))
        self.assertEqual(self.record['ci_jobs'], 6)

    def test_partial_matrix_execution_cannot_release_the_whole_reservation(self):
        self.record['ci_mode'] = 'compare'
        jobs = self.gh.responses['actions/runs/101/attempts/1/jobs?per_page=100']
        jobs['jobs'].append({'id': 1012, 'name': 'validation (proposed)', 'status': 'completed',
                            'conclusion': 'cancelled', 'runner_id': 0, 'runner_name': '', 'steps': []})
        jobs['total_count'] = 3
        self.assertEqual(unstarted_proof(self.gh, self.controller.app, self.gh.runs[101],
                                        ci_checkpoint(self.record))['slots'], 2)
        jobs['jobs'][0]['runner_id'] = 9
        with self.assertRaises(DeliveryError): self.controller.release_ci_reservations(self.record, [101])
        self.assertEqual(self.record['ci_jobs'], 6)

    def test_wrong_actor_workflow_branch_and_control_are_rejected(self):
        original = self.gh.runs[101]
        for mutation in ({'actor': {'login': 'other'}}, {'path': 'other.yml'},
                         {'head_branch': 'other'}, {'head_sha': 'd' * 40}, {'event': 'push'}):
            with self.subTest(mutation=mutation), self.assertRaises(DeliveryError):
                unstarted_proof(self.gh, self.controller.app, {**original, **mutation}, ci_checkpoint(self.record))
        self.assertEqual(self.record['ci_jobs'], 6)

    def test_unknown_reservation_and_duplicate_run_ids_are_rejected(self):
        self.add_run(102, 'b' * 32)
        self.gh.responses['commits?sha=automation/delivery-state&path=state.json&per_page=50'] = []
        with self.assertRaises(DeliveryError): self.controller.release_ci_reservations(self.record, [102])
        with self.assertRaises(DeliveryError): self.controller.release_ci_reservations(self.record, [101, 101])
        self.assertEqual(self.record['ci_jobs'], 6)

    def test_future_failed_queue_is_released_and_blocked_without_automatic_retry(self):
        self.record['status'] = 'validating'
        self.controller.reconcile(self.record)
        self.assertEqual(self.record['status'], 'blocked')
        self.assertEqual(self.record['ci_jobs'], 5)
        self.assertIn('reservation was released', self.record['blocked_reason'])
        self.controller.reconcile(self.record)
        self.assertEqual(self.record['ci_jobs'], 5)
        self.assertEqual(self.gh.dispatched, [])

    def test_executed_failure_is_not_treated_as_an_unstarted_queue(self):
        self.gh.responses['actions/runs/101/attempts/1/jobs?per_page=100']['jobs'][0]['runner_id'] = 9
        self.assertFalse(self.controller.release_capacity_failure(self.record, self.gh.runs[101]))
        self.assertEqual(self.record['ci_jobs'], 6)

    def test_dispatch_journals_the_exact_reservation_before_starting_ci(self):
        self.record.update(ci_jobs=0, ci_runs=0)
        self.controller.start_ci(self.record, preflight=True)
        reservation = self.record['ci_reservations'][self.record['ci_id']]
        self.assertEqual(reservation['slots'], 1)
        self.assertEqual(reservation['control_sha'], MAIN)
        self.assertEqual(reservation['baseline_sha'], MERGE)
        self.assertEqual(len(self.gh.dispatched), 1)

    def test_explicit_reconciliation_action_does_not_resume_or_dispatch(self):
        with tempfile.TemporaryDirectory() as folder:
            event = Path(folder) / 'event.json'
            event.write_text(json.dumps({'inputs': {'action': 'release-ci-reservations',
                                                    'issue_key': 'ULLVX-4', 'ci_run_ids': '101'}}))
            with patch.dict('os.environ', {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_EVENT_PATH': str(event)}):
                self.controller.command()
        self.assertEqual(self.record['ci_jobs'], 5)
        self.assertEqual(self.record['status'], 'blocked')
        self.assertEqual(self.gh.dispatched, [])

    def test_reconciliation_action_requires_an_authorized_human(self):
        with tempfile.TemporaryDirectory() as folder:
            event = Path(folder) / 'event.json'
            event.write_text(json.dumps({'inputs': {'action': 'release-ci-reservations',
                                                    'issue_key': 'ULLVX-4', 'ci_run_ids': '101'}}))
            with patch.dict('os.environ', {'GITHUB_EVENT_NAME': 'workflow_dispatch',
                            'GITHUB_EVENT_PATH': str(event), 'GITHUB_ACTOR': 'other'}):
                with self.assertRaises(DeliveryError): self.controller.command()
        self.assertEqual(self.record['ci_jobs'], 6)

    def test_explicit_resume_reuses_unstarted_reservation_without_increasing_the_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            event = Path(folder) / 'event.json'
            event.write_text(json.dumps({'inputs': {'action': 'resume', 'issue_key': 'ULLVX-4'}}))
            with patch.dict('os.environ', {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_EVENT_PATH': str(event)}):
                self.controller.command()
        self.assertEqual(self.record['ci_jobs'], 6)
        self.assertEqual(self.record['status'], 'validating')
        self.assertEqual(self.record['ci_phase'], 'preflight')
        self.assertEqual(self.record['agent_tasks'], 9)
        self.assertEqual(len(self.gh.dispatched), 1)


class CostControlTests(unittest.TestCase):
    def test_review_standard_requires_version_and_separates_blocking_defects_from_observations(self):
        finding = {'path': 'backend/chatapp/src/main/java/Example.java', 'line': 1, 'priority': 'P2',
                   'message': 'Applying a reversed range discards the previous bound. Preserve applied state on invalid input.'}
        report = {'standard_version': REVIEW_STANDARD, 'source_sha': MAIN, 'verdict': 'changes_requested',
                  'summary': 'Invalid input changes applied state.', 'findings': [finding]}
        validate_documents('reviewer', {'review.json': json.dumps(report)})
        report['standard_version'] = 'unknown'
        with self.assertRaises(DeliveryError): validate_documents('reviewer', {'review.json': json.dumps(report)})
        report['standard_version'] = REVIEW_STANDARD
        finding['priority'] = 'P3'
        with self.assertRaises(DeliveryError): validate_documents('reviewer', {'review.json': json.dumps(report)})
        report.update(verdict='pass', findings=[], observations=[finding])
        validate_documents('reviewer', {'review.json': json.dumps(report)})
        report.update(verdict='changes_requested')
        with self.assertRaises(DeliveryError): validate_documents('reviewer', {'review.json': json.dumps(report)})



    def test_scoped_planning_feedback_skips_only_unaffected_upstream_roles(self):
        reviews = [{'body': 'See inline comments.'}]
        prefix = 'docs/work-items/ULLVX-4/'
        self.assertEqual(planning_revision_role('ULLVX-4', reviews, [{'path': prefix + 'test-plan.md'}]), 'qe-strategy')
        self.assertEqual(planning_revision_role('ULLVX-4', reviews, [{'path': prefix + 'implementation-plan.md'}]), 'designer')
        self.assertEqual(planning_revision_role('ULLVX-4', reviews, [{'path': prefix + 'spec.md'}]), 'analyst')
        self.assertEqual(planning_revision_role('ULLVX-4', [{'body': 'Also change behavior'}],
                                              [{'path': prefix + 'test-plan.md'}]), 'analyst')
        self.assertEqual(planning_revision_role('ULLVX-4', reviews, [{'path': None}]), 'analyst')

    def test_context_projection_preserves_failed_evidence_and_required_acceptance_inputs(self):
        record = {'key': 'ULLVX-4', 'issue': {'title': 'Feature'},
                  'documents': dict.fromkeys(('spec.md', 'decisions.md', 'implementation-plan.md', 'test-plan.md'), 'required'),
                  'feedback': 'Old implementation revision feedback',
                  'evidence': {'baseline_tests_preserved': True, 'reports': [
                      {'mode': mode, 'passed': 1, 'failed': 1, 'tests': [
                          {'name': 'passing', 'result': 'Passed'}, {'name': 'failed', 'result': 'Failed'}]}
                      for mode in ('baseline', 'proposed')]}}
        qe = new_task(record, 'qe-assess', MAIN, MAIN)
        self.assertEqual(qe['feedback'], '')
        self.assertIn('spec.md', qe['documents'])
        self.assertIn('test-plan.md', qe['documents'])
        self.assertEqual(len(qe['evidence']['reports'][0]['tests']), 1)
        self.assertEqual(len(qe['evidence']['reports'][1]['tests']), 2)
        engineer = new_task(record, 'engineer', MAIN, MAIN)
        self.assertEqual(engineer['feedback'], record['feedback'])
        self.assertTrue(all(r['tests'] == [{'name': 'failed', 'result': 'Failed'}] for r in engineer['evidence']['reports']))
        record['evidence']['baseline_tests_preserved'] = False
        self.assertEqual(len(new_task(record, 'qe-assess', MAIN, MAIN)['evidence']['reports'][0]['tests']), 2)

    def test_unchanged_ledger_is_not_published_again(self):
        gh = FakeGitHub()
        controller = Controller(gh, FakeJira())
        controller.save()
        self.assertEqual(gh.number, 0)
        controller.state['marker'] = 'updated'
        controller.save()
        count = gh.number
        controller.save()
        self.assertEqual(gh.number, count)




    def archive(self, files):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode='w:gz') as archive:
            for name, content in files:
                info = tarfile.TarInfo(name)
                info.size = len(content)
                archive.addfile(info, io.BytesIO(content))
        return data.getvalue()

    def test_source_snapshot_only_exposes_app_context_and_uses_no_git_configuration(self):
        data = self.archive([('repo/backend/chatapp/src/main/java/Example.java', b'let value = 1'),
                             ('repo/.git/config', b''), ('repo/.env', b''),
                             ('repo/CLAUDE.md', b''), ('repo/Scripts/unrelated.py', b''),
                             ('repo/docs/work-items/ULLVX-4/spec.md', b'required spec')])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'source'
            baseline = source_snapshot(data, root, 'ULLVX-4')
            self.assertEqual(baseline, {'backend/chatapp/src/main/java/Example.java': 'let value = 1'})
            self.assertEqual(sorted(p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()),
                             ['backend/chatapp/src/main/java/Example.java', 'docs/work-items/ULLVX-4/spec.md'])

    def test_source_snapshot_rejects_traversal_and_duplicate_entries(self):
        for files in ([('repo/backend/chatapp/src/main/java/../../outside.java', b'bad')],
                      [('repo/backend/chatapp/src/main/java/Example.java', b'one'), ('repo/backend/chatapp/src/main/java/Example.java', b'two')]):
            with tempfile.TemporaryDirectory() as folder, self.assertRaises(DeliveryError):
                source_snapshot(self.archive(files), Path(folder) / 'source', 'ULLVX-4')

    def test_source_snapshot_rejects_swift_symlinks(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode='w:gz') as archive:
            member = tarfile.TarInfo('repo/backend/chatapp/src/main/java/Example.java')
            member.type = tarfile.SYMTYPE
            member.linkname = '../../outside'
            archive.addfile(member)
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(DeliveryError):
            source_snapshot(data.getvalue(), Path(folder) / 'source', 'ULLVX-4')

    def test_diff_context_keeps_code_and_omits_duplicate_infrastructure(self):
        other = ('diff --git a/Scripts/delivery/ci.py b/Scripts/delivery/ci.py\n'
                 '--- a/Scripts/delivery/ci.py\n+++ b/Scripts/delivery/ci.py\n@@ -1 +1 @@\n-old\n+new\n')
        self.assertEqual(implementation_diff(other + PATCH), PATCH)




if __name__ == '__main__':
    unittest.main()
