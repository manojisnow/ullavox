"""Main-update proofs and current-head approval gates. No services or model calls."""

import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core import DeliveryError
from planning import clean_main_merges
import test_delivery as lifecycle

BASE, ORIGINAL, UPSTREAM, UPDATED, MAIN = (c * 40 for c in '1234a')
SPEC = 'docs/work-items/ULLVX-4/spec.md'
PRODUCT = 'backend/chatapp/src/main/java/Example.java'


def fixture(gh):
    versions = {
        BASE: {PRODUCT: 'product-v1', 'README.md': 'readme-v1'},
        ORIGINAL: {PRODUCT: 'product-v1', 'README.md': 'readme-v1', SPEC: 'plan-v1'},
        UPSTREAM: {PRODUCT: 'product-v2', 'README.md': 'readme-v2'},
        UPDATED: {PRODUCT: 'product-v2', 'README.md': 'readme-v2', SPEC: 'plan-v1'},
    }
    for sha, files in versions.items():
        gh.responses['git/commits/' + sha] = {'tree': {'sha': sha}, 'parents': []}
        gh.responses['git/trees/' + sha + '?recursive=1'] = {
            'tree': [{'path': p, 'mode': '100644', 'type': 'blob', 'sha': value} for p, value in files.items()]}
    gh.responses['git/commits/' + UPDATED]['parents'] = [{'sha': ORIGINAL}, {'sha': UPSTREAM}]
    gh.responses['compare/' + UPSTREAM + '...' + MAIN] = {
        'status': 'ahead', 'merge_base_commit': {'sha': UPSTREAM}}
    gh.responses['compare/' + ORIGINAL + '...' + UPSTREAM] = {
        'status': 'diverged', 'merge_base_commit': {'sha': BASE}}


class PlanningMergeProofTests(unittest.TestCase):
    def setUp(self):
        self.gh = lifecycle.FakeGitHub()
        fixture(self.gh)

    def prove(self):
        return clean_main_merges(self.gh, ORIGINAL, UPDATED, MAIN, 'ULLVX-4')

    def test_clean_main_update_keeps_plan_and_returns_auditable_provenance(self):
        self.assertEqual(self.prove(), [{'previous': ORIGINAL, 'head': UPDATED,
                         'main_parent': UPSTREAM, 'verified_against_main': MAIN}])

    def test_manual_spec_edit_or_extra_product_edit_is_rejected(self):
        path = 'git/trees/' + UPDATED + '?recursive=1'
        original = copy.deepcopy(self.gh.responses[path])
        for name in (SPEC, PRODUCT):
            self.gh.responses[path] = copy.deepcopy(original)
            next(n for n in self.gh.responses[path]['tree'] if n['path'] == name)['sha'] = 'manual-edit'
            with self.assertRaises(DeliveryError): self.prove()

    def test_new_spec_file_from_main_is_not_silently_adopted(self):
        new = {'path': 'docs/work-items/ULLVX-4/extra.md', 'mode': '100644', 'type': 'blob', 'sha': 'new-plan'}
        for sha in (UPSTREAM, UPDATED):
            self.gh.responses['git/trees/' + sha + '?recursive=1']['tree'].append(new)
        with self.assertRaises(DeliveryError): self.prove()

    def test_merge_conflicts_and_nonmerge_commits_require_human_reconciliation(self):
        original = 'git/trees/' + ORIGINAL + '?recursive=1'
        next(n for n in self.gh.responses[original]['tree'] if n['path'] == PRODUCT)['sha'] = 'branch-edit'
        with self.assertRaises(DeliveryError): self.prove()
        fixture(self.gh)
        self.gh.responses['git/commits/' + UPDATED]['parents'] = [{'sha': ORIGINAL}]
        with self.assertRaises(DeliveryError): self.prove()

    def test_foreign_upstream_and_incomplete_tree_are_rejected(self):
        self.gh.responses['compare/' + UPSTREAM + '...' + MAIN]['merge_base_commit']['sha'] = BASE
        with self.assertRaises(DeliveryError): self.prove()
        fixture(self.gh)
        self.gh.responses['git/trees/' + UPDATED + '?recursive=1']['truncated'] = True
        with self.assertRaises(DeliveryError): self.prove()

    def test_repeated_clean_updates_are_verified_in_order(self):
        upstream2, updated2 = '5' * 40, '6' * 40
        for new, old in ((upstream2, UPSTREAM), (updated2, UPDATED)):
            self.gh.responses['git/commits/' + new] = {'tree': {'sha': new}, 'parents': []}
            self.gh.responses['git/trees/' + new + '?recursive=1'] = copy.deepcopy(
                self.gh.responses['git/trees/' + old + '?recursive=1'])
            self.gh.responses['git/trees/' + new + '?recursive=1']['tree'].append(
                {'path': 'CHANGES.md', 'mode': '100644', 'type': 'blob', 'sha': 'new-changelog'})
        self.gh.responses['git/commits/' + updated2]['parents'] = [{'sha': UPDATED}, {'sha': upstream2}]
        self.gh.responses['compare/' + upstream2 + '...' + MAIN] = {
            'status': 'ahead', 'merge_base_commit': {'sha': upstream2}}
        self.gh.responses['compare/' + UPDATED + '...' + upstream2] = {
            'status': 'diverged', 'merge_base_commit': {'sha': UPSTREAM}}
        result = clean_main_merges(self.gh, ORIGINAL, updated2, MAIN, 'ULLVX-4')
        self.assertEqual([a['head'] for a in result], [UPDATED, updated2])

    def test_matching_head_is_idempotent(self):
        self.assertEqual(clean_main_merges(self.gh, ORIGINAL, ORIGINAL, MAIN, 'ULLVX-4'), [])


