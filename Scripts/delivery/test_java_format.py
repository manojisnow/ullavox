"""Formatting boundaries and supply pins. External tools are mocked in this suite."""

import hashlib
import io
import json
from contextlib import redirect_stdout
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from core import DeliveryError
from java_format import (VERSION, OPTIONS, formatting_scope, format_java_files,
                         prepare_formatter, validate_configuration, verify_binary)
from worker import collect_patch
import worker

APP = 'backend/chatapp/src/main/java/Example.java'
TEST = 'backend/chatapp/src/test/java/ExampleTest.java'


class FormatterTests(unittest.TestCase):
    def configuration(self, root, version=VERSION, extra=''):
        for name in ('backend/pom.xml', 'backend/chatapp/pom.xml'):
            path = root / name; path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('<project><build><googleJavaFormat><version>' + version + '</version>' +
                            extra + '</googleJavaFormat></build></project>')

    def binary(self, root):
        path = root / 'formatter'
        path.write_bytes(b'formatter-fixture')
        return path, hashlib.sha256(path.read_bytes()).hexdigest()

    def test_pinned_maven_configuration_is_required_before_any_download(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.configuration(root)
            validate_configuration(root)
            for version, extra in (('2.0.0', ''), (VERSION, '<style>AOSP</style>')):
                self.configuration(root, version, extra)
                with patch('java_format.subprocess.run') as run, self.assertRaises(DeliveryError):
                    prepare_formatter(root, root)
                run.assert_not_called()

    def test_binary_hash_and_regular_file_are_required(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); binary, digest = self.binary(root)
            verify_binary(binary, digest)
            with self.assertRaises(DeliveryError): verify_binary(binary, '0' * 64)
            link = root / 'link'; link.symlink_to(binary)
            with self.assertRaises(DeliveryError): verify_binary(link, digest)

    def test_scope_keeps_previous_feature_changes_and_respects_qe_boundaries(self):
        self.assertEqual(formatting_scope([], [APP, TEST, 'docs/knowledge/testing.md'], 'engineer'), sorted([APP, TEST]))
        self.assertEqual(formatting_scope([], [APP, TEST], 'qe-tests'), [TEST])
        self.assertEqual(formatting_scope([APP], [], 'engineer'), [APP])

    def test_formatting_only_revision_produces_a_patch_without_running_project_programs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve(); binary, digest = self.binary(root)
            path = root / APP; path.parent.mkdir(parents=True); before = 'class Example{int value=1;}\n'
            path.write_text(before)
            baseline = {APP: before}
            self.assertEqual(collect_patch(baseline, root, 'engineer'), '')
            after = b'class Example {\n  int value = 1;\n}\n'
            with patch('java_format.subprocess.run', return_value=subprocess.CompletedProcess([], 0, after, b'')) as run:
                changed = format_java_files(root, 'engineer', formatting_scope([], [APP], 'engineer'), binary, digest)
                self.assertEqual(run.call_args.args[0], [str(binary), *OPTIONS, '-'])
                self.assertEqual(run.call_args.kwargs['env'], {'PATH': os.defpath})
            self.assertEqual(changed, [APP])
            self.assertIn('+  int value = 1;', collect_patch(baseline, root, 'engineer'))

    def test_collector_threat_detection_receives_the_normalized_patch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            trusted, agent = root / 'trusted', root / 'agent'
            trusted.mkdir(); (agent / 'output').mkdir(parents=True)
            binary, digest = self.binary(trusted)
            target = trusted / 'google-java-format'; binary.rename(target)
            before = 'class Example{int value=1;}\n'
            source = agent / 'source'; path = source / APP
            path.parent.mkdir(parents=True); path.write_text(before)
            task = {'id': 'a' * 32, 'key': 'ULLVX-4', 'role': 'engineer',
                    'source_sha': '1' * 40, 'control_sha': '2' * 40}
            (trusted / 'task.json').write_text(json.dumps(task))
            (trusted / 'baseline.json').write_text(json.dumps({APP: before}))
            (trusted / 'format-scope.json').write_text(json.dumps([APP]))
            (agent / 'output/implementation.md').write_text('Implementation for ULLVX-4 preserves behavior and relies on CI for validation.')
            envelope = root / 'agent-output.json'
            envelope.write_text(json.dumps({'items': [{'type': 'noop', 'message': 'Completed'}]}))
            real_path = Path
            def paths(value):
                return envelope if str(value) == '/tmp/gh-aw/agent_output.json' else real_path(value)
            def normalize(baseline_root, role, names, binary):
                return format_java_files(baseline_root, role, names, binary, digest)
            formatted = b'class Example {\n  int value = 1;\n}\n'
            with patch('worker.__file__', str(trusted / 'worker.py')), patch('worker.ROOT', agent), \
                 patch('worker.Path', side_effect=paths), patch('worker.format_java_files', side_effect=normalize), \
                 patch('java_format.subprocess.run', return_value=subprocess.CompletedProcess([], 0, formatted, b'')), \
                 redirect_stdout(io.StringIO()):
                worker.collect()
            result = json.loads((trusted / 'result/result.json').read_text())
            message = json.loads(envelope.read_text())['items'][0]['message']
            self.assertEqual(result['formatting']['normalized_files'], [APP])
            self.assertIn('+  int value = 1;', result['patch'])
            self.assertIn(json.dumps(result), message)

    def test_read_only_roles_production_edits_from_qe_and_nonjava_inputs_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve(); binary, digest = self.binary(root)
            for role, name in (('reviewer', APP), ('qe-tests', APP), ('engineer', 'backend/pom.xml')):
                with patch('java_format.subprocess.run') as run, self.assertRaises(DeliveryError):
                    format_java_files(root, role, [name], binary, digest)
                run.assert_not_called()

    def test_formatter_errors_do_not_publish_raw_output_or_change_source(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve(); binary, digest = self.binary(root)
            path = root / APP; path.parent.mkdir(parents=True); path.write_text('broken syntax')
            with patch('java_format.subprocess.run', return_value=subprocess.CompletedProcess([], 1, b'', b'private diagnostic')):
                with self.assertRaises(DeliveryError) as error:
                    format_java_files(root, 'engineer', [APP], binary, digest)
                self.assertNotIn('private diagnostic', str(error.exception))
                self.assertEqual(path.read_text(), 'broken syntax')

    def test_formatter_does_not_read_symlinks_or_modify_unselected_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve(); binary, digest = self.binary(root)
            source = root / APP; source.parent.mkdir(parents=True)
            target = root / 'unselected.java'; target.write_text('class Untouched {}')
            source.symlink_to(target)
            with patch('java_format.subprocess.run') as run, self.assertRaises(DeliveryError):
                format_java_files(root, 'engineer', [APP], binary, digest)
            run.assert_not_called()
            self.assertEqual(target.read_text(), 'class Untouched {}')


if __name__ == '__main__':
    unittest.main()
