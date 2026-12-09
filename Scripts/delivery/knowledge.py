"""Bounded application knowledge contracts. No network, credentials or repository code execution."""

from datetime import date
import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit

from core import DeliveryError, KNOWLEDGE_FILES, KNOWLEDGE_ROOT, knowledge_path, require

MAX_PAGE_WORDS = 650
MAX_TOTAL_WORDS = 6000
MAX_PAGES = 32
STARTING_PAGES = {
    'analyst': ('product.md', 'contracts/conversations.md', 'contracts/context-and-data.md', 'contracts/research.md'),
    'designer': ('architecture.md', 'decisions/index.md'),
    'qe-strategy': ('testing.md', 'contracts/conversations.md', 'contracts/context-and-data.md', 'contracts/research.md'),
    'engineer': ('architecture.md', 'testing.md', 'decisions/index.md'),
    'qe-tests': ('testing.md', 'contracts/conversations.md', 'contracts/context-and-data.md', 'contracts/research.md'),
    'qe-assess': ('testing.md', 'contracts/conversations.md', 'contracts/context-and-data.md', 'contracts/research.md'),
    'reviewer': ('architecture.md', 'testing.md', 'decisions/index.md'),
}


def validate_page(path, text):
    require(knowledge_path(path), 'Unsupported knowledge path')
    require(len(text.encode()) <= 50000 and len(text.split()) <= MAX_PAGE_WORDS, 'Knowledge page exceeds its size limit')
    decision = bool(re.fullmatch(r'decisions/[0-9]{4}-[a-z][a-z0-9-]{0,60}\.md', path[len(KNOWLEDGE_ROOT):]))
    statuses = ('Accepted', 'Proposed', 'Superseded') if decision else ('Current',)
    status = re.findall(r'^Status: ([A-Za-z]+)$', text, re.M)
    require(len(status) == 1 and status[0] in statuses, 'Knowledge page needs one valid status')
    reviewed = re.findall(r'^Reviewed: ([0-9]{4}-[0-9]{2}-[0-9]{2})$', text, re.M)
    require(len(reviewed) == 1, 'Knowledge page needs one review date')
    try:
        require(date.fromisoformat(reviewed[0]) <= date.today(), 'Knowledge review date cannot be in the future')
    except ValueError:
        raise DeliveryError('Knowledge review date is invalid') from None
    require(len(re.findall(r'^Reviewed-source: `[0-9a-f]{40}`$', text, re.M)) == 1,
            'Knowledge page needs one inspected source revision')
    require(bool(re.match(r'^# [^\n]+\n', text)), 'Knowledge page needs a title')
    if status[0] == 'Superseded':
        require(bool(re.search(r'^Superseded-by: \[[^\]]+\]\([^\n)]+\)$', text, re.M)),
                'Superseded decisions must link their replacement')


def validate_pages(pages):
    # Old assigned source revisions may predate the knowledge base. Never invent it.
    if not pages:
        return
    required = {KNOWLEDGE_ROOT + name for name in KNOWLEDGE_FILES}
    require(required <= set(pages), 'Knowledge base is partial; a required page is missing')
    require(len(pages) <= MAX_PAGES and sum(len(t.split()) for t in pages.values()) <= MAX_TOTAL_WORDS,
            'Knowledge base exceeds its aggregate context limit')
    catalog = pages[KNOWLEDGE_ROOT + 'decisions/index.md']
    for path in pages:
        if re.fullmatch(r'decisions/[0-9]{4}-[a-z][a-z0-9-]{0,60}\.md', path[len(KNOWLEDGE_ROOT):]):
            require('](' + path[len(KNOWLEDGE_ROOT + 'decisions/'):] + ')' in catalog,
                    'Decision record is missing from its catalog')
    identifiers = set()
    decisions = set()
    for path, text in pages.items():
        validate_page(path, text)
        for ident in re.findall(r'\*\*([A-Z][A-Z0-9]{0,10}-[1-9][0-9]*):\*\*', text):
            require(ident not in identifiers, 'Duplicate current contract ID')
            identifiers.add(ident)
        match = re.fullmatch(r'decisions/([0-9]{4})-[a-z][a-z0-9-]{0,60}\.md', path[len(KNOWLEDGE_ROOT):])
        if match:
            require(int(match[1]) > 0 and match[1] not in decisions, 'Duplicate or invalid decision record number')
            decisions.add(match[1])


