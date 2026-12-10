"""Contracts shared by the trusted controller and sandbox-output validator."""

import base64
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import urllib.parse
import uuid
import zipfile


STATE_BRANCH = 'automation/delivery-state'
WORKFLOW = 'delivery-agent.lock.yml'
ROLES = {'analyst', 'designer', 'qe-strategy', 'engineer', 'qe-tests', 'qe-assess', 'reviewer'}
DOCS = {
    'analyst': ('spec.md', 'decisions.md'),
    'designer': ('implementation-plan.md',),
    'qe-strategy': ('test-plan.md',),
    'engineer': ('implementation.md',),
    'qe-tests': ('test-authoring.md',),
    'qe-assess': ('qe-report.md', 'coverage.json'),
    'reviewer': ('review.json',),
}
WORD_LIMITS = {
    'spec.md': 600,
    'decisions.md': 220,
    'implementation-plan.md': 450,
    'test-plan.md': 650,
    'implementation.md': 300,
    'test-authoring.md': 250,
    'qe-report.md': 400,
}
CODE_ROOTS = ('backend/chatapp/src/main/java/', 'backend/chatapp/src/test/java/')
TEST_ROOTS = ('backend/chatapp/src/test/java/',)
KEY = re.compile(r'^ULLVX-[1-9][0-9]*$')
SHA = re.compile(r'^[0-9a-f]{40}$')
TASK = re.compile(r'^[0-9a-f]{32}$')
CI_JAVA = '25'
CI_PROFILE = 'java25-maven-knowledge-v2'
REVIEW_STANDARD = 'ullavox-pr-review-v1'

KNOWLEDGE_FILES = (
    'index.md', 'product.md', 'architecture.md', 'testing.md', 'glossary.md', 'appendix.md',
    'contracts/conversations.md', 'contracts/context-and-data.md', 'contracts/research.md',
    'decisions/index.md', 'decisions/0001-local-data.md', 'decisions/0002-explicit-context.md',
    'decisions/0003-bounded-research.md', 'decisions/0004-runtime-and-verification.md',
)
KNOWLEDGE_ROOT = 'docs/knowledge/'


def knowledge_path(path):
    return isinstance(path, str) and path.startswith(KNOWLEDGE_ROOT) and (
        path[len(KNOWLEDGE_ROOT):] in KNOWLEDGE_FILES or
        re.fullmatch(r'decisions/[0-9]{4}-[a-z][a-z0-9-]{0,60}\.md', path[len(KNOWLEDGE_ROOT):]) is not None)



class DeliveryError(Exception):
    """A deliberately non-sensitive operator diagnostic."""


class JiraJSONError(DeliveryError):
    """A successful CLI read returned an unreadable JSON response."""


def require(condition, message):
    if not condition:
        raise DeliveryError(message)


def issue_key(value):
    require(isinstance(value, str) and KEY.fullmatch(value), 'Unsupported Jira issue key')
    return value


def commit_sha(value):
    require(isinstance(value, str) and SHA.fullmatch(value), 'Invalid commit reference')
    return value


def task_id(value):
    require(isinstance(value, str) and TASK.fullmatch(value), 'Invalid task reference')
    return value


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def safe_text(value, limit=50000):
    require(isinstance(value, str) and len(value.encode()) <= limit, 'Text exceeds the delivery contract')
    return value


def safe_path(path, tests_only=False):
    p = PurePosixPath(path)
    roots = TEST_ROOTS if tests_only else CODE_ROOTS
    require(not p.is_absolute() and '..' not in p.parts and '\\' not in path, 'Unsafe patch path')
    require(not any(part.startswith('.') for part in p.parts), 'Hidden paths are protected')
    require((path.startswith(roots) and path.endswith('.java')) or
            (not tests_only and knowledge_path(path)), 'Patch touches a protected or unsupported file')
    return path


