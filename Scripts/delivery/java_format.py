"""Pinned native Java formatting; never runs Maven, hooks or application code."""

import hashlib
import os
from pathlib import Path
import subprocess
import time
import xml.etree.ElementTree as ET

from core import TEST_ROOTS, require, safe_path

VERSION = '1.36.0'
LINUX_SHA256 = '0c1a2bbc12130570e1221380f9b9ba66a9ea962899f34752506c2a461de27405'
URL = 'https://github.com/google/google-java-format/releases/download/v' + VERSION + '/google-java-format_linux-x86-64'
OPTIONS = ('--skip-reflowing-long-strings',)


def verify_binary(path, digest=LINUX_SHA256):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 100_000_000,
            'Pinned Java formatter is missing, unsafe or oversized')
    checksum = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            checksum.update(chunk)
    require(checksum.hexdigest() == digest, 'Pinned Java formatter checksum mismatch')


def validate_configuration(root):
    for name in ('backend/pom.xml', 'backend/chatapp/pom.xml'):
        path = root / name
        require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 500000,
                'Formatter needs the assigned Maven configuration')
        data = path.read_bytes()
        require(b'<!DOCTYPE' not in data and b'<!ENTITY' not in data, 'Unsupported Maven XML declarations')
        try:
            document = ET.fromstring(data)
        except ET.ParseError:
            require(False, 'Assigned Maven formatter configuration is invalid XML')
        definitions = document.findall('.//{*}googleJavaFormat')
        require(bool(definitions), 'Maven Java formatter configuration is missing')
        for definition in definitions:
            settings = {child.tag.split('}')[-1]: (child.text or '').strip() for child in definition}
            require(settings == {'version': VERSION}, 'Maven formatter settings changed; review the trusted formatter pin')


def prepare_formatter(trusted, root):
    validate_configuration(root)
    target = trusted / 'google-java-format'
    if not target.exists():
        result = subprocess.run(['curl', '--fail', '--silent', '--show-error', '--location',
                                 '--proto', '=https', '--proto-redir', '=https',
                                 '--connect-timeout', '10', '--retry', '2', '--retry-max-time', '60',
                                 '--max-time', '30', URL, '--output', str(target)],
                                capture_output=True, timeout=100, env={'PATH': os.defpath})
        require(result.returncode == 0, 'Pinned Java formatter download failed')
    verify_binary(target)
    target.chmod(0o755)


def format_java_files(root, role, paths, binary, digest=LINUX_SHA256):
    """Normalize only allowed changed/feature files, with no inherited credentials."""
    require(role in ('engineer', 'qe-tests'), 'This role cannot format source')
    candidates = sorted(set(paths))
    require(len(candidates) <= 40, 'Formatting scope exceeds the forty-file limit')
    if not candidates:
        return []
    verify_binary(binary, digest)
    deadline, formatted = time.monotonic() + 60, []
    for name in candidates:
        safe_path(name, role == 'qe-tests')
        require(name.endswith('.java'), 'Only Java files may be formatted')
        path = root / name
        require(not any(p.is_symlink() for p in (path, *path.parents)) and path.is_file()
                and path.stat().st_size <= 500000, 'Unsafe Java formatter input')
        remaining = deadline - time.monotonic()
        require(remaining > 0, 'Java formatting exceeded its one-minute limit')
        text = path.read_text()
        result = subprocess.run([str(binary), *OPTIONS, '-'], input=text.encode(), capture_output=True,
                                timeout=min(10, remaining), env={'PATH': os.defpath})
        require(result.returncode == 0, 'Java formatter could not format a changed source file')
        require(0 < len(result.stdout) <= 500000, 'Java formatter output is empty or oversized')
        after = result.stdout.decode('utf-8')
        if after != text:
            path.write_text(after)
            formatted.append(name)
    return formatted


def formatting_scope(patch_paths, feature_paths, role):
    names = {p for p in set(patch_paths) | set(feature_paths) if p.endswith('.java')}
    if role == 'qe-tests':
        names = {p for p in names if p.startswith(TEST_ROOTS)}
    return sorted(names)
