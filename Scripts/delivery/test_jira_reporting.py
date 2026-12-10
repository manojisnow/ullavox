"""Jira reporting recovery through the configured CLI, without live services."""

import copy
import io
import json
import subprocess
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from core import DeliveryError, Jira
import test_delivery as lifecycle


class JiraReportingTests(unittest.TestCase):
    def setUp(self):
        self.harness = lifecycle.DeliveryTests()
        self.harness.setUp()
        self.controller = self.harness.controller
        self.record = self.harness.record()
        self.record.update(status='implementation-review', code_pr=54, code_head='d' * 40)
        with patch('shutil.which', return_value='/usr/bin/acli'):
            self.jira = self.controller.jira = Jira()
        self.comments, self.calls = [], []
        self.status = 'To Do'
        self.bad_ack = False
        self.view_override = None

    def execute(self, args, **kwargs):
        op = args[3:]
        self.calls.append(op)
        if op[:2] == ['comment', 'list']:
            payload = b'not a JSON document'
        elif op[0] == 'view':
            value = {'key': 'ULLVX-4', 'fields': {'comment': {
                'comments': self.comments, 'startAt': 0, 'total': len(self.comments)}}}
            payload = json.dumps(self.view_override or value).encode()
        elif op[:2] == ['comment', 'create']:
            text = op[op.index('--body') + 1]
            self.comments.append({'body': {'type': 'doc', 'content': [
                {'type': 'paragraph', 'content': [{'type': 'text', 'text': text}]}]}})
            if self.bad_ack:
                self.bad_ack = False
                return subprocess.CompletedProcess(args, 1, b'', b'connection ended')
            payload = b'Comment created'
        elif op[0] == 'search':
            payload = json.dumps([{'key': 'ULLVX-4', 'fields': {'status': {'name': self.status}}}]).encode()
        elif op[0] == 'transition':
            self.status = op[op.index('--status') + 1]
            payload = b''
        else:
            raise AssertionError('Unexpected CLI command')
        return subprocess.CompletedProcess(args, 0, payload, b'')

    def sync(self):
        with patch('core.subprocess.run', side_effect=self.execute), redirect_stdout(io.StringIO()):
            self.controller.sync_jira(self.record)

    def test_seven_queued_milestones_replay_once_and_board_catches_up(self):
        self.record['jira_pending_events'] = [{'id': f'{i:064x}', 'text': f'Milestone {i}'} for i in range(7)]
        self.record['jira_sync_error'] = 'ACLI returned invalid JSON for comment list'
        self.sync()
        self.sync()
        self.assertEqual(len(self.comments), 8)  # Seven queued plus current review milestone.
        self.assertEqual(self.record['jira_pending_events'], [])
        self.assertNotIn('jira_sync_error', self.record)
        self.assertEqual(self.status, 'In Review')
        self.assertEqual(self.harness.gh.dispatched, [])
        created = [c[c.index('--body') + 1] for c in self.calls if c[:2] == ['comment', 'create']]
        self.assertEqual([body.split('\n')[0] for body in created[:7]], [f'Milestone {i}' for i in range(7)])

    def test_lost_acknowledgement_is_deduplicated_using_raw_adf(self):
        self.bad_ack = True
        self.sync()
        self.assertEqual(len(self.record['jira_pending_events']), 1)
        self.assertEqual(self.status, 'In Review')
        self.sync()
        self.assertEqual(len(self.comments), 1)
        self.assertEqual(self.record['jira_pending_events'], [])
        self.assertNotIn('jira_sync_error', self.record)

    def test_incomplete_or_unproven_history_preserves_queue_and_updates_status(self):
        good = {'key': 'ULLVX-4', 'fields': {'comment': {'comments': [], 'startAt': 0, 'total': 0}}}
        cases = []
        for field, value in [('total', 2), ('startAt', 1), ('total', False), ('isLast', False)]:
            issue = copy.deepcopy(good)
            issue['fields']['comment'][field] = value
            cases.append(issue)
        missing = copy.deepcopy(good)
        del missing['fields']['comment']['total']
        cases += [missing, {'key': 'OTHER-1', 'fields': good['fields']}, {'key': 'ULLVX-4', 'fields': {}}]
        for issue in cases:
            with self.subTest(issue=issue):
                self.view_override = issue
                self.sync()
                self.assertEqual(self.comments, [])
                self.assertEqual(len(self.record['jira_pending_events']), 1)
                self.assertIn('jira_sync_error', self.record)
                self.assertEqual(self.status, 'In Review')
        self.assertEqual(self.harness.gh.dispatched, [])

    def test_authentication_or_command_failure_does_not_try_another_read(self):
        failed = subprocess.CompletedProcess([], 1, b'', b'rejected')
        with patch('core.subprocess.run', return_value=failed) as run:
            with self.assertRaises(DeliveryError):
                self.jira.comments('ULLVX-4')
        self.assertEqual(run.call_count, 1)

    def test_healthy_paginated_json_does_not_need_view(self):
        result = subprocess.CompletedProcess([], 0, b'[{"body":"existing"}]', b'')
        with patch('core.subprocess.run', return_value=result) as run:
            self.assertEqual(self.jira.comments('ULLVX-4'), [{'body': 'existing'}])
        self.assertEqual(run.call_count, 1)

    def test_unreadable_fallback_is_not_treated_as_empty_history(self):
        result = subprocess.CompletedProcess([], 0, b'private response', b'')
        with patch('core.subprocess.run', return_value=result), self.assertRaises(DeliveryError) as error:
            self.jira.announce('ULLVX-4', 'A milestone', event='e' * 64)
        self.assertNotIn('private response', str(error.exception))
        self.assertIn('view', str(error.exception))


if __name__ == '__main__':
    unittest.main()
