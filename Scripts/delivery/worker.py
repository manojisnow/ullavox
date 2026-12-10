"""Trusted preparation/collection. This file is copied outside the agent workspace."""

import json
import difflib
import io
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile

from core import (CODE_ROOTS, DeliveryError, DOCS, GitHub, ROLES, STATE_BRANCH, commit_sha,
                  issue_key, knowledge_path, patch_paths, require, safe_path, task_id, validate_documents)
from knowledge import reading_manifest, validate_page, validate_pages
from java_format import VERSION as FORMATTER_VERSION, formatting_scope, format_java_files, prepare_formatter

ROOT = Path('/tmp/gh-aw/agent/delivery')


def source_snapshot(data, destination, key):
    """Materialize allowed app context, without git configuration or credential files."""
    issue_key(key)
    require(len(data) <= 64_000_000 and not destination.exists(), 'Source snapshot is oversized or already exists')
    destination.mkdir(parents=True)
    baseline, count, size, archive_size = {}, 0, 0, 0
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as archive:
        for index, member in enumerate(archive):
            archive_size += member.size
            require(index < 20000 and archive_size <= 256_000_000, 'Source archive exceeds pilot limits')
            parts = PurePosixPath(member.name).parts
            require(len(parts) > 0 and '..' not in parts, 'Unsafe source archive path')
            path = PurePosixPath(*parts[1:]).as_posix()
            java = path.startswith(CODE_ROOTS) and path.endswith('.java')
            knowledge = knowledge_path(path)
            document = path.startswith('docs/work-items/' + key + '/') and path.endswith('.md')
            if not (java or knowledge or document or path in ('README.md', 'pom.xml', 'backend/pom.xml', 'backend/chatapp/pom.xml')):
                continue
            require(member.isfile() and member.size <= 500000, 'Source context must contain regular bounded files')
            if java or knowledge:
                safe_path(path)
            count, size = count + 1, size + member.size
            require(count <= 2000 and size <= 30_000_000, 'Source context exceeds pilot limits')
            target = destination / path
            require(not target.exists(), 'Duplicate source archive entry')
            target.parent.mkdir(parents=True, exist_ok=True)
            text = archive.extractfile(member).read().decode('utf-8')
            if knowledge:
                validate_page(path, text)
            target.write_text(text)
            if java or knowledge:
                baseline[path] = target.read_text()
    require(any(path.endswith('.java') for path in baseline), 'Source snapshot contains no Java files')
    validate_pages({p: text for p, text in baseline.items() if knowledge_path(p)})
    return baseline


def implementation_diff(text):
    sections = []
    for section in re.split(r'(?=^diff --git )', text, flags=re.M):
        header = section.splitlines()[0] if section else ''
        match = re.fullmatch(r'diff --git a/(\S+) b/(\S+)', header)
        require(match is not None or not (('.java' in header and any(root in header for root in CODE_ROOTS))
                or 'docs/knowledge/' in header),
                'Ambiguous Java diff paths require human handling')
        if match and ((match[2].startswith(CODE_ROOTS) and match[2].endswith('.java')) or knowledge_path(match[2])):
            patch_paths(section)
            sections.append(section)
    return ''.join(sections)


def prepare():
    require(os.environ.get('DELIVERY_ENABLED') == 'true', 'Delivery is disabled')
    require(os.environ.get('GITHUB_REF') == 'refs/heads/main', 'Worker must run from main')
    gh = GitHub()
    event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
    ident = task_id(event.get('inputs', {}).get('task_id', ''))
    task = json.loads(gh.content('tasks/' + ident + '.json', STATE_BRANCH))
    require(task['id'] == ident and task['role'] in ROLES, 'Task contract mismatch')
    issue_key(task['key'])
    commit_sha(task['source_sha'])
    require(task['control_sha'] == os.environ['GITHUB_SHA'], 'Controller version changed; requeue explicitly')
    state = json.loads(gh.content('state.json', STATE_BRANCH))
    record = state['items'][task['key']]
    require(record.get('task', {}).get('id') == ident and record['status'] == 'working', 'Task is no longer active')
    require(os.environ.get('GITHUB_ACTOR') == os.environ['DELIVERY_APP_SLUG'] + '[bot]',
            'Only the configured controller App can dispatch worker tasks')
    trusted = Path(os.environ['RUNNER_TEMP']) / 'gh-aw/delivery-trusted'
    trusted.mkdir(parents=True, exist_ok=True)
    for name in ('core.py', 'worker.py', 'knowledge.py', 'java_format.py'):
        shutil.copyfile(Path(__file__).parent / name, trusted / name)
    shutil.copyfile('.github/workflows/shared/roles/' + task['role'] + '.md', trusted / 'role.md')
    (trusted / 'task.json').write_text(json.dumps(task))
    ROOT.mkdir(parents=True, exist_ok=True)
    (ROOT / 'task.json').write_text(json.dumps(task))
    shutil.copyfile(trusted / 'role.md', ROOT / 'role.md')
    (ROOT / 'output').mkdir(exist_ok=True)
    # gh handles its existing authentication internally. No credential helper is invoked or overridden.
    baseline = source_snapshot(gh.get('tarball/' + task['source_sha'], binary=True), ROOT / 'source', task['key'])
    (trusted / 'baseline.json').write_text(json.dumps(baseline))
    (ROOT / 'knowledge.json').write_text(json.dumps(reading_manifest(task['role'], baseline, task['source_sha'])))
    feature_paths = []
    if task['role'] in ('engineer', 'qe-tests'):
        prepare_formatter(trusted, ROOT / 'source')
    # Reviewers inspect the full implementation against the approved planning merge.
    base = task.get('approved_plan')
    if base:
        commit_sha(base)
        diff = gh.get('compare/' + base + '...' + task['source_sha'], binary=True,
                      accept='application/vnd.github.diff').decode('utf-8')
        code_diff = implementation_diff(diff)
        (ROOT / 'implementation.diff').write_text(code_diff)
        feature_paths = patch_paths(code_diff) if code_diff else []
    (trusted / 'format-scope.json').write_text(json.dumps(feature_paths))
    print('Prepared ' + task['key'] + ' role ' + task['role'] + ' at the assigned source revision')