class PlanningGateTests(unittest.TestCase):
    def setUp(self):
        self.harness = lifecycle.DeliveryTests(); self.harness.setUp()
        self.controller, self.gh = self.harness.controller, self.harness.gh
        self.record = self.harness.record()
        self.record.update(status='planning-review', plan_pr=52, plan_head=ORIGINAL,
                           agent_tasks=3, ai_credits=40, revisions=0)
        fixture(self.gh)
        self.pr = {'number': 52, 'state': 'open', 'merged': False, 'merge_commit_sha': MAIN,
                   'head': {'sha': UPDATED, 'ref': 'delivery/plan/ULLVX-4', 'repo': {'full_name': self.gh.repo}},
                   'base': {'ref': 'main', 'repo': {'full_name': self.gh.repo}}}
        self.gh.pulls[52] = self.pr

    def test_open_updated_plan_waits_for_current_approval_without_spending(self):
        self.gh.reviews[52] = [self.harness.review(ORIGINAL)]
        self.controller.review(self.record, True)
        self.assertEqual(self.record['status'], 'planning-review')
        self.assertEqual(self.record['plan_head'], UPDATED)
        self.assertEqual(self.record['plan_source'], UPSTREAM)
        self.assertEqual(len(self.record['planning_main_updates']), 1)
        self.assertEqual(self.gh.dispatched, [])
        self.controller.review(self.record, True)
        self.assertEqual(len(self.record['planning_main_updates']), 1)

    def test_current_approval_and_merge_start_only_baseline_ci(self):
        self.pr.update(merged=True, state='closed')
        self.gh.reviews[52] = [self.harness.review(UPDATED)]
        self.controller.review(self.record, True)
        self.assertEqual(self.record['approved_plan'], MAIN)
        self.assertEqual(self.record['plan_approved_head'], UPDATED)
        self.assertEqual(self.record['ci_mode'], 'baseline')
        self.assertEqual(len(self.gh.dispatched), 1)
        self.assertEqual(self.gh.dispatched[0][0], 'actions/workflows/delivery-ci.yml/dispatches')
        self.assertEqual((self.record['agent_tasks'], self.record['ai_credits'], self.record['revisions']), (3, 40, 0))

    def test_stale_approval_does_not_authorize_merged_updated_plan(self):
        self.pr.update(merged=True, state='closed')
        self.gh.reviews[52] = [self.harness.review(ORIGINAL)]
        with self.assertRaises(DeliveryError): self.controller.review(self.record, True)
        self.assertEqual(self.gh.dispatched, [])

    def test_wrong_repository_or_branch_cannot_be_adopted(self):
        for where, field, value in (('head', 'ref', 'other'), ('base', 'ref', 'other')):
            old = self.pr[where][field]; self.pr[where][field] = value
            with self.assertRaises(DeliveryError): self.controller.review(self.record, True)
            self.pr[where][field] = old
        self.pr['head']['repo']['full_name'] = 'foreign/repository'
        with self.assertRaises(DeliveryError): self.controller.review(self.record, True)
        self.assertEqual(self.record['plan_head'], ORIGINAL)

    def test_implementation_head_changes_still_invalidate_gates(self):
        self.record.update(code_pr=52, code_head=ORIGINAL)
        with self.assertRaises(DeliveryError): self.controller.review(self.record, False)
        self.assertEqual(self.gh.dispatched, [])

    def test_explicit_resume_recovers_existing_blocked_plan_without_replanning(self):
        self.record.update(status='blocked', blocked_stage='planning-review',
                           blocked_reason='PR branch changed outside the controller; reconcile it manually')
        self.pr.update(merged=True, state='closed')
        self.gh.reviews[52] = [self.harness.review(UPDATED)]
        with tempfile.TemporaryDirectory() as folder:
            event = Path(folder) / 'event.json'
            event.write_text(json.dumps({'inputs': {'action': 'resume', 'issue_key': 'ULLVX-4'}}))
            with patch.dict('os.environ', {'GITHUB_EVENT_NAME': 'workflow_dispatch',
                        'GITHUB_EVENT_PATH': str(event), 'GITHUB_ACTOR': 'owner'}):
                self.controller.command()
                self.controller.reconcile(self.record)
        self.assertEqual(self.record['status'], 'validating')
        self.assertEqual(self.record['agent_tasks'], 3)
        self.assertEqual(len(self.gh.dispatched), 1)
        self.assertEqual(self.record['ci_jobs'], 1)


if __name__ == '__main__':
    unittest.main()
