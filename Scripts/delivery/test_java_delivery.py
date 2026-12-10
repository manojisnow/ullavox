"""Java delivery contracts. Every external command is mocked; no service or model calls."""

import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import ci
from core import CI_JAVA, CI_PROFILE, DeliveryError, Jira, patch_paths
from controller import Controller
from test_delivery import MAIN, MERGE
import test_delivery as lifecycle


class JavaEvidenceTests(unittest.TestCase):
    def xml(self, root, content=None):
        target = root / 'backend/chatapp/target/surefire-reports/TEST-example.xml'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content or '<testsuite tests="1" failures="0" errors="0" skipped="0">'
                          '<testcase classname="example.Test" name="testBehavior"/></testsuite>')
        return target

    def test_junit_pass_fail_error_and_skipped_are_recorded(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.xml(root, '<testsuite tests="4" failures="1" errors="1" skipped="1">'
                     '<testcase classname="Test" name="pass"/>'
                     '<testcase classname="Test" name="fail"><failure/></testcase>'
                     '<testcase classname="Test" name="error"><error/></testcase>'
                     '<testcase classname="Test" name="skip"><skipped/></testcase></testsuite>')
            self.assertEqual([t['result'] for t in ci.junit_reports(root)], ['Passed', 'Failed', 'Failed', 'Skipped'])

    def test_missing_incomplete_duplicate_or_entity_xml_cannot_pass(self):
        bad = ['<testsuite tests="2"><testcase classname="Test" name="one"/></testsuite>',
               '<testsuite tests="2"><testcase classname="Test" name="one"/><testcase classname="Test" name="one"/></testsuite>',
               '<!DOCTYPE testsuite><testsuite tests="0"/>',
               '<testsuite tests="1" failures="1"><testcase classname="Test" name="one"/></testsuite>']
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaises(DeliveryError): ci.junit_reports(root)
            for xml in bad:
                self.xml(root, xml)
                with self.assertRaises(DeliveryError): ci.junit_reports(root)

    def test_junit_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = self.xml(root)
            target.unlink()
            other = root / 'other.xml'; other.write_text('private')
            target.symlink_to(other)
            with self.assertRaises(DeliveryError): ci.junit_reports(root)

    def harness(self, exit_code=0, timed_out=False, xml=True, failure=False, java='25'):
        with tempfile.TemporaryDirectory() as folder:
            root, evidence = Path(folder) / 'source', Path(folder) / 'evidence'
            root.mkdir()
            if xml:
                self.xml(root, '<testsuite tests="1" failures="1"><testcase classname="Test" name="fails"><failure/></testcase></testsuite>' if failure else None)
            env = {'DELIVERY_SOURCE_SHA': MAIN, 'DELIVERY_CI_MODE': 'baseline',
                   'DELIVERY_CHECK_ID': 'a' * 32, 'DELIVERY_SOURCE_DIR': str(root),
                   'DELIVERY_EVIDENCE_DIR': str(evidence)}
            def phase(root, evidence):
                (evidence / 'maven.log').write_text('')
                return {'name': 'verify', 'exit_code': exit_code, 'timed_out': timed_out}
            commands = [subprocess.CompletedProcess([], 0, MAIN.encode(), b''),
                        subprocess.CompletedProcess([], 0, b'', ('java.specification.version = '+java).encode())]
            with patch('ci.os.environ', env), patch('ci.subprocess.run', side_effect=commands), \
                 patch('ci.run_maven', side_effect=phase), redirect_stdout(io.StringIO()):
                code = ci.run()
            return code, json.loads((evidence / 'summary.json').read_text())

    def test_quality_diagnostics_keep_actionable_rules_without_raw_log_text(self):
        log = "[ERROR] The following files had format violations:\n[ERROR]     src/main/java/Example.java\nprivate unrelated output"
        errors = ci.quality_diagnostics(log)
        self.assertEqual(errors, ['Spotless formatting violations', 'Affected file: backend/chatapp/src/main/java/Example.java'])
        self.assertEqual(ci.quality_diagnostics('unrelated output'), [])

    def test_maven_and_xml_must_both_pass(self):
        code, report = self.harness()
        self.assertEqual(code, 0)
        self.assertEqual(report['profile'], CI_PROFILE)
        self.assertTrue(Controller.valid_ci_pass(report))
        for arguments in ({'exit_code': 1}, {'timed_out': True}, {'xml': False},
                          {'failure': True}, {'java': '21'}):
            code, report = self.harness(**arguments)
            self.assertEqual(code, 1)
            self.assertNotEqual(report['status'], 'pass')
            self.assertFalse(report['retryable'])

    def test_timeout_terminates_process_group_and_preserves_log(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch('ci.subprocess.Popen') as popen, patch('ci.os.killpg') as terminate:
                proc = popen.return_value
                proc.wait.side_effect = [subprocess.TimeoutExpired('mvn', 600), -15]
                proc.returncode = -15
                value = ci.run_maven(root, root)
                self.assertTrue(value['timed_out'])
                terminate.assert_called_once()
                self.assertTrue((root / 'maven.log').exists())
                args = popen.call_args[0][0]
                self.assertIn('verify', args)
                self.assertIn('clean', args)
                self.assertNotIn('-DskipTests', args)
                self.assertTrue(popen.call_args.kwargs['start_new_session'])

    def test_java_boundary_blocks_resources_build_files_frontend_and_non_test_qe_edits(self):
        from test_delivery import PATCH
        for path in ('backend/chatapp/pom.xml', 'backend/chatapp/src/main/resources/application.properties',
                     'frontend/src/App.java', 'backend/chatapp/src/test/java/../private.java'):
            with self.assertRaises(DeliveryError):
                patch_paths(PATCH.replace('backend/chatapp/src/main/java/Example.java', path))
        with self.assertRaises(DeliveryError): patch_paths(PATCH, tests_only=True)
        self.assertTrue(patch_paths(PATCH.replace('/main/java/', '/test/java/'), tests_only=True))

    def test_baseline_cache_is_reused_and_java_failures_never_automatically_retry(self):
        harness = lifecycle.DeliveryTests(); harness.setUp()
        record = harness.record(); record.update(approved_plan=MERGE)
        harness.controller.start_ci(record, preflight=True)
        harness.controller.accept_ci(record, harness.ci_result(record))
        record['code_head'] = MAIN
        harness.controller.start_ci(record)
        self.assertEqual(record['ci_mode'], 'proposed')
        harness.controller.accept_ci(record, harness.ci_result(record, 'proposed', 'infrastructure-failure', temporary=True))
        self.assertEqual(record['status'], 'blocked')
        self.assertEqual(record['ci_jobs'], 2)
        self.assertEqual(record['agent_tasks'], 0)


class JiraCLITests(unittest.TestCase):
    def adapter(self):
        with patch('shutil.which', return_value='/usr/bin/acli'): return Jira()

    def test_missing_cli_stops_without_authentication_fallback(self):
        with patch('shutil.which', return_value=None), patch('core.subprocess.run') as run:
            with self.assertRaises(DeliveryError): Jira()
            run.assert_not_called()

    def test_only_project_ullvx_with_ready_label_can_be_admitted(self):
        jira = self.adapter()
        with patch.object(jira, 'command', return_value=[{'key': 'ULLVX-1'}, {'key': 'OTHER-4'}]) as run, \
             patch.dict('os.environ', {'JIRA_DELIVERY_JQL': 'key = ULLVX-1 OR project = OTHER'}):
            self.assertEqual(jira.issues(), [{'key': 'ULLVX-1'}])
            self.assertIn('project = ULLVX AND labels = ai-ready', run.call_args.args[2])
            self.assertIn('AND (key = ULLVX-1 OR project = OTHER)', run.call_args.args[2])

    def test_intake_uses_fields_accepted_by_pinned_acli_and_allows_no_matches(self):
        jira = self.adapter()
        allowed = {'key', 'summary', 'description', 'issuetype', 'status', 'assignee', 'priority'}
        def search(*args):
            self.assertEqual(args[0], 'search')
            requested = set(args[args.index('--fields') + 1].split(','))
            self.assertLessEqual(requested, allowed)
            self.assertIn('description', requested)
            self.assertNotIn('updated', requested)
            return []
        with patch.object(jira, 'command', side_effect=search):
            self.assertEqual(jira.issues(), [])

    def test_unsupported_field_has_fixed_diagnostic_without_printing_cli_output(self):
        jira = self.adapter()
        failure = subprocess.CompletedProcess([], 1, b'', b"Error: field 'updated' is not allowed; synthetic private diagnostic")
        with patch('core.subprocess.run', return_value=failure):
            with self.assertRaises(DeliveryError) as error:
                jira.command('search', '--json')
            self.assertIn('unsupported search field', str(error.exception))
            self.assertNotIn('private diagnostic', str(error.exception))

    def test_existing_comment_marker_prevents_duplicate_without_editing(self):
        jira = self.adapter(); event = 'a' * 64
        with patch.object(jira, 'command', return_value=[{'body': 'Delivery event: '+event}]) as command:
            jira.announce('ULLVX-1', 'Planning is ready.', event)
            self.assertEqual(command.call_count, 1)
        with patch.object(jira, 'command', side_effect=[[], {}]) as command:
            jira.announce('ULLVX-1', 'Planning is ready.', event)
            self.assertEqual(command.call_args.args[:2], ('comment', 'create'))
            self.assertNotIn('--edit-last', command.call_args.args)

    def test_transition_skips_current_status_and_never_reopens_done(self):
        jira = self.adapter()
        for status, category in (('In Review', 'indeterminate'), ('Done', 'done')):
            with patch.object(jira, 'command', return_value=[{'key': 'ULLVX-1', 'fields': {'status': {'name': status, 'statusCategory': {'key': category}}}}]) as command:
                if status == 'Done':
                    with self.assertRaises(DeliveryError): jira.transition('ULLVX-1', 'In Review')
                else: jira.transition('ULLVX-1', 'In Review')
                self.assertEqual(command.call_count, 1)
        with patch.object(jira, 'command', side_effect=[[{'key': 'ULLVX-1', 'fields': {'status': {'name': 'To Do'}}}], None]) as command:
            jira.transition('ULLVX-1', 'In Progress')
            self.assertEqual(command.call_args.args, ('transition', '--key', 'ULLVX-1', '--status', 'In Progress', '--yes', '--json'))

    def test_cli_failure_has_fixed_diagnostic_and_never_invokes_login(self):
        jira = self.adapter()
        with patch('core.subprocess.run', return_value=subprocess.CompletedProcess([], 1, b'', b'synthetic private diagnostic')) as run:
            with self.assertRaises(DeliveryError) as error: jira.command('search', '--json')
            self.assertNotIn('private diagnostic', str(error.exception))
            self.assertEqual(run.call_args.args[0], ['acli', 'jira', 'workitem', 'search', '--json'])

    def test_incomplete_json_page_is_rejected(self):
        with self.assertRaises(DeliveryError): Jira.rows({'comments': [], 'total': 5}, 'comments')


if __name__ == '__main__':
    unittest.main()
