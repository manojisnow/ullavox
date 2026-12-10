"""Secret-free Maven validation and bounded JUnit evidence for exact source revisions."""

import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from knowledge import check_repository
from core import CI_JAVA, CI_PROFILE, DeliveryError, commit_sha, require, task_id

TIMEOUT_SECONDS = 600


def junit_reports(root):
    """Read only Maven's generated XML, never trust stdout as proof of passing tests."""
    root = root.resolve()
    tests = []
    files = sorted((root / 'backend').glob('**/target/surefire-reports/TEST-*.xml'))
    files += sorted((root / 'backend').glob('**/target/failsafe-reports/TEST-*.xml'))
    require(0 < len(files) <= 500, 'Maven produced no bounded JUnit XML evidence')
    total_bytes = 0
    identities = set()
    for path in files:
        require(not path.is_symlink() and not any(p.is_symlink() for p in path.parents), 'JUnit symlinks are rejected')
        require(path.stat().st_size <= 2_500_000, 'JUnit XML file exceeds limit')
        data = path.read_bytes()
        total_bytes += len(data)
        require(len(data) <= 2_500_000 and total_bytes <= 20_000_000, 'JUnit XML evidence exceeds limit')
        require(b'<!DOCTYPE' not in data and b'<!ENTITY' not in data, 'JUnit XML entities are rejected')
        document = ET.fromstring(data)
        suites = [document] if document.tag == 'testsuite' else list(document.findall('testsuite'))
        require(bool(suites), 'Unsupported JUnit XML root')
        for suite in suites:
            cases = suite.findall('testcase')
            require(int(suite.attrib['tests']) == len(cases), 'JUnit XML contains incomplete cases')
            errors = sum(c.find('error') is not None for c in cases)
            failures = sum(c.find('failure') is not None for c in cases)
            skipped = sum(c.find('skipped') is not None for c in cases)
            require(all(int(suite.attrib.get(k, 0)) == v for k, v in
                        (('errors', errors), ('failures', failures), ('skipped', skipped))), 'JUnit counts disagree with cases')
            for case in cases:
                bundle = case.get('classname', suite.get('name', ''))
                name = case.get('name', '')
                require(bool(bundle) and bool(name) and len(bundle) + len(name) <= 1000, 'Invalid JUnit identity')
                identity = (bundle, name)
                require(identity not in identities, 'Duplicate JUnit test identity')
                identities.add(identity)
                result = 'Failed' if case.find('failure') is not None or case.find('error') is not None else \
                         'Skipped' if case.find('skipped') is not None else 'Passed'
                tests.append({'bundle': bundle, 'name': name, 'result': result})
    require(0 < len(tests) <= 2000, 'JUnit cases exceed pilot limit or are empty')
    return tests


