"""Blocked review recovery and Jira delivery use fake services, never real access."""

import copy
import io
import json
import subprocess
import tempfile
from pathlib import Path
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from core import DeliveryError, Jira, WORKFLOW
import test_delivery as lifecycle
import test_planning as planning

MAIN, HEAD = lifecycle.MAIN, planning.ORIGINAL


class BlockedReviewTests(unittest.TestCase):
    def setUp(self):
        self.harness = lifecycle.DeliveryTests(); self.harness.setUp()
        self.controller, self.gh = self.harness.controller, self.harness.gh
        self.record = self.harness.record()
        self.record.update(status='blocked', blocked_stage='validating', blocked_reason='Quality gate failed',
                           code_pr=54, code_head=HEAD, approved_plan=planning.BASE,
                           agent_tasks=5, ai_credits=100, revisions=0, ci_jobs=2, ci_id='c' * 32)
        self.pr = {'number': 54, 'state': 'open', 'merged': False,
                   'head': {'sha': HEAD, 'ref': 'delivery/implement/ULLVX-4', 'repo': {'full_name': self.gh.repo}},
                   'base': {'ref': 'main', 'repo': {'full_name': self.gh.repo}}}
        self.gh.pulls[54] = self.pr
        self.run_state = 'completed'
        self.controller.runs = lambda name: ([{'id': 100, 'display_title': 'Delivery CI ' + self.record['ci_id'],
                                              'status': self.run_state}] if name == 'delivery-ci.yml' else [])

    def request(self, head=HEAD, ident=1):
        review = self.harness.review(head, 'CHANGES_REQUESTED', ident)
        review['body'] = 'Correct the formatting while preserving the approved behavior.'
        self.gh.reviews[54] = [review]
        return review

    def test_request_changes_on_blocked_draft_queues_engineer_once(self):
        self.request()
        self.record.update(ready_head=HEAD, qe={'verdict': 'pass'}, peer={'verdict': 'pass'})
        self.controller.reconcile(self.record)
        self.assertEqual(self.record['status'], 'queued')
        self.assertEqual(self.record['next_role'], 'engineer')
        self.assertEqual(self.record['revisions'], 1)
        self.assertEqual(self.record['handled_review'], 1)
        self.assertEqual(self.record['agent_tasks'], 5)
        for field in ('blocked_reason', 'blocked_stage', 'ready_head', 'qe', 'peer'):
            self.assertNotIn(field, self.record)
        self.assertEqual(self.gh.dispatched, [])

    def test_full_tick_dispatches_exactly_one_bounded_revision_and_polling_does_not_repeat_it(self):
        self.request()
        with redirect_stdout(io.StringIO()):
            self.controller.tick()
            self.controller.tick()
        self.assertEqual(self.record['status'], 'working')
        self.assertEqual(self.record['task']['role'], 'engineer')
        self.assertEqual(self.record['task']['source_sha'], HEAD)
        self.assertEqual(self.record['task']['approved_plan'], planning.BASE)
        self.assertEqual(self.record['agent_tasks'], 6)
        self.assertEqual(self.record['ai_credits'], 225)
        self.assertEqual(self.record['ci_jobs'], 2)
        self.assertEqual(len(self.gh.dispatched), 1)
        self.assertIn(WORKFLOW, self.gh.dispatched[0][0])

    def test_plain_comments_and_comment_only_reviews_do_not_trigger_paid_work(self):
        self.gh.comments[54] = [{'body': 'Please fix it', 'user': {'login': 'owner', 'type': 'User'}}]
        self.gh.reviews[54] = [self.harness.review(HEAD, 'COMMENTED')]
        self.controller.reconcile(self.record)
        self.assertEqual(self.record['status'], 'blocked')
        self.assertEqual(self.gh.dispatched, [])

    def test_stale_unauthorized_bot_and_consumed_requests_are_ignored(self):
        for case in ('stale', 'unauthorized', 'bot', 'consumed'):
            self.record['handled_review'] = 0
            review = self.request(head='f' * 40 if case == 'stale' else HEAD)
            if case == 'unauthorized': review['user']['login'] = 'stranger'
            if case == 'bot': review['user']['type'] = 'Bot'
            if case == 'consumed': self.record['handled_review'] = 1
            self.controller.reconcile(self.record)
            self.assertEqual(self.record['status'], 'blocked', case)
            self.assertEqual(self.record['revisions'], 0, case)

    def test_approval_or_dismissal_supersedes_an_older_request(self):
        for decision in ('APPROVED', 'DISMISSED'):
            review = self.request()
            self.gh.reviews[54] = [review, self.harness.review(HEAD, decision, 2)]
            self.controller.reconcile(self.record)
            self.assertEqual(self.record['status'], 'blocked')
            self.assertEqual(self.record['revisions'], 0)

    def test_active_ci_is_not_cancelled_or_raced(self):
        self.request(); self.run_state = 'in_progress'
        self.controller.reconcile(self.record)
        self.assertEqual(self.record['status'], 'blocked')
        self.assertEqual(self.record['revisions'], 0)
        self.assertEqual(self.gh.dispatched, [])

    def test_completed_proposed_build_failures_and_timeouts_return_to_the_engineer(self):
        for status in ('build-failure', 'validation-timeout'):
            harness = lifecycle.DeliveryTests(); harness.setUp()
            record = harness.record(); record.update(approved_plan=planning.BASE)
            harness.controller.start_ci(record, preflight=True)
            harness.controller.accept_ci(record, harness.ci_result(record))
            record['code_head'] = HEAD
            harness.controller.start_ci(record)
            run = harness.ci_result(record, 'proposed', status)
            key = (run['id'], 'delivery-ci-report-proposed-' + str(run['id']) + '-1')
            value = json.loads(harness.gh.artifacts[key]['summary.json'])
            value['quality_errors'] = ['Spotless formatting violations']
            harness.gh.artifacts[key]['summary.json'] = json.dumps(value)
            harness.controller.accept_ci(record, run)
            self.assertEqual(record['status'], 'queued')
            self.assertEqual(record['next_role'], 'engineer')
            self.assertIn('Spotless formatting violations', record['feedback'])
            self.assertEqual(record['revisions'], 1)

    def test_pending_human_review_takes_priority_after_ci_and_joins_the_same_repair(self):
        for status in ('pass', 'build-failure'):
            harness = lifecycle.DeliveryTests(); harness.setUp()
            record = harness.record(); record.update(approved_plan=planning.BASE)
            harness.controller.start_ci(record, preflight=True)
            harness.controller.accept_ci(record, harness.ci_result(record))
            record.update(code_head=HEAD, code_pr=54)
            harness.controller.start_ci(record)
            run = harness.ci_result(record, 'proposed', status)
            run.update(status='completed', display_title='Delivery CI ' + record['ci_id'])
            harness.controller.runs = lambda name: [run]
            harness.gh.responses['actions/runs/' + str(run['id']) + '/attempts/1/jobs?per_page=100'] = {
                'jobs': [{'name': 'validation (proposed)', 'runner_id': 1, 'steps': [{'name': 'verify'}]}]}
            harness.gh.pulls[54] = {'number': 54, 'head': {'sha': HEAD}, 'state': 'open', 'merged': False}
            review = harness.review(HEAD, 'CHANGES_REQUESTED')
            review['body'] = 'Correct this behavior before independent assessment.'
            harness.gh.reviews[54] = [review]
            harness.controller.reconcile(record)
            self.assertEqual(record['status'], 'queued')
            self.assertEqual(record['next_role'], 'engineer')
            self.assertEqual(record['revisions'], 1)
            self.assertIn('Correct this behavior', record['feedback'])
            if status == 'build-failure': self.assertIn('build-failure', record['feedback'])

    def test_unknown_ci_status_does_not_spend_on_a_revision(self):
        self.request()
        self.controller.runs = lambda name: []
        self.controller.reconcile(self.record)
        self.assertEqual(self.record['status'], 'blocked')
        self.assertEqual(self.record['revisions'], 0)
        self.assertEqual(self.gh.dispatched, [])

    def test_pending_publication_and_baseline_only_failures_need_their_own_recovery(self):
        self.request(); self.record['pending_worker'] = {'run': 10}
        self.controller.reconcile(self.record)
        self.assertEqual(self.record['status'], 'blocked')
        self.record.pop('pending_worker'); self.record.pop('code_pr')
        self.controller.reconcile(self.record)
        self.assertEqual(self.record['status'], 'blocked')

    def test_accepted_engineering_blocker_is_not_replayed_as_pending_publication(self):
        docs = {'implementation.md': 'Status: Blocked\nThe required infrastructure repair needs a reviewed workflow update.'}
        run = self.harness.worker_result(self.record, 'engineer', docs)
        self.controller.accept_worker(self.record, run)
        self.assertNotIn('pending_worker', self.record)
        self.assertEqual(self.record['resume_role'], 'engineer')
        with tempfile.TemporaryDirectory() as folder:
            event = Path(folder) / 'event.json'
            event.write_text(json.dumps({'inputs': {'action': 'resume', 'issue_key': 'ULLVX-4'}}))
            with patch.dict('os.environ', {'GITHUB_EVENT_NAME': 'workflow_dispatch',
                        'GITHUB_EVENT_PATH': str(event), 'GITHUB_ACTOR': 'owner'}):
                self.controller.command()
        self.assertEqual(self.record['next_role'], 'engineer')
        self.assertIn('reviewed workflow update', self.record['feedback'])
        self.assertNotIn('declared_block_role', self.record)

    def test_current_review_can_resume_a_declared_engineering_blocker(self):
        docs = {'implementation.md': 'Status: Blocked\nThe required infrastructure repair needs a reviewed workflow update.'}
        run = self.harness.worker_result(self.record, 'engineer', docs)
        self.controller.accept_worker(self.record, run)
        self.request()
        self.controller.reconcile(self.record)
        self.assertEqual(self.record['next_role'], 'engineer')
        self.assertEqual(self.record['revisions'], 1)
        self.assertIn('reviewed workflow update', self.record['feedback'])

    def test_closed_or_merged_pr_does_not_trigger_revision_or_bypass_delivery_gates(self):
        self.request(); self.pr.update(state='closed', merged=True)
        self.controller.reconcile(self.record)
        self.assertEqual(self.record['status'], 'blocked')
        self.assertEqual(self.record['agent_tasks'], 5)
        self.assertEqual(self.gh.dispatched, [])

    def test_revision_and_task_limits_remain_enforced(self):
        for limit in ('revisions', 'agent_tasks'):
            self.setUp(); self.request()
            self.record[limit] = 2 if limit == 'revisions' else 12
            with redirect_stdout(io.StringIO()), self.assertRaises(DeliveryError): self.controller.tick()
            self.assertEqual(self.record['status'], 'blocked')
            self.assertEqual(self.record['ai_credits'], 100)
            self.assertEqual(self.record['ci_jobs'], 2)
            self.assertEqual(self.gh.dispatched, [])
        self.assertEqual(self.record['agent_tasks'], 12)

    def infrastructure_update(self, product_change=False):
        planning.fixture(self.gh)
        for sha in (planning.BASE, planning.ORIGINAL, planning.UPSTREAM, planning.UPDATED):
            nodes = self.gh.responses['git/trees/' + sha + '?recursive=1']['tree']
            next(n for n in nodes if n['path'] == 'README.md')['sha'] = 'readme-v1'
            node = next(n for n in nodes if n['path'] == planning.PRODUCT)
            node['sha'] = 'feature' if sha in (planning.ORIGINAL, planning.UPDATED) else 'product-v1'
            nodes.append({'path': 'Scripts/delivery/test_knowledge.py', 'mode': '100644', 'type': 'blob',
                          'sha': 'repaired' if sha in (planning.UPSTREAM, planning.UPDATED) else 'original'})
        if product_change:
            for sha in (planning.UPSTREAM, planning.UPDATED):
                next(n for n in self.gh.responses['git/trees/' + sha + '?recursive=1']['tree']
                     if n['path'] == planning.PRODUCT)['sha'] = 'new-product'
        self.pr['head']['sha'] = planning.UPDATED

    def test_reviewed_infrastructure_merge_updates_blocked_head_without_spending(self):
        self.infrastructure_update()
        self.request()  # A request on the old head is not silently transferred.
        self.controller.reconcile(self.record)
        self.assertEqual(self.record['code_head'], planning.UPDATED)
        self.assertEqual(self.record['status'], 'blocked')
        self.assertEqual(len(self.record['implementation_main_updates']), 1)
        self.assertEqual(self.record['ci_jobs'], 2)
        self.request(planning.UPDATED, 2)
        self.controller.reconcile(self.record)
        self.assertEqual(self.record['status'], 'queued')
        self.assertEqual(self.record['next_role'], 'engineer')

    def test_product_updates_and_arbitrary_edits_remain_blocked(self):
        self.infrastructure_update(product_change=True)
        self.request(planning.UPDATED)
        with self.assertRaises(DeliveryError): self.controller.reconcile(self.record)
        self.assertEqual(self.record['code_head'], HEAD)
        self.assertEqual(self.record['revisions'], 0)
        self.assertEqual(self.gh.dispatched, [])


