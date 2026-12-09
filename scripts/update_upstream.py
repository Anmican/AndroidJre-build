#!/usr/bin/env python3
"""Check and update sources.lock.json when Eclipse Temurin publishes a new JDK 25 LTS release."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
LOCK_PATH = ROOT / 'sources.lock.json'
ADOPTIUM_LATEST_URL = (
    'https://api.adoptium.net/v3/assets/latest/25/hotspot'
    '?os=linux&architecture=x64&image_type=jdk'
)
OPENJDK_REPO = 'openjdk/jdk25u'


def fetch_json(url: str):
    req = urllib.request.Request(url, headers={'User-Agent': 'AndroidJre-build-updater'})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode('utf-8'))


def parse_version_from_release_name(release_name: str) -> str:
    # Example: "jdk-25.0.5.1+2" -> "25.0.5.1"
    match = re.match(r'^jdk-([0-9]+(?:\.[0-9]+)*)(?:\+.*)?$', release_name)
    if not match:
        raise RuntimeError(f'Unexpected Temurin release_name format: {release_name}')
    return match.group(1)


def resolve_openjdk_tag(release_name: str, jdk_version: str) -> tuple[str, str]:
    """Resolve the corresponding openjdk/jdk25u GA tag (preferred) or exact build tag and commit."""
    candidates = [f'jdk-{jdk_version}-ga', release_name]
    output = subprocess.check_output(
        ['git', 'ls-remote', '--tags', f'https://github.com/{OPENJDK_REPO}.git'],
        text=True,
        timeout=60,
    )
    tag_to_commit: dict[str, str] = {}
    peeled_to_commit: dict[str, str] = {}
    for line in output.splitlines():
        if '\t' not in line:
            continue
        sha, ref = line.split('\t', 1)
        if not ref.startswith('refs/tags/'):
            continue
        tag = ref.removeprefix('refs/tags/')
        if tag.endswith('^{}'):
            peeled_to_commit[tag[:-3]] = sha
        else:
            tag_to_commit[tag] = sha

    for candidate in candidates:
        commit = peeled_to_commit.get(candidate) or tag_to_commit.get(candidate)
        if commit:
            return candidate, commit
    raise RuntimeError(f'Could not find {candidates} in {OPENJDK_REPO}')


def compute_tarball_sha256(repo: str, commit: str) -> str:
    url = f'https://codeload.github.com/{repo}/tar.gz/{commit}'
    req = urllib.request.Request(url, headers={'User-Agent': 'AndroidJre-build-updater'})
    hasher = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=300) as response:
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def emit_github_output(values: dict[str, str]):
    output_file = os.environ.get('GITHUB_OUTPUT')
    if not output_file:
        return
    with open(output_file, 'a', encoding='utf-8') as handle:
        for key, value in values.items():
            handle.write(f'{key}={value}\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true', help='Only check whether an update exists')
    mode.add_argument('--update', action='store_true', help='Update sources.lock.json if newer')
    args = parser.parse_args()

    lock = json.loads(LOCK_PATH.read_text(encoding='utf-8'))
    assets = fetch_json(ADOPTIUM_LATEST_URL)
    if not assets:
        raise RuntimeError('Adoptium API returned no JDK 25 assets')

    latest = assets[0]
    release_name = latest['release_name']
    jdk_version = parse_version_from_release_name(release_name)
    tag, commit = resolve_openjdk_tag(release_name, jdk_version)

    current_temurin = lock.get('temurin_release')
    current_commit = lock['sources']['openjdk']['commit']
    print(f'Current locked: temurin={current_temurin}, ref={lock["sources"]["openjdk"]["ref"]} ({current_commit[:12]})')
    print(f'Latest Temurin: temurin={release_name}, ref={tag} ({commit[:12]})')

    if commit == current_commit and release_name == current_temurin:
        print('Already up to date.')
        emit_github_output({'updated': 'false', 'jdk_version': jdk_version, 'temurin_release': release_name, 'openjdk_tag': tag})
        return

    if not args.update:
        print('Update available! Run with --update to update sources.lock.json.')
        emit_github_output({'updated': 'true', 'jdk_version': jdk_version, 'temurin_release': release_name, 'openjdk_tag': tag})
        return

    print(f'Computing SHA-256 for {OPENJDK_REPO}@{commit}...')
    sha256 = compute_tarball_sha256(OPENJDK_REPO, commit)
    lock['jdk_version'] = jdk_version
    lock['temurin_release'] = release_name
    lock['sources']['openjdk'] = {
        'repo': OPENJDK_REPO,
        'ref': tag,
        'commit': commit,
        'sha256': sha256,
    }
    LOCK_PATH.write_text(json.dumps(lock, indent=2) + '\n', encoding='utf-8')
    print(f'Updated sources.lock.json to {tag} ({sha256[:12]}...)')
    emit_github_output({'updated': 'true', 'jdk_version': jdk_version, 'temurin_release': release_name, 'openjdk_tag': tag})


if __name__ == '__main__':
    main()
