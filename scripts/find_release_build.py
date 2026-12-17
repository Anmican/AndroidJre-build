#!/usr/bin/env python3
"""Select the successful branch build for a release tag, or request a rebuild."""
import json
import os
import subprocess
import time
from urllib.parse import urlencode

from jdk import artifact_name, load_lock, major_version


def api(path, **params):
    url = f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/{path}"
    if params:
        url += '?' + urlencode(params)
    return json.loads(subprocess.check_output(['gh', 'api', url], timeout=45))


def find_build(branch, sha, name):
    # A tag and its branch can be pushed together, before the run is indexed.
    for delay in (0, 10, 20, 30):
        if delay:
            time.sleep(delay)
        runs = api('workflows/build.yml/runs', event='push', branch=branch,
                   head_sha=sha, exclude_pull_requests='true')['workflow_runs']
        matches = [r for r in runs if r['event'] == 'push'
                   and r['head_branch'] == branch and r['head_sha'] == sha]
        if matches:
            run = max(matches, key=lambda r: r['id'])
            break
    else:
        print('No matching branch build after 60 seconds. Building from the tag.')
        return None

    run_id = run['id']
    print(f"Branch build: {run['html_url']}", flush=True)
    # The workflow job timeout bounds the wait, independently of compilation.
    while run['status'] != 'completed':
        print(f"Waiting for run {run_id} ({run['status']})", flush=True)
        time.sleep(30)
        run = api(f'runs/{run_id}')

    if run['conclusion'] == 'cancelled':
        print('Branch build cancelled. Building from the tag.')
        return None
    if run['conclusion'] != 'success':
        raise SystemExit(f"Branch build {run_id} ended with {run['conclusion']}. Release stopped.")

    # Reruns share a run ID. Never fall back to a prior attempt's upload.
    artifacts = api(f'runs/{run_id}/artifacts', name=name, per_page=100)['artifacts']
    candidates = [a for a in artifacts if a['name'] == name and not a['expired']
                  and a['created_at'] >= run['run_started_at']]
    if not candidates:
        print('Artifact missing or expired. Building from the tag.')
        return None
    artifact = max(candidates, key=lambda a: a['id'])
    print(f"Reusing {name} (artifact {artifact['id']}) from run {run_id}.")
    return run_id, artifact['id']


def main():
    lock = load_lock()
    tag = os.environ['GITHUB_REF_NAME']
    prefix = lock['jdk_version'] + '-android.'
    if not tag.startswith(prefix) or tag == prefix:
        raise SystemExit(f'Expected a release tag starting with {prefix}')
    sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    name = artifact_name(lock)
    result = find_build(f'jre{major_version(lock)}', sha, name)
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as out:
        print(f'name={name}', file=out)
        if result:
            print(f'run_id={result[0]}', file=out)
            print(f'artifact_id={result[1]}', file=out)


if __name__ == '__main__':
    main()