class JiraResponseTests(unittest.TestCase):
    def adapter(self):
        with patch('shutil.which', return_value='/usr/bin/acli'): return Jira()

    def test_successful_mutations_accept_plain_acknowledgements_and_empty_bodies(self):
        jira = self.adapter()
        for arguments, body in ((('comment', 'create', '--key', 'ULLVX-4'), b'Created comment'),
                                (('transition', '--key', 'ULLVX-4'), b'')):
            with patch('core.subprocess.run', return_value=subprocess.CompletedProcess([], 0, body, b'')):
                self.assertIsNone(jira.command(*arguments))

    def test_reads_require_json_and_diagnostics_name_operation_without_response_text(self):
        jira = self.adapter()
        for arguments, body in ((('search', '--json'), b'private response'),
                                (('comment', 'list', '--json'), b'')):
            with patch('core.subprocess.run', return_value=subprocess.CompletedProcess([], 0, body, b'')):
                with self.assertRaises(DeliveryError) as error: jira.command(*arguments)
                self.assertNotIn('private response', str(error.exception))
                self.assertIn('search' if arguments[0] == 'search' else 'comment list', str(error.exception))

    def test_status_search_rejects_missing_or_ambiguous_issue_data(self):
        jira = self.adapter()
        for rows in ([], [{'key': 'ULLVX-4', 'fields': {}}], [{'key': 'OTHER-1'}]):
            with patch.object(jira, 'command', return_value=rows), self.assertRaises(DeliveryError):
                jira.transition('ULLVX-4', 'In Review')

    def test_real_adapter_replays_comments_and_transitions_without_parsing_mutation_acknowledgements(self):
        harness = lifecycle.DeliveryTests(); harness.setUp()
        controller, record = harness.controller, harness.record()
        controller.jira = self.adapter()
        comments, status = [], ['To Do']
        def execute(args, **kwargs):
            op = args[3:]
            if op[:2] == ['comment', 'list']: payload = json.dumps(comments).encode()
            elif op[:2] == ['comment', 'create']:
                comments.append({'body': op[op.index('--body') + 1]}); payload = b'Comment created'
            elif op[0] == 'search':
                payload = json.dumps([{'key': 'ULLVX-4', 'fields': {'status': {'name': status[0]}}}]).encode()
            elif op[0] == 'transition': status[0] = op[op.index('--status') + 1]; payload = b''
            else: raise AssertionError('Unexpected CLI command')
            return subprocess.CompletedProcess(args, 0, payload, b'')
        with patch('core.subprocess.run', side_effect=execute):
            record.update(status='working', task={'role': 'analyst'})
            controller.sync_jira(record)
            record.update(status='planning-review', plan_pr=52)
            controller.sync_jira(record)
            controller.sync_jira(record)
        self.assertEqual(len(comments), 2)
        self.assertEqual(status[0], 'In Review')
        self.assertNotIn('jira_sync_error', record)
        self.assertEqual(record['jira_pending_events'], [])
        self.assertEqual(harness.gh.dispatched, [])

    def test_lost_comment_acknowledgement_is_deduplicated_on_replay(self):
        harness = lifecycle.DeliveryTests(); harness.setUp()
        controller, record = harness.controller, harness.record()
        controller.jira = self.adapter()
        comments, failed = [], [False]
        def execute(args, **kwargs):
            op = args[3:]
            if op[:2] == ['comment', 'list']:
                return subprocess.CompletedProcess(args, 0, json.dumps(comments).encode(), b'')
            if op[:2] == ['comment', 'create']:
                comments.append({'body': op[op.index('--body') + 1]})
                if not failed[0]:
                    failed[0] = True
                    return subprocess.CompletedProcess(args, 1, b'', b'connection ended')
            if op[0] == 'search':
                return subprocess.CompletedProcess(args, 0, json.dumps([{'key': 'ULLVX-4', 'fields': {'status': {'name': 'In Review'}}}]).encode(), b'')
            return subprocess.CompletedProcess(args, 0, b'', b'')
        record.update(status='planning-review', plan_pr=52)
        with patch('core.subprocess.run', side_effect=execute), redirect_stdout(io.StringIO()):
            controller.sync_jira(record)
            self.assertEqual(len(record['jira_pending_events']), 1)
            controller.sync_jira(record)
        self.assertEqual(len(comments), 1)
        self.assertEqual(record['jira_pending_events'], [])
        self.assertNotIn('jira_sync_error', record)

    def test_outage_retains_intermediate_milestones_and_replays_them_in_order(self):
        harness = lifecycle.DeliveryTests(); harness.setUp()
        record, controller = harness.record(), harness.controller
        original = controller.jira.announce
        with patch.object(controller.jira, 'announce', side_effect=DeliveryError('Jira unavailable')), redirect_stdout(io.StringIO()):
            record.update(status='working', task={'role': 'analyst'})
            controller.sync_jira(record)
            record.update(status='planning-review', plan_pr=52)
            controller.sync_jira(record)
        self.assertEqual(len(record['jira_pending_events']), 2)
        controller.sync_jira(record)
        self.assertEqual(len(controller.jira.notifications), 2)
        self.assertIn('Planning started', controller.jira.notifications[0][1])
        self.assertIn('Plan ready for review', controller.jira.notifications[1][1])
        self.assertEqual(record['jira_pending_events'], [])
        self.assertNotIn('jira_sync_error', record)
        controller.sync_jira(record)
        self.assertEqual(len(controller.jira.notifications), 2)
        self.assertEqual(harness.gh.dispatched, [])

    def test_blocked_validation_catches_up_to_its_jira_lane(self):
        harness = lifecycle.DeliveryTests(); harness.setUp()
        record = harness.record(); record.update(status='blocked', blocked_stage='validating', blocked_reason='Quality gate failed')
        harness.controller.sync_jira(record)
        self.assertEqual(harness.jira.transitions[-1], ('ULLVX-4', 'In Validation'))


if __name__ == '__main__':
    unittest.main()