def reading_manifest(role, source, source_sha):
    available = sorted(p for p in source if knowledge_path(p))
    starting = [KNOWLEDGE_ROOT + p for p in ('index.md', *STARTING_PAGES[role])]
    return {'version': 1, 'source_sha': source_sha, 'available': bool(available),
            'files': available, 'start_with': [p for p in starting if p in available],
            'history_included': False,
            'limits': {'page_words': MAX_PAGE_WORDS, 'total_words': MAX_TOTAL_WORDS, 'pages': MAX_PAGES}}


def anchors(text):
    values, counts = set(), {}
    for title in re.findall(r'^#{1,6} (.+)$', text, re.M):
        slug = re.sub(r'[^\w -]', '', title.lower()).replace(' ', '-')
        count = counts.get(slug, 0)
        values.add(slug + ('-' + str(count) if count else ''))
        counts[slug] = count + 1
    return values


def validate_links(root, path, text):
    for raw in re.findall(r'!?\[[^\]]*\]\(([^\s)]+)\)', text):
        parsed = urlsplit(raw)
        if parsed.scheme in ('http', 'https', 'mailto'):
            continue
        require(not parsed.scheme and not parsed.netloc and not parsed.path.startswith('/'),
                'Knowledge links must be repository-relative or public URLs')
        target = (path.parent / unquote(parsed.path)).resolve()
        require(target == root or root in target.parents, 'Knowledge link escapes the repository')
        require(target.exists(), 'Broken knowledge link in ' + path.relative_to(root).as_posix())
        require(not any(p.is_symlink() for p in (path.parent / unquote(parsed.path),)), 'Knowledge link symlink rejected')
        if parsed.fragment and target.is_file() and knowledge_path(target.relative_to(root).as_posix()):
            require(unquote(parsed.fragment) in anchors(target.read_text()), 'Broken knowledge heading reference')


def check_repository(folder):
    root = Path(folder).resolve()
    base = root / KNOWLEDGE_ROOT
    require(base.is_dir() and not base.is_symlink() and not (root / 'docs').is_symlink(),
            'Knowledge base is missing or unsafe')
    pages = {}
    # Walk without following symlinks, and reject unsafe entries before any read.
    import os
    for parent, directories, files in os.walk(base, followlinks=False):
        require(not any((Path(parent) / d).is_symlink() for d in directories), 'Knowledge directory symlink rejected')
        for name in files:
            path = Path(parent) / name
            relative = path.relative_to(root).as_posix()
            require(knowledge_path(relative) and path.is_file() and not path.is_symlink(), 'Unsupported knowledge entry')
            require(path.stat().st_size <= 50000, 'Knowledge file exceeds size limit')
            pages[relative] = path.read_text()
    validate_pages(pages)
    require(bool(pages), 'Knowledge base is empty')
    for relative, text in pages.items():
        validate_links(root, root / relative, text)
    return {'pages': len(pages), 'words': sum(len(t.split()) for t in pages.values())}


if __name__ == '__main__':
    try:
        print(json.dumps(check_repository(sys.argv[1] if len(sys.argv) > 1 else '.')))
    except (DeliveryError, ValueError, OSError) as error:
        print('Knowledge validation failed: ' + (str(error) if isinstance(error, DeliveryError)
              else 'invalid knowledge file or metadata'), file=sys.stderr)
        sys.exit(1)