def patch_paths(patch, tests_only=False):
    safe_text(patch, 2_000_000)
    require('GIT binary patch' not in patch, 'Binary patches require human handling')
    require(not re.search(r'^(?:new|old|deleted|new file|deleted file) mode (?!100644)', patch, re.M),
            'File mode changes are not allowed')
    require(not re.search(r'^(?:rename|copy) (?:from|to) ', patch, re.M), 'Renames require human handling')
    paths = []
    for line in patch.splitlines():
        if line.startswith('diff --git '):
            match = re.fullmatch(r'diff --git a/(\S+) b/(\S+)', line)
            require(bool(match), 'Quoted or ambiguous diff paths require human handling')
            safe_path(match[1], tests_only)
            safe_path(match[2], tests_only)
            require(match[1] == match[2], 'Renames require human handling')
        if line.startswith(('--- ', '+++ ')):
            path = line[4:]
            require(path == '/dev/null' or path.startswith(('a/', 'b/')), 'Unsupported diff format')
            if path != '/dev/null':
                path = path[2:]
                safe_path(path, tests_only)
                if path not in paths:
                    paths.append(path)
    require(paths and len(paths) <= 40, 'Patch must change between one and forty supported Java or knowledge files')
    return paths


def approved_review(reviews, head, approvers):
    """A decisive review on another revision never approves the current head."""
    latest = {}
    for review in reviews:
        user = review.get('user', {})
        if user.get('type') != 'User' or user.get('login') not in approvers:
            continue
        if review.get('state') in ('APPROVED', 'CHANGES_REQUESTED', 'DISMISSED'):
            latest[user['login']] = review
    current = [r for r in latest.values() if r.get('commit_id') == head]
    return (any(r.get('state') == 'APPROVED' for r in current)
            and not any(r.get('state') == 'CHANGES_REQUESTED' for r in current))


def clean_detection(value):
    return isinstance(value, dict) and all(
        name in value and value[name] is False
        for name in ('prompt_injection', 'secret_leak', 'malicious_patch')
    )


def unpack_json_archive(data, names):
    """Read only allowlisted regular files in memory; never extract execution logs."""
    require(len(data) <= 20_000_000, 'Artifact exceeds download limit')
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        require(len(archive.infolist()) <= 500, 'Artifact contains too many entries')
        result = {}
        for name in names:
            matches = [i for i in archive.infolist() if i.filename == name]
            require(len(matches) <= 1, 'Duplicate artifact entry')
            if not matches:
                continue
            info = matches[0]
            require(info.file_size <= 2_500_000, 'Artifact file exceeds limit')
            require((info.external_attr >> 16) & 0o170000 != 0o120000, 'Artifact symlink rejected')
            result[name] = archive.read(info).decode('utf-8')
        return result
    except (ValueError, UnicodeError, zipfile.BadZipFile, RuntimeError) as error:
        raise DeliveryError('Invalid delivery artifact') from None