def run_maven(root, evidence):
    started = time.monotonic()
    # Use the installed Maven, not a repository wrapper. Do not execute user settings.
    settings = evidence.parent / 'delivery-maven-settings.xml'
    settings.write_text('<settings xmlns="http://maven.apache.org/SETTINGS/1.2.0"/>\n')
    command = ['mvn', '--batch-mode', '--no-transfer-progress', '--settings', str(settings),
               '--global-settings', str(settings), '-f', 'backend/pom.xml', 'clean', 'verify']
    with (evidence / 'maven.log').open('wb') as log:
        process = subprocess.Popen(command, cwd=root, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        timed_out = False
        try:
            code = process.wait(timeout=TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)
            code = process.returncode
    return {'name': 'verify', 'exit_code': code, 'timed_out': timed_out,
            'seconds': round(time.monotonic() - started, 2), 'limit_seconds': TIMEOUT_SECONDS}


def build_errors(log):
    values = []
    for line in log.splitlines():
        if re.search(r'\.java:\[\d+,\d+\]', line):
            line = re.sub(r'^.*?/source/', '', line.strip())[:1500]
            if line not in values:
                values.append(line)
    return values[:20]


def quality_diagnostics(log):
    errors = []
    if 'The following files had format violations:' in log:
        errors.append('Spotless formatting violations')
    if re.search(r'(?:You have|There are) [1-9][0-9]* (?:Checkstyle violations|errors reported by Checkstyle)', log):
        errors.append('Checkstyle violations')
    if re.search(r'failed with [1-9][0-9]* bugs', log, re.I):
        errors.append('SpotBugs violations')
    for match in re.finditer(r'\[ERROR\]\s+(src/(?:main|test)/java/[A-Za-z0-9_/$.-]+\.java)\s*$', log, re.M):
        if errors and '..' not in match[1]:
            value = 'Affected file: backend/chatapp/' + match[1]
            if value not in errors:
                errors.append(value)
    return errors[:20]


def run():
    source = commit_sha(os.environ['DELIVERY_SOURCE_SHA'])
    mode = os.environ['DELIVERY_CI_MODE']
    require(mode in ('baseline', 'proposed'), 'Invalid CI mode')
    report = {'version': 1, 'source_sha': source, 'mode': mode,
              'check_id': task_id(os.environ['DELIVERY_CHECK_ID']), 'profile': CI_PROFILE,
              'status': 'setup-failure', 'failure_kind': 'configuration', 'retryable': False,
              'reason': 'Java validation setup did not complete', 'phase': 'setup', 'phases': [],
              'passed': 0, 'failed': 0, 'skipped': 0, 'tests': [], 'build_errors': []}
    root = Path(os.environ['DELIVERY_SOURCE_DIR']).resolve()
    evidence = Path(os.environ['DELIVERY_EVIDENCE_DIR']).resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    code = 1
    try:
        revision = subprocess.run(['git', '-C', str(root), 'rev-parse', 'HEAD'], capture_output=True, timeout=30)
        require(revision.returncode == 0 and revision.stdout.decode().strip() == source, 'CI checkout mismatch')
        version = subprocess.run(['java', '-XshowSettings:properties', '-version'], capture_output=True, timeout=30)
        match = re.search(r'java.specification.version = (\d+)', version.stderr.decode())
        require(version.returncode == 0 and match is not None and match[1] == CI_JAVA, 'Runner requires Java 25')
        report['java'] = CI_JAVA
        report['phase'] = 'knowledge'
        if (root / 'docs/knowledge').exists():
            try:
                report['knowledge'] = check_repository(root)
            except DeliveryError as error:
                report.update(status='build-failure', failure_kind='knowledge',
                              reason='Application knowledge validation failed', build_errors=[str(error)])
                return 1
        report['phase'] = 'verify'
        phase = run_maven(root, evidence)
        report['phases'].append(phase)
        log = (evidence / 'maven.log').read_text(errors='replace')
        report['build_errors'] = build_errors(log)
        report['quality_errors'] = quality_diagnostics(log)
        running = re.findall(r'\[INFO\] Running ([A-Za-z0-9_.$]+)', log)
        if running:
            report['last_test'] = running[-1][:300]
        try:
            report['tests'] = junit_reports(root)
        except (DeliveryError, ET.ParseError, ValueError, KeyError):
            require(phase['exit_code'] != 0 or phase['timed_out'], 'Passing Maven run has missing or invalid test evidence')
        for result, key in (('Passed', 'passed'), ('Failed', 'failed'), ('Skipped', 'skipped')):
            report[key] = sum(t['result'] == result for t in report['tests'])
        if phase['timed_out']:
            report.update(status='validation-timeout', failure_kind='timeout', reason='Maven exceeded its ten-minute limit')
        elif report['failed']:
            report.update(status='test-failure', failure_kind='tests', reason='JUnit tests failed; inspect XML evidence')
        elif phase['exit_code'] != 0:
            report.update(status='build-failure', failure_kind='build', reason='Maven verify failed; inspect build and quality reports')
        else:
            require(report['passed'] > 0, 'Validation executed no passing tests')
            report.update(status='pass', failure_kind='none', reason='Maven verify and JUnit evidence passed', phase='complete')
            code = 0
    except (DeliveryError, OSError, ValueError, ET.ParseError, subprocess.SubprocessError) as error:
        report.update(status='setup-failure', retryable=False,
                      reason=str(error) if isinstance(error, DeliveryError) else 'Java validation could not complete')
    finally:
        report['duration_seconds'] = round(time.monotonic() - started, 2)
        (evidence / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
        print(mode + ': ' + report['status'] + '; ' + str(report['passed']) + ' successful tests')
    return code


if __name__ == '__main__':
    sys.exit(run())
