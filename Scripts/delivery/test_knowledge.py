"""Knowledge boundaries, provenance and graph validation. No services or model calls."""

from datetime import date
import io
import re
from pathlib import Path
import shutil
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from core import DeliveryError, KNOWLEDGE_ROOT, knowledge_path, patch_paths
from knowledge import (MAX_PAGE_WORDS, anchors, check_repository, reading_manifest,
                       validate_links, validate_page, validate_pages)
from worker import collect_patch, implementation_diff, source_snapshot

ROOT = Path(__file__).resolve().parents[2]
SHA = 'a' * 40


def pages():
    return {p.relative_to(ROOT).as_posix(): p.read_text()
            for p in (ROOT / 'docs/knowledge').rglob('*.md')}


def materialize(folder, values):
    for name, value in values.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)


def archive(values):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode='w:gz') as target:
        for path, text in values.items():
            value = text.encode()
            member = tarfile.TarInfo('repo/' + path)
            member.size = len(value)
            target.addfile(member, io.BytesIO(value))
    return data.getvalue()


class KnowledgeTests(unittest.TestCase):
    def test_real_graph_has_valid_metadata_links_and_decision_catalog(self):
        report = check_repository(ROOT)
        self.assertGreaterEqual(report['pages'], 14)
        self.assertLessEqual(report['words'], 6000)

    def test_engineer_can_publish_bounded_current_knowledge_but_qe_cannot(self):
        baseline = {**pages(), 'backend/chatapp/src/main/java/Example.java': 'class Example {}\n'}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            materialize(root, baseline)
            path = root / 'docs/knowledge/contracts/conversations.md'
            original = path.read_text()
            reference = 'b' * 40 if re.search(r'^Reviewed-source: `a{40}`$', original, re.M) else 'a' * 40
            updated, count = re.subn(r'^Reviewed-source: `[0-9a-f]{40}`$',
                                     'Reviewed-source: `' + reference + '`', original, flags=re.M)
            self.assertEqual(count, 1)
            self.assertNotEqual(updated, original)
            path.write_text(updated)
            patch_text = collect_patch(baseline, root, 'engineer')
            self.assertEqual(patch_paths(patch_text), ['docs/knowledge/contracts/conversations.md'])
            self.assertEqual(implementation_diff(patch_text), patch_text)
            for role in ('qe-tests', 'analyst', 'reviewer'):
                with self.assertRaises(DeliveryError): collect_patch(baseline, root, role)

    def test_numbered_decision_can_be_added_but_other_markdown_paths_remain_protected(self):
        path = 'docs/knowledge/decisions/0005-new-constraint.md'
        self.assertTrue(knowledge_path(path))
        for protected in ('docs/history/new.md', 'docs/work-items/ULLVX-1/spec.md',
                          'docs/knowledge/operators.md', 'docs/knowledge/.local.md',
                          'docs/knowledge/decisions/../private.md', '.local/knowledge.md'):
            patch_text = 'diff --git a/'+protected+' b/'+protected+'\n--- a/'+protected+'\n+++ b/'+protected+'\n'
            with self.assertRaises(DeliveryError): patch_paths(patch_text)
        with self.assertRaises(DeliveryError):
            patch_paths('--- a/'+path+'\n+++ b/'+path+'\n', tests_only=True)

    def test_snapshot_includes_current_knowledge_and_excludes_history_and_operator_files(self):
        values = {**pages(), 'backend/chatapp/src/main/java/Example.java': 'class Example {}',
                  'docs/history/index.md': 'historical text', 'docs/local-setup.md': 'operator text',
                  '.local/notes.md': 'local text', 'CLAUDE.md': 'personal instructions'}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve() / 'source'
            baseline = source_snapshot(archive(values), root, 'ULLVX-1')
            self.assertTrue(set(pages()) <= set(baseline))
            self.assertFalse((root / 'docs/history').exists())
            self.assertFalse((root / 'docs/local-setup.md').exists())
            self.assertFalse((root / 'CLAUDE.md').exists())
            manifest = reading_manifest('analyst', baseline, SHA)
            self.assertEqual(manifest['source_sha'], SHA)
            self.assertTrue(manifest['available'])
            self.assertEqual(manifest['start_with'][0], KNOWLEDGE_ROOT+'index.md')
            self.assertIn(KNOWLEDGE_ROOT+'product.md', manifest['start_with'])
            self.assertFalse(manifest['history_included'])

    def test_old_source_without_knowledge_stays_explicitly_unavailable(self):
        manifest = reading_manifest('engineer', {'backend/chatapp/src/main/java/Example.java': ''}, SHA)
        self.assertFalse(manifest['available'])
        self.assertEqual(manifest['start_with'], [])
        validate_pages({})

    def test_partial_or_oversized_knowledge_and_duplicate_contracts_are_rejected(self):
        values = pages()
        values.pop('docs/knowledge/product.md')
        with self.assertRaises(DeliveryError): validate_pages(values)
        path = 'docs/knowledge/product.md'
        text = pages()[path]
        for changed in (text+'\n'+'word '*(MAX_PAGE_WORDS+1), text.replace('Status: Current','Status: Approved'),
                        text.replace('Reviewed-source:', 'Unverified-source:'), text.replace('2026-12-09', '2099-12-09')):
            with self.assertRaises(DeliveryError): validate_page(path, changed)
        values = pages(); values[path] += '\n**P-1:** duplicate rule\n'
        with self.assertRaises(DeliveryError): validate_pages(values)

    def test_aggregate_context_limit_and_uncatalogued_decision_are_rejected(self):
        values = {p: text + '\n' + 'word ' * max(0, 600 - len(text.split())) for p, text in pages().items()}
        with self.assertRaises(DeliveryError): validate_pages(values)
        values = pages()
        values['docs/knowledge/decisions/0005-new-decision.md'] = values['docs/knowledge/decisions/0004-runtime-and-verification.md']
        with self.assertRaises(DeliveryError): validate_pages(values)
        values['docs/knowledge/decisions/index.md'] += '\n[New decision](0005-new-decision.md)\n'
        validate_pages(values)

    def test_all_roles_have_bounded_starting_lists_and_no_history(self):
        from core import ROLES
        for role in ROLES:
            manifest = reading_manifest(role, pages(), SHA)
            self.assertTrue(set(manifest['start_with']) <= set(manifest['files']))
            self.assertLessEqual(len(manifest['start_with']), 5)
            self.assertFalse(manifest['history_included'])

    def test_engineer_knowledge_patch_round_trips_through_the_trusted_controller(self):
        from controller import Controller
        from test_delivery import FakeGitHub, FakeJira
        values = pages()
        path = 'docs/knowledge/contracts/conversations.md'
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve(); materialize(root, values)
            revised = values[path] + '\nA reviewed contract clarification.\n'
            (root / path).write_text(revised)
            proposal = collect_patch(values, root, 'engineer')
            gh = FakeGitHub()
            gh.files[SHA, path] = values[path]
            controller = Controller(gh, FakeJira())
            record = {'key': 'ULLVX-1'}
            controller.apply_patch(record, {'source_sha': SHA, 'role': 'engineer'}, proposal,
                                   {'implementation.md': 'Reviewed backend change with knowledge clarification.'})
            self.assertEqual(gh.content(path, record['code_head']), revised)
            self.assertEqual(gh.dispatched, [])

    def test_invalid_proposed_knowledge_stops_before_maven_and_publishes_a_diagnostic(self):
        import ci
        import json
        import subprocess
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as folder:
            root, evidence = Path(folder).resolve() / 'source', Path(folder).resolve() / 'evidence'
            materialize(root, pages())
            target = root / 'docs/knowledge/product.md'
            target.write_text(target.read_text().replace('Status: Current', 'Status: Wrong'))
            environment = {'DELIVERY_SOURCE_SHA': SHA, 'DELIVERY_CI_MODE': 'proposed',
                           'DELIVERY_CHECK_ID': 'a' * 32, 'DELIVERY_SOURCE_DIR': str(root),
                           'DELIVERY_EVIDENCE_DIR': str(evidence)}
            results = [subprocess.CompletedProcess([], 0, SHA.encode(), b''),
                       subprocess.CompletedProcess([], 0, b'', b'java.specification.version = 25')]
            with patch('ci.os.environ', environment), patch('ci.subprocess.run', side_effect=results), \
                 patch('ci.run_maven') as maven, redirect_stdout(io.StringIO()):
                self.assertEqual(ci.run(), 1)
                maven.assert_not_called()
            report = json.loads((evidence / 'summary.json').read_text())
            self.assertEqual(report['failure_kind'], 'knowledge')
            self.assertTrue(report['build_errors'])
            self.assertFalse(report['retryable'])

    def test_source_knowledge_symlink_is_rejected_before_read(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            materialize(root, pages())
            path = root / 'docs/knowledge/product.md'
            path.unlink()
            path.symlink_to(root / 'outside.md')
            with self.assertRaises(DeliveryError): check_repository(root)

    def test_broken_links_anchors_and_repository_escape_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            page = root / 'docs/knowledge/index.md'
            materialize(root, {'docs/knowledge/index.md': '# Existing heading\n'})
            for link in ('[missing](missing.md)', '[escape](../../../outside.md)',
                         '[bad anchor](index.md#missing)', '[bad scheme](file:///private/notes)'):
                with self.assertRaises(DeliveryError): validate_links(root, page, link)
            validate_links(root, page, '[valid](index.md#existing-heading)')
            self.assertEqual(anchors('# One\n# One\n'), {'one', 'one-1'})

    def test_unknown_knowledge_entry_is_never_read_or_published(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            materialize(root, pages())
            (root / 'docs/knowledge/operator-private.md').write_text('not application knowledge')
            with self.assertRaises(DeliveryError): collect_patch(pages(), root, 'engineer')

    def test_knowledge_deletion_and_duplicate_decision_numbers_are_rejected(self):
        values = pages()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve(); materialize(root, values)
            (root / 'docs/knowledge/product.md').unlink()
            with self.assertRaises(DeliveryError): collect_patch(values, root, 'engineer')
        values['docs/knowledge/decisions/0001-duplicate.md'] = values['docs/knowledge/decisions/0001-local-data.md']
        with self.assertRaises(DeliveryError): validate_pages(values)


if __name__ == '__main__':
    unittest.main()