class GitHub:
    """gh consumes GH_TOKEN internally. Raw authentication diagnostics are suppressed."""

    def __init__(self, repository=None):
        require(bool(os.environ.get('GH_TOKEN')), 'GH_TOKEN is required; cached-login fallback is disabled')
        self.repo = repository or os.environ['GITHUB_REPOSITORY']
        require(re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', self.repo), 'Invalid repository')

    def api(self, path, method='GET', body=None, binary=False, missing=False, accept=None):
        require(path.startswith(('repos/' + self.repo + '/', 'repos/' + self.repo + '?')),
                'Cross-repository API request rejected')
        args = ['gh', 'api', path, '--method', method]
        require(accept in (None, 'application/vnd.github.diff'), 'Unsupported response format')
        if accept:
            args += ['--header', 'Accept: ' + accept]
        payload = None
        if body is not None:
            args += ['--input', '-']
            payload = json.dumps(body).encode()
        result = subprocess.run(args, input=payload, capture_output=True, timeout=90)
        if result.returncode:
            # HTTP status only; never report authentication output or response bodies.
            if missing and b'HTTP 404' in result.stderr:
                return None
            raise DeliveryError('GitHub API request failed; verify access in repository settings')
        if binary:
            return result.stdout
        return json.loads(result.stdout) if result.stdout else None

    def get(self, suffix, **kwargs):
        return self.api('repos/' + self.repo + '/' + suffix, **kwargs)

    def pages(self, suffix):
        values = []
        for page in range(1, 21):
            join = '&' if '?' in suffix else '?'
            batch = self.get(suffix + join + 'per_page=100&page=' + str(page))
            require(isinstance(batch, list), 'Unexpected GitHub list response')
            values.extend(batch)
            if len(batch) < 100:
                return values
        raise DeliveryError('GitHub result exceeds pagination limit')

    def content(self, path, ref, optional=False):
        value = self.get('contents/' + urllib.parse.quote(path, safe='/') + '?ref=' +
                         urllib.parse.quote(ref, safe=''), missing=optional)
        if value is None:
            return None
        require(value.get('encoding') == 'base64', 'Unsupported repository file response')
        return base64.b64decode(value['content']).decode()

    def main(self):
        return self.get('git/ref/heads/main')['object']['sha']

    def branch(self, name):
        return self.get('git/ref/heads/' + name, missing=True)

    def commit_files(self, branch, files, message, base=None):
        reference = self.branch(branch)
        parent = reference['object']['sha'] if reference else (base or self.main())
        tree = self.get('git/commits/' + parent)['tree']['sha']
        entries = []
        for path, content in files.items():
            require(not PurePosixPath(path).is_absolute() and '..' not in PurePosixPath(path).parts,
                    'Unsafe repository output path')
            entries.append({'path': path, 'mode': '100644', 'type': 'blob', 'content': content})
        new_tree = self.get('git/trees', method='POST', body={'base_tree': tree, 'tree': entries})['sha']
        if reference and new_tree == tree:
            return parent
        commit = self.get('git/commits', method='POST', body={
            'message': message, 'tree': new_tree, 'parents': [parent],
        })['sha']
        if reference:
            self.get('git/refs/heads/' + branch, method='PATCH', body={'sha': commit, 'force': False})
        else:
            self.get('git/refs', method='POST', body={'ref': 'refs/heads/' + branch, 'sha': commit})
        return commit

    def artifact(self, run_id, name, files):
        values = self.get('actions/runs/' + str(int(run_id)) + '/artifacts?per_page=100')['artifacts']
        matches = [a for a in values if a['name'] == name and not a['expired']]
        require(len(matches) == 1, 'Required artifact is missing or ambiguous')
        raw = self.get('actions/artifacts/' + str(matches[0]['id']) + '/zip', binary=True)
        return unpack_json_archive(raw, files)

    def comment(self, number, marker, body):
        text = '<!-- ullavox-delivery:' + marker + ' -->\n' + body
        comments = self.pages('issues/' + str(int(number)) + '/comments')
        matching = [c for c in comments if c.get('body', '').startswith(text.split('\n')[0])
                    and c.get('user', {}).get('type') == 'Bot']
        previous = max(matching, key=lambda c: c['id']) if matching else None
        if not previous or previous['body'] != text:
            self.get('issues/' + str(int(number)) + '/comments', method='POST', body={'body': text})


class Jira:
    """Use only the user's already-configured official ACLI. No auth setup or fallback."""

    def __init__(self):
        import shutil
        require(shutil.which('acli') is not None, 'Install and configure hosted ACLI before enabling delivery')

    def command(self, *args):
        result = subprocess.run(['acli', 'jira', 'workitem', *args], capture_output=True, timeout=90)
        if result.returncode:
            # Classify only this known CLI argument error; never publish raw diagnostics.
            diagnostic = (result.stdout + result.stderr).decode(errors='replace')
            if args[0] == 'search' and re.search(r"field '[a-z][a-z0-9_]*' is not allowed", diagnostic):
                raise DeliveryError('ACLI rejected an unsupported search field; update controller field selection')
            raise DeliveryError('ACLI Jira operation failed; verify configured access and request configuration')
        require(len(result.stdout) <= 2_000_000, 'ACLI response exceeds limit')
        # Mutation acknowledgements are not consumed as API objects. A successful
        # CLI command may print a human-readable acknowledgement or no body.
        if args[0] == 'transition' or args[:2] == ('comment', 'create'):
            return None
        operation = 'comment list' if args[:2] == ('comment', 'list') else args[0]
        if not result.stdout.strip():
            raise JiraJSONError('ACLI returned no JSON for ' + operation)
        try:
            return json.loads(result.stdout)
        except ValueError:
            raise JiraJSONError('ACLI returned invalid JSON for ' + operation) from None

    @staticmethod
    def rows(value, field):
        if isinstance(value, list):
            return value
        require(isinstance(value, dict) and isinstance(value.get(field), list), 'Unsupported ACLI ' + field + ' response shape')
        require(value.get('isLast', True) is True and
                (not value.get('total') or value['total'] == len(value[field])), 'ACLI returned incomplete pagination')
        return value[field]

    def issues(self):
        # Force project/label constraints outside any configurable JQL fragment.
        extra = os.environ.get('JIRA_DELIVERY_JQL', '').strip()
        require(not re.search(r'\border\s+by\b', extra, re.I), 'JIRA_DELIVERY_JQL must contain predicates only')
        jql = 'project = ULLVX AND labels = ai-ready AND statusCategory != Done'
        if extra:
            jql += ' AND (' + extra + ')'
        jql += ' ORDER BY created ASC'
        rows = self.rows(self.command('search', '--jql', jql, '--fields',
                         'key,summary,description,issuetype,status', '--paginate', '--json'), 'issues')
        require(len(rows) <= 500, 'Jira intake exceeds pilot limit')
        return [r for r in rows if isinstance(r, dict) and KEY.fullmatch(r.get('key', ''))]

    def transition(self, key, target):
        issue_key(key)
        require(target in ('In Progress', 'In Review', 'In Validation', 'Done'), 'Unsupported Jira status')
        # Use the same issue-envelope schema already exercised by intake search.
        rows = self.rows(self.command('search', '--jql', 'key = ' + key, '--fields',
                                      'key,status', '--limit', '2', '--json'), 'issues')
        require(len(rows) == 1 and isinstance(rows[0], dict) and rows[0].get('key') == key,
                'ACLI status search needs one exact issue')
        current = rows[0].get('fields', {}).get('status')
        require(isinstance(current, dict) and isinstance(current.get('name'), str),
                'ACLI issue status response is missing its status name')
        if current['name'] == target:
            return
        require(current.get('statusCategory', {}).get('key') != 'done', 'Completed Jira items cannot be reopened')
        self.command('transition', '--key', key, '--status', target, '--yes', '--json')

    def comments(self, key):
        issue_key(key)
        try:
            return self.rows(self.command('comment', 'list', '--key', key, '--paginate', '--json'), 'comments')
        except JiraJSONError:
            # Use the documented raw comment envelope through the same CLI.
            # Never guess around banners or treat unreadable history as empty.
            issue = self.command('view', key, '--fields', 'comment', '--json')
            require(isinstance(issue, dict) and issue.get('key') == key,
                    'ACLI comment view needs one exact issue')
            fields = issue.get('fields')
            history = fields.get('comment') if isinstance(fields, dict) else None
            require(isinstance(history, dict) and isinstance(history.get('comments'), list),
                    'ACLI comment view is missing its comment envelope')
            total, start = history.get('total'), history.get('startAt')
            require(type(total) is int and total >= 0 and type(start) is int and start == 0
                    and total == len(history['comments']) and history.get('isLast', True) is True,
                    'ACLI comment view returned incomplete history; queued updates retained')
            print('::notice::Jira comment-list JSON unavailable; verified complete comment view used')
            return history['comments']

    def announce(self, key, text, event=None):
        issue_key(key)
        safe_text(text, 4000)
        require(bool(text.strip()), 'Jira comment cannot be empty')
        require(event is None or re.fullmatch(r'[0-9a-f]{64}', event), 'Invalid Jira event reference')
        marker = 'Delivery event: ' + event if event else None
        if marker:
            comments = self.comments(key)
            require(all(isinstance(c, dict) for c in comments), 'ACLI comment list contains unsupported entries')
            if any(marker in adf_text(c.get('body')) for c in comments):
                return
        self.command('comment', 'create', '--key', key, '--body', text + ('\n\n' + marker if marker else ''), '--json')


def adf_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        if value.get('type') == 'text':
            return value.get('text', '')
        suffix = '\n' if value.get('type') in ('paragraph', 'heading', 'listItem', 'hardBreak') else ''
        return ''.join(adf_text(v) for v in value.get('content', [])) + suffix
    return ''


def task_evidence(record, role):
    evidence = record.get('evidence', {})
    if not evidence or role in ('analyst', 'designer', 'qe-strategy'):
        return {}
    value = {k: evidence[k] for k in ('url', 'source_sha', 'baseline_url', 'baseline_tests_preserved') if k in evidence}
    value['reports'] = []
    for report in evidence.get('reports', []):
        summary = {k: report[k] for k in ('mode', 'source_sha', 'status', 'passed', 'failed', 'skipped',
                   'reason', 'phase', 'build_errors', 'quality_errors', 'last_test', 'failure_lines', 'count_scope') if k in report}
        tests = report.get('tests', [])
        if role in ('engineer', 'qe-tests') or (report.get('mode') == 'baseline'
                                                and evidence.get('baseline_tests_preserved')):
            tests = [t for t in tests if t.get('result') != 'Passed']
        summary['tests'] = tests
        value['reports'].append(summary)
    return value


def new_task(record, role, source, control):
    require(role in ROLES, 'Unknown delivery role')
    names = (('spec.md', 'decisions.md', 'implementation-plan.md') if role == 'designer'
             else ('spec.md', 'decisions.md', 'test-plan.md') if role == 'qe-assess' else
             ('spec.md', 'decisions.md', 'implementation-plan.md', 'test-plan.md'))
    task = {
        'version': 1, 'id': uuid.uuid4().hex, 'key': issue_key(record['key']),
        'role': role, 'source_sha': commit_sha(source), 'control_sha': commit_sha(control),
        'issue': record['issue'], 'documents': {k: v for k, v in record.get('documents', {}).items() if k in names},
        'feedback': '' if role in ('qe-assess', 'reviewer') else record.get('feedback', ''),
        'evidence': task_evidence(record, role),
        'approved_plan': record.get('approved_plan'), 'code_pr': record.get('code_pr'),
    }
    if role == 'reviewer':
        task['qe_assessment'] = record.get('qe', {})
        task['review_standard'] = REVIEW_STANDARD
    return task


def validate_documents(role, outputs):
    for name in DOCS[role]:
        require(name in outputs, 'A required role output is missing')
        safe_text(outputs[name], 100000)
        require(len(outputs[name].strip()) >= 40, 'Role output is empty or too short')
        if name in WORD_LIMITS:
            require(len(outputs[name].split()) <= WORD_LIMITS[name],
                    name + ' exceeds its concise-output word limit')
    if role == 'analyst':
        spec = outputs['spec.md']
        require('Status: Draft' in spec and 'Approval: Pending human review' in spec,
                'Spec must remain a draft')
        require(re.search(r'^### AC-[1-9][0-9]*:', spec, re.M), 'Spec needs identifiable acceptance criteria')
        criteria = re.findall(r'^### (AC-[1-9][0-9]*):', spec, re.M)
        require(len(criteria) == len(set(criteria)), 'Spec contains duplicate acceptance criterion IDs')
    if role in ('qe-assess', 'reviewer'):
        name = 'coverage.json' if role == 'qe-assess' else 'review.json'
        try:
            report = json.loads(outputs[name])
        except ValueError:
            raise DeliveryError('Role report is not valid JSON') from None
        require(isinstance(report, dict) and report.get('verdict') in ('pass', 'changes_requested', 'blocked'),
                'Role report has an invalid verdict')
        if role == 'reviewer':
            require(report.get('standard_version') == REVIEW_STANDARD, 'Review must identify the current review standard')
            safe_text(report.get('summary', ''), 4000)
            require(bool(report.get('summary', '').strip()), 'Review needs a summary')
            require(len(report['summary'].split()) <= 80, 'Review summary exceeds its concise-output limit')
            require(isinstance(report.get('findings'), list), 'Review needs a findings list')
            require(report['verdict'] != 'pass' or not report['findings'], 'Passing review cannot contain findings')
            require(report['verdict'] != 'changes_requested' or bool(report['findings']), 'Request changes needs a blocking finding')
            observations = report.get('observations', [])
            require(isinstance(observations, list) and len(observations) <= 2, 'Review allows at most two nonblocking observations')
            require(all(isinstance(f, dict) for f in report['findings'] + observations), 'Review items must be objects')
            for finding in report['findings'] + observations:
                safe_path(finding.get('path', ''))
                require(type(finding.get('line')) is int and finding['line'] > 0, 'Invalid review line')
                safe_text(finding.get('message', ''), 4000)
                require(bool(finding.get('message', '').strip()), 'Review item needs an actionable explanation')
                require(len(finding['message'].split()) <= 100, 'Review finding exceeds its concise-output limit')
            require(all(f.get('priority') in ('P1', 'P2') for f in report['findings']), 'Only P1/P2 defects block delivery')
            require(all(f.get('priority') == 'P3' for f in observations), 'Nonblocking observations must be P3')


def validate_plan_coverage(spec, plan):
    criteria = set(re.findall(r'^### (AC-[1-9][0-9]*):', spec, re.M))
    covered = set()
    # Covers: is a semantic label; a heading, bullet, or table prefix is presentation.
    for match in re.finditer(r'\bCovers:[ \t]*(AC-[1-9][0-9]*(?:[ \t]*,[ \t]*AC-[1-9][0-9]*)*)', plan):
        covered.update(re.findall(r'AC-[1-9][0-9]*', match[1]))
    require(criteria and criteria == covered, 'Test plan must trace to every spec acceptance criterion')
