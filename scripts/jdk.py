"""Version metadata shared by the build, upstream checker and CI."""
import json
from pathlib import Path
import re

LOCK_PATH = Path(__file__).resolve().parents[1] / 'sources.lock.json'


def major_version(lock: dict) -> int:
    version = lock['jdk_version']
    if not re.fullmatch(r'[1-9][0-9]*(?:\.[0-9]+)*', version):
        raise ValueError(f'Invalid JDK version: {version}')
    return int(version.partition('.')[0])


def artifact_name(lock: dict) -> str:
    return f'jre{major_version(lock)}-android-arm64'


def load_lock() -> dict:
    lock = json.loads(LOCK_PATH.read_text(encoding='utf-8'))
    repo = f'openjdk/jdk{major_version(lock)}u'
    if lock['sources']['openjdk']['repo'] != repo:
        raise ValueError(f'Expected OpenJDK repository {repo} in {LOCK_PATH.name}')
    if not lock['temurin_release'].startswith(f"jdk-{lock['jdk_version']}+"):
        raise ValueError('Temurin release does not match jdk_version')
    return lock


if __name__ == '__main__':
    lock = load_lock()
    print(f"temurin={lock['temurin_release'].removeprefix('jdk-')}")
    print(f"ndk={lock['ndk_version']}")
    print(f"version={lock['jdk_version']}")
    print(f'artifact={artifact_name(lock)}')
