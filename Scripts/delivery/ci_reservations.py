"""Verify provider evidence before releasing an unstarted validation reservation."""

from core import commit_sha, issue_key, require, task_id

CI_PATH = '.github/workflows/delivery-ci.yml'


def checkpoint(record):
    mode = record.get('ci_mode')
    require(mode in ('baseline', 'proposed', 'compare'), 'CI reservation mode is unknown; inspect it manually')
    return {'id': task_id(record['ci_id']), 'key': issue_key(record['key']), 'mode': mode,
            'control_sha': commit_sha(record['ci_control_sha']),
            'source_sha': commit_sha(record['ci_head']),
            'baseline_sha': commit_sha(record.get('validation_baseline', record.get('approved_plan'))),
            'slots': 2 if mode == 'compare' else 1}


def unstarted_proof(gh, app, run, reservation):
    require(run.get('status') == 'completed' and run.get('conclusion') in ('failure', 'cancelled'),
            'Only a completed failed or cancelled CI run can release a reservation')
    require(run.get('event') == 'workflow_dispatch' and run.get('path') == CI_PATH
            and run.get('head_branch') == 'main' and run.get('head_sha') == reservation['control_sha']
            and run.get('actor', {}).get('login') == app
            and run.get('display_title') == 'Delivery CI ' + reservation['id'],
            'CI reservation provenance does not match the recorded checkpoint')
    attempts = run.get('run_attempt')
    require(type(attempts) is int and 1 <= attempts <= 3,
            'CI attempt history exceeds the automatic verification limit')
    modes = ('baseline', 'proposed') if reservation['mode'] == 'compare' else (reservation['mode'],)
    expected = {'validation (' + mode + ')' for mode in modes}
    job_ids = []
    for attempt in range(1, attempts + 1):
        page = gh.get('actions/runs/' + str(run['id']) + '/attempts/' + str(attempt) + '/jobs?per_page=100')
        jobs = page.get('jobs', [])
        require(page.get('total_count') == len(jobs) and len(jobs) <= 100,
                'CI job history is incomplete; no reservation released')
        validation = [j for j in jobs if j.get('name') in expected]
        require(len(validation) == len(expected) and {j['name'] for j in validation} == expected,
                'CI validation matrix is incomplete or ambiguous')
        require(all(j in validation or (j.get('name') == 'contracts' and j.get('conclusion') == 'skipped'
                    and j.get('steps') == []) for j in jobs), 'Unexpected CI jobs require manual reconciliation')
        for job in validation:
            require(job.get('status') == 'completed' and job.get('conclusion') in ('failure', 'cancelled')
                    and job.get('runner_id') == 0 and job.get('runner_name') == '' and job.get('steps') == [],
                    'A runner was assigned or steps ran; reservation must remain charged')
            job_ids.append(job['id'])
    artifacts = gh.get('actions/runs/' + str(run['id']) + '/artifacts?per_page=100')
    require(len(job_ids) == len(set(job_ids)), 'CI attempt history repeats job IDs; inspect it manually')
    require(artifacts.get('total_count') == 0 and artifacts.get('artifacts') == [],
            'CI produced artifacts; inspect execution before releasing a reservation')
    return {'run': run['id'], 'checkpoint': reservation['id'], 'key': reservation['key'],
            'control_sha': reservation['control_sha'], 'source_sha': reservation['source_sha'],
            'baseline_sha': reservation['baseline_sha'],
            'slots': len(expected), 'verified_attempts': attempts, 'job_ids': job_ids,
            'reason': 'GitHub confirmed no runner assigned and zero steps in every attempt'}