def regular_file(path):
    require(not any(p.is_symlink() for p in (path, *path.parents)), 'Symlink in output or source path rejected')
    require(path.is_file() and path.stat().st_size <= 500000, 'Missing or oversized source/output file')


def collect_patch(baseline, root, role):
    """Never invoke git, hooks, filters, or any repository program after agent execution."""
    current = {}
    for name in CODE_ROOTS:
        folder = root / name
        require(not folder.is_symlink(), 'Source directory symlink rejected')
        for parent, directories, files in os.walk(folder, followlinks=False):
            require(not any((Path(parent) / d).is_symlink() for d in directories), 'Source symlink rejected')
            for name in files:
                path = Path(parent) / name
                if path.suffix == '.java':
                    regular_file(path)
                    current[path.relative_to(root).as_posix()] = path.read_text()
    knowledge_root = root / 'docs/knowledge'
    require(not any(p.is_symlink() for p in (root / 'docs', knowledge_root)), 'Knowledge directory symlink rejected')
    for parent, directories, files in os.walk(knowledge_root, followlinks=False):
        require(not any((Path(parent) / d).is_symlink() for d in directories), 'Knowledge symlink rejected')
        for name in files:
            path = Path(parent) / name
            relative = path.relative_to(root).as_posix()
            require(knowledge_path(relative), 'Unsupported knowledge file requires human handling')
            regular_file(path)
            current[relative] = path.read_text()
    validate_pages({p: text for p, text in current.items() if knowledge_path(p)})
    patches = []
    for path in sorted(set(baseline) | set(current)):
        before, after = baseline.get(path), current.get(path)
        if before == after:
            continue
        require(role in ('engineer', 'qe-tests'), 'This role must leave source unchanged')
        safe_path(path, role == 'qe-tests')
        require(after is not None, 'Source deletions require human handling')
        patches.append('diff --git a/' + path + ' b/' + path + '\n')
        if before is None:
            patches.append('new file mode 100644\n')
        for line in difflib.unified_diff((before or '').splitlines(True), after.splitlines(True),
                                        fromfile='a/' + path if before is not None else '/dev/null',
                                        tofile='b/' + path):
            patches.append(line if line.endswith('\n') else line + '\n\\ No newline at end of file\n')
    patch = ''.join(patches)
    if patch:
        patch_paths(patch, role == 'qe-tests')
    return patch


def detection_envelope(envelope, result):
    """The detector must see the exact validated documents and patch, not just a completion note."""
    items = envelope.get('items', [])
    require(any(i.get('type') == 'noop' for i in items), 'Agent must finish with the noop output')
    for item in items:
        if item.get('type') == 'noop':
            item['message'] = 'Untrusted Ullavox delivery proposal for threat analysis:\n' + json.dumps(result)
            break
    return envelope


def collect():
    trusted = Path(__file__).parent
    task = json.loads((trusted / 'task.json').read_text())
    role = task['role']
    outputs = {}
    for name in DOCS[role]:
        path = ROOT / 'output' / name
        regular_file(path)
        require(path.stat().st_size <= 100000, 'Role output exceeds size limit')
        outputs[name] = path.read_text()
    validate_documents(role, outputs)
    baseline = json.loads((trusted / 'baseline.json').read_text())
    patch = collect_patch(baseline, ROOT / 'source', role)
    formatted = []
    if role in ('engineer', 'qe-tests'):
        feature_paths = json.loads((trusted / 'format-scope.json').read_text())
        scope = formatting_scope(patch_paths(patch) if patch else [], feature_paths, role)
        formatted = format_java_files(ROOT / 'source', role, scope, trusted / 'google-java-format')
        patch = collect_patch(baseline, ROOT / 'source', role)
    require(role != 'engineer' or patch or 'Status: Blocked' in outputs['implementation.md'],
            'Engineer must supply a code change or explicitly report a blocker')
    result = {k: task[k] for k in ('id', 'key', 'role', 'source_sha', 'control_sha')}
    result.update({'version': 1, 'documents': outputs, 'patch': patch,
                   'formatting': {'version': FORMATTER_VERSION, 'normalized_files': formatted}})
    destination = trusted / 'result'
    destination.mkdir(exist_ok=True)
    (destination / 'result.json').write_text(json.dumps(result))
    output = Path('/tmp/gh-aw/agent_output.json')
    regular_file(output)
    envelope = detection_envelope(json.loads(output.read_text()), result)
    output.write_text(json.dumps(envelope))
    print('Validated role output; publication still requires successful threat detection')


if __name__ == '__main__':
    try:
        {'prepare': prepare, 'collect': collect}[sys.argv[1]]()
    except DeliveryError as error:
        # Contract diagnostics contain fixed messages, filenames, and numeric limits only.
        print('Delivery worker stopped: ' + str(error) + '. No output published.', file=sys.stderr)
        sys.exit(1)
    except (KeyError, ValueError, OSError, subprocess.SubprocessError, tarfile.TarError):
        print('Delivery worker stopped: preparation or output contract failed. No output published.', file=sys.stderr)
        sys.exit(1)
