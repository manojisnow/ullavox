"""Prove planning-branch main updates without accepting arbitrary branch edits."""

from core import commit_sha, issue_key, require


def clean_main_merges(gh, recorded, head, main, key, infrastructure_only=False):
    """Return an audit only when every intervening commit is a clean main merge."""
    recorded, head, main = map(commit_sha, (recorded, head, main))
    prefix = 'docs/work-items/' + issue_key(key) + '/'
    trees = {}

    def tree(sha):
        if sha not in trees:
            info = gh.get('git/commits/' + sha)
            result = gh.get('git/trees/' + commit_sha(info['tree']['sha']) + '?recursive=1')
            require(not result.get('truncated') and len(result['tree']) <= 20000,
                    'Planning update tree is incomplete or too large')
            leaves = [node for node in result['tree'] if node['type'] != 'tree']
            require(all(node['type'] in ('blob', 'commit') for node in leaves), 'Unsupported planning update tree entry')
            values = {node['path']: (node['mode'], node['type'], node['sha']) for node in leaves}
            require(len(values) == len(leaves), 'Duplicate planning update tree path')
            trees[sha] = values
        return trees[sha]

    current, audit = head, []
    for _ in range(5):
        if current == recorded:
            return list(reversed(audit))
        info = gh.get('git/commits/' + current)
        parents = [commit_sha(p['sha']) for p in info.get('parents', [])]
        require(len(parents) == 2, 'Planning head changed beyond a clean merge from main')
        previous, upstream = parents
        ancestry = gh.get('compare/' + upstream + '...' + main)
        require(ancestry.get('status') in ('ahead', 'identical')
                and ancestry.get('merge_base_commit', {}).get('sha') == upstream,
                'Planning merge source is not an ancestor of trusted main')
        comparison = gh.get('compare/' + previous + '...' + upstream)
        base = commit_sha(comparison.get('merge_base_commit', {}).get('sha'))
        before, incoming, ancestor, actual = map(tree, (previous, upstream, base, current))
        paths = set(before) | set(incoming) | set(ancestor) | set(actual)
        require(len(paths) <= 20000, 'Planning merge exceeds tree limit')
        for path in paths:
            if infrastructure_only and incoming.get(path) != ancestor.get(path):
                allowed = (path.startswith(('Scripts/delivery/', '.github/workflows/shared/roles/',
                                           '.github/actions/delivery-jira-access/'))
                           or path in ('.github/workflows/delivery-controller.yml', '.github/workflows/delivery-ci.yml',
                                       '.github/workflows/delivery-agent.md', '.github/workflows/delivery-agent.lock.yml',
                                       '.github/workflows/delivery-review-event.yml', '.github/workflows/aw.json'))
                require(allowed, 'Implementation main update changes product scope; reconcile with a human')
            left, right, original = before.get(path), incoming.get(path), ancestor.get(path)
            if left == right or right == original:
                expected = left
            elif left == original:
                expected = right
            else:
                require(False, 'Planning merge contains conflicts; a human must reconcile the plan')
            require(actual.get(path) == expected, 'Planning merge includes edits outside a clean main update')
        require({p: v for p, v in before.items() if p.startswith(prefix)} ==
                {p: v for p, v in actual.items() if p.startswith(prefix)},
                'Planning update changed the specification or planning documents')
        audit.append({'previous': previous, 'head': current, 'main_parent': upstream,
                      'verified_against_main': main})
        current = previous
    require(current == recorded, 'Planning update exceeds five clean merges; reconcile manually')
    return list(reversed(audit))
