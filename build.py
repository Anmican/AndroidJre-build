#!/usr/bin/env python3
"""Fetch locked sources, cross-compile, audit and package Android arm64 JRE."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

from scripts.jdk import LOCK_PATH, artifact_name, load_lock, major_version

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / '.cache'
BUILD = ROOT / 'build'
SOURCES = BUILD / 'src'
DIST = ROOT / 'dist'
PATCHES_DIR = ROOT / 'patches'

SYSTEM_ALLOWED_NEEDED = {
    'libc.so',
    'libm.so',
    'libdl.so',
    'libz.so',
    'libc++_shared.so',
}

REQUIRED_JRE_FILES = [
    'release',
    'lib/modules',
    'lib/server/libjvm.so',
    'lib/libjli.so',
    'lib/libjava.so',
    'lib/libfreetype.so',
    'lib/libawt_xawt.so',
    'lib/libawt_headless.so',
    'lib/libfontmanager.so',
    'lib/jvm.cfg',
    'lib/fontconfig.properties',
    'lib/security/cacerts',
    'conf/security/java.security',
]

REMOVED_FROM_JRE = [
    'bin',
    'lib/jexec',
    'lib/jspawnhelper',
    'lib/ct.sym',
    'lib/jrt-fs.jar',
    'lib/fontconfig.bfc',
    'lib/fontconfig.Linux.bfc',
    'lib/fontconfig.Linux.properties.src',
    'lib/fontconfig.properties.src',
    'lib/fonts',
]


def run(args, **kwargs):
    print('+', ' '.join(map(str, args)), flush=True)
    return subprocess.run(list(map(str, args)), check=True, **kwargs)


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def remove_tree(path: Path, allowed_parent: Path):
    resolved = path.resolve()
    parent_resolved = allowed_parent.resolve()
    if resolved == parent_resolved or not resolved.is_relative_to(parent_resolved):
        raise RuntimeError(f'Refusing to remove path outside {parent_resolved}: {path}')
    shutil.rmtree(path)


def fetch(lock: dict, populate_missing_sha: bool = False) -> bool:
    CACHE.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    SOURCES.mkdir(parents=True, exist_ok=True)
    lock_updated = False
    for name, item in lock['sources'].items():
        archive = CACHE / f"{name}-{item['commit']}.tar.gz"
        expected_sha = item.get('sha256', '').strip()
        if not archive.exists() or (expected_sha and digest(archive) != expected_sha):
            temporary = archive.with_suffix('.download')
            url = f"https://codeload.github.com/{item['repo']}/tar.gz/{item['commit']}"
            print('Downloading', name, 'from', url, flush=True)
            req = urllib.request.Request(url, headers={'User-Agent': 'AndroidJre-build'})
            with urllib.request.urlopen(req, timeout=300) as response, temporary.open('wb') as out:
                shutil.copyfileobj(response, out)
            actual_sha = digest(temporary)
            if expected_sha:
                if actual_sha != expected_sha:
                    temporary.unlink(missing_ok=True)
                    raise RuntimeError(f'SHA-256 mismatch for {name}: expected {expected_sha}, got {actual_sha}')
            elif populate_missing_sha:
                item['sha256'] = actual_sha
                lock_updated = True
            else:
                temporary.unlink(missing_ok=True)
                raise RuntimeError(f'Missing sha256 in sources.lock.json for {name} (computed {actual_sha})')
            temporary.replace(archive)
        elif not expected_sha:
            actual_sha = digest(archive)
            if populate_missing_sha:
                item['sha256'] = actual_sha
                lock_updated = True
            else:
                raise RuntimeError(f'Missing sha256 in sources.lock.json for {name} (cached {actual_sha})')

        destination = SOURCES / name
        marker = destination / '.source-commit'
        if marker.exists() and marker.read_text(encoding='utf-8').strip() == item['commit']:
            continue
        if destination.exists():
            remove_tree(destination, SOURCES)
        staging = BUILD / f'extract-{name}'
        if staging.exists():
            remove_tree(staging, BUILD)
        staging.mkdir()
        with tarfile.open(archive) as source:
            members = source
            if name == 'openjdk':
                # The images target does not build the OpenJDK regression tests.
                members = (
                    member for member in source
                    if PurePosixPath(member.name).parts[1:2] != ('test',)
                )
            source.extractall(staging, members=members, filter='tar')
        children = list(staging.iterdir())
        if len(children) != 1 or not children[0].is_dir():
            raise RuntimeError(f'Unexpected archive layout for {name}')
        children[0].rename(destination)
        staging.rmdir()
        marker.write_text(item['commit'] + '\n', encoding='utf-8')
    return lock_updated


def list_patches() -> list[Path]:
    patches = sorted(PATCHES_DIR.glob('*.patch'))
    if not patches:
        raise RuntimeError(f'No patch files found in {PATCHES_DIR}')
    return patches


def patches_digest(patches: list[Path]) -> str:
    hasher = hashlib.sha256()
    for patch in patches:
        hasher.update(f'{patch.name}:{digest(patch)}\n'.encode('utf-8'))
    return hasher.hexdigest()


def verify_patches_applied(openjdk_dir: Path):
    libs_m4 = (openjdk_dir / 'make' / 'autoconf' / 'libraries.m4').read_text(encoding='utf-8')
    if 'NEEDS_LIB_ALSA=false' not in libs_m4 or 'NEEDS_LIB_ALSA=true' in libs_m4:
        raise RuntimeError('Patch verification failed: make/autoconf/libraries.m4 was not patched')
    unix_nio = (openjdk_dir / 'src' / 'java.base' / 'unix' / 'native' / 'libnio' / 'fs' / 'UnixNativeDispatcher.c').read_text(encoding='utf-8')
    if '#if defined(__linux__) && !defined(__ANDROID__)' not in unix_nio:
        raise RuntimeError('Patch verification failed: UnixNativeDispatcher.c statx guard missing')
    process_md = (
        openjdk_dir / 'src' / 'java.base' / 'unix' / 'native' / 'libjava' / 'ProcessImpl_md.c'
    ).read_text(encoding='utf-8')
    if 'mode = MODE_FORK;' not in process_md:
        raise RuntimeError('Patch verification failed: ProcessImpl_md.c Android fork guard missing')
    syslookup_c = (
        openjdk_dir / 'src' / 'java.base' / 'share' / 'native' / 'libsyslookup' / 'syslookup.c'
    ).read_text(encoding='utf-8')
    for sym in ('JNIEXPORT void setutxent(void)', 'JNIEXPORT void* getutxent(void)', 'JNIEXPORT void endutxent(void)'):
        if sym not in syslookup_c:
            raise RuntimeError(f'Patch verification failed: syslookup.c missing {sym}')


def apply_patches(lock: dict):
    openjdk_dir = SOURCES / 'openjdk'
    marker = openjdk_dir / '.patch-applied'
    patches = list_patches()
    patch_sha = patches_digest(patches)
    if marker.exists() and marker.read_text(encoding='utf-8').strip() == patch_sha:
        try:
            verify_patches_applied(openjdk_dir)
            print('OpenJDK patches already applied.', flush=True)
            return
        except RuntimeError:
            print('Stale patch marker detected; re-extracting clean openjdk tree...', flush=True)
            remove_tree(openjdk_dir, SOURCES)
            fetch(lock)
    elif marker.exists():
        print('Patches changed since last extract; re-extracting clean openjdk tree...', flush=True)
        remove_tree(openjdk_dir, SOURCES)
        fetch(lock)

    # Isolate openjdk_dir as its own git root so `git apply` does not scope paths to the parent repo.
    if not (openjdk_dir / '.git').exists():
        run(['git', 'init', '-q'], cwd=openjdk_dir)

    for patch in patches:
        run(['git', 'apply', '--check', '--whitespace=nowarn', str(patch)], cwd=openjdk_dir)
        run(['git', 'apply', '--whitespace=nowarn', str(patch)], cwd=openjdk_dir)
        print('Applied', patch.name, 'cleanly.', flush=True)
    verify_patches_applied(openjdk_dir)
    marker.write_text(patch_sha + '\n', encoding='utf-8')


def host_tag() -> str:
    machine = platform.machine().lower()
    if sys.platform.startswith('linux') and machine in ('x86_64', 'amd64'):
        return 'linux-x86_64'
    if sys.platform == 'darwin':
        return 'darwin-x86_64'
    if os.name == 'nt':
        return 'windows-x86_64'
    raise RuntimeError(f'Unsupported host platform: {sys.platform}/{machine}')


def resolve_ndk(cli_ndk: str | None, expected_version: str) -> Path:
    raw = cli_ndk or os.environ.get('ANDROID_NDK_HOME') or os.environ.get('ANDROID_NDK_ROOT')
    if raw:
        ndk = Path(raw).resolve()
    else:
        sdk = os.environ.get('ANDROID_HOME') or os.environ.get('ANDROID_SDK_ROOT')
        if not sdk:
            raise RuntimeError('Specify --ndk or set ANDROID_NDK_HOME / ANDROID_HOME')
        ndk = Path(sdk).resolve() / 'ndk' / expected_version
    if not (ndk / 'source.properties').is_file():
        raise RuntimeError(f'Invalid Android NDK directory: {ndk}')
    props = (ndk / 'source.properties').read_text(encoding='utf-8')
    if expected_version not in props:
        print(f'Warning: expected NDK {expected_version}, found:\n{props.strip()}', flush=True)
    return ndk


def find_sdk_tool(name: str, sdk: Path | None) -> Path:
    suffix = '.exe' if os.name == 'nt' else ''
    if sdk:
        pinned = sdk / 'cmake' / '3.22.1' / 'bin' / (name + suffix)
        if pinned.is_file():
            return pinned
        installations = sorted((sdk / 'cmake').glob(f'*/bin/{name}{suffix}'))
        if installations:
            return installations[-1]
    located = shutil.which(name)
    if located:
        return Path(located)
    raise RuntimeError(f'{name} not found; install CMake/Ninja or pass --sdk')


def build_freetype(ndk: Path, sdk: Path | None, api: int, jobs: int) -> Path:
    ft_build = BUILD / 'freetype-build'
    ft_prefix = BUILD / 'freetype-prefix'
    if ft_build.exists():
        remove_tree(ft_build, BUILD)
    if ft_prefix.exists():
        remove_tree(ft_prefix, BUILD)
    ft_build.mkdir(parents=True)
    ft_prefix.mkdir(parents=True)

    cmake = find_sdk_tool('cmake', sdk)
    ninja = find_sdk_tool('ninja', sdk)
    toolchain_file = ndk / 'build' / 'cmake' / 'android.toolchain.cmake'

    run([
        cmake,
        '-S', ROOT / 'cmake' / 'freetype',
        '-B', ft_build,
        '-G', 'Ninja',
        f'-DCMAKE_MAKE_PROGRAM={ninja}',
        f'-DCMAKE_TOOLCHAIN_FILE={toolchain_file}',
        '-DANDROID_ABI=arm64-v8a',
        f'-DANDROID_PLATFORM=android-{api}',
        '-DANDROID_STL=none',
        '-DCMAKE_BUILD_TYPE=Release',
        f'-DCMAKE_INSTALL_PREFIX={ft_prefix}',
        f'-DFREETYPE_SOURCE_DIR={SOURCES / "freetype"}',
    ])
    run([cmake, '--build', ft_build, '--parallel', str(jobs)])
    run([cmake, '--install', ft_build])

    so_path = ft_prefix / 'lib' / 'libfreetype.so'
    header_path = ft_prefix / 'include' / 'freetype2' / 'ft2build.h'
    if not so_path.is_file() or not header_path.is_file():
        raise RuntimeError(f'Missing compiled FreeType outputs under {ft_prefix}')
    return ft_prefix


def prepare_include_overlay() -> Path:
    overlay = BUILD / 'include-overlay'
    if overlay.exists():
        remove_tree(overlay, BUILD)
    overlay.mkdir(parents=True)
    (overlay / 'cups').symlink_to((SOURCES / 'cups' / 'cups').resolve())
    for system_dir in ('X11', 'fontconfig'):
        src = Path('/usr/include') / system_dir
        if src.exists():
            (overlay / system_dir).symlink_to(src)
    return overlay


def create_dummy_libs(toolchain_bin: Path) -> Path:
    dummy = BUILD / 'dummy-libs'
    if dummy.exists():
        remove_tree(dummy, BUILD)
    dummy.mkdir(parents=True)
    ar = toolchain_bin / 'llvm-ar'
    for lib in ('libpthread.a', 'librt.a', 'libthread_db.a'):
        run([ar, 'rcs', dummy / lib])
    return dummy


def build_openjdk(
    ndk: Path,
    boot_jdk: Path,
    build_jdk: Path,
    ft_prefix: Path,
    lock: dict,
    jobs: int,
) -> Path:
    if not sys.platform.startswith('linux'):
        raise RuntimeError('OpenJDK Android cross-compilation is supported on Linux hosts only.')

    api = int(lock['api'])
    target = lock['target']
    toolchain_root = ndk / 'toolchains' / 'llvm' / 'prebuilt' / host_tag()
    toolchain_bin = toolchain_root / 'bin'
    sysroot = toolchain_root / 'sysroot'

    overlay = prepare_include_overlay()
    dummy_libs = create_dummy_libs(toolchain_bin)

    # OpenJDK requires an executable path for CC/CXX. The NDK entry points
    # select the target triple and Android API for both compile and link.
    cc = toolchain_bin / f'{target}{api}-clang'
    cxx = toolchain_bin / f'{target}{api}-clang++'

    cflags = ' '.join([
        '-DANDROID',
        '-D__ANDROID__=1',
        '-DLE_STANDALONE',
        '-O3',
        '-fPIC',
        f'-I{overlay}',
        '-Wno-int-conversion',
        '-Wno-error=implicit-function-declaration',
    ])
    cxxflags = ' '.join([
        '-DANDROID',
        '-D__ANDROID__=1',
        '-DLE_STANDALONE',
        '-O3',
        '-fPIC',
        f'-I{overlay}',
    ])
    ldflags = f'-Wl,-z,max-page-size=16384 -L{dummy_libs}'

    jdk_build_dir = BUILD / 'openjdk-out'
    if jdk_build_dir.exists():
        remove_tree(jdk_build_dir, BUILD)
    jdk_build_dir.mkdir(parents=True)

    cacerts = boot_jdk / 'lib' / 'security' / 'cacerts'
    if not cacerts.is_file():
        raise RuntimeError(f'Missing cacerts in boot JDK: {cacerts}')

    use_ccache = not os.environ.get('CCACHE_DISABLE') and shutil.which('ccache')
    configure_args = [
        'bash',
        str(SOURCES / 'openjdk' / 'configure'),
        f'--openjdk-target={target}',
        '--build=x86_64-unknown-linux-gnu',
        '--with-toolchain-type=clang',
        '--enable-ccache' if use_ccache else '--disable-ccache',
        f'--with-devkit={toolchain_root}',
        f'--with-sysroot={sysroot}',
        f'--with-boot-jdk={boot_jdk}',
        f'--with-build-jdk={build_jdk}',
        f'--with-cacerts-file={cacerts}',
        '--with-jvm-variants=server',
        '--with-jvm-features=-dtrace,-zero,-vm-structs,-epsilongc',
        '--with-debug-level=release',
        '--with-native-debug-symbols=none',
        '--with-stdc++lib=dynamic',
        '--enable-headless-only=yes',
        '--disable-precompiled-headers',
        '--disable-warnings-as-errors',
        '--enable-option-checking=fatal',
        '--with-zlib=system',
        '--with-freetype=system',
        f'--with-freetype-include={ft_prefix / "include" / "freetype2"}',
        f'--with-freetype-lib={ft_prefix / "lib"}',
        f'--with-cups-include={SOURCES / "cups"}',
        f'--with-fontconfig-include={overlay}',
        f'--x-includes={overlay / "X11"}',
        '--x-libraries=/usr/lib',
        f'--with-extra-cflags={cflags}',
        f'--with-extra-cxxflags={cxxflags}',
        f'--with-extra-ldflags={ldflags}',
        f'CC={cc}',
        f'CXX={cxx}',
        f'AR={toolchain_bin / "llvm-ar"}',
        f'NM={toolchain_bin / "llvm-nm"}',
        f'OBJCOPY={toolchain_bin / "llvm-objcopy"}',
        f'OBJDUMP={toolchain_bin / "llvm-objdump"}',
        f'READELF={toolchain_bin / "llvm-readelf"}',
        f'STRIP={toolchain_bin / "llvm-strip"}',
        'BUILD_CC=/usr/bin/clang',
        'BUILD_CXX=/usr/bin/clang++',
    ]
    run(configure_args, cwd=jdk_build_dir)
    run(['make', f'JOBS={jobs}', 'images'], cwd=jdk_build_dir)
    return jdk_build_dir


def assemble_jre(
    ndk: Path,
    jdk_build_dir: Path,
    build_jdk: Path,
    ft_prefix: Path,
    lock: dict,
) -> Path:
    jdk_image = jdk_build_dir / 'images' / 'jdk'
    jli_trace = jdk_build_dir / 'support' / 'link_opt' / 'default_jli_trace.txt'
    if not jli_trace.is_file():
        raise RuntimeError(f'Missing JLI trace (needed for DirectMethodHandle$Holder): {jli_trace}')
    if not (jdk_image / 'jmods').is_dir():
        raise RuntimeError(f'Missing jmods directory: {jdk_image / "jmods"}')

    jre_dir = BUILD / 'jre'
    if jre_dir.exists():
        remove_tree(jre_dir, BUILD)

    jlink = build_jdk / 'bin' / 'jlink'
    modules = ','.join(lock['modules'])
    run([
        jlink,
        f'--generate-jli-classes=@{jli_trace}',
        '--module-path', jdk_image / 'jmods',
        '--add-modules', modules,
        '--output', jre_dir,
        '--compress=zip-0',
        '--no-man-pages',
        '--no-header-files',
        '--release-info', jdk_image / 'release',
    ])

    jre_lib = jre_dir / 'lib'
    shutil.copy2(ft_prefix / 'lib' / 'libfreetype.so', jre_lib / 'libfreetype.so')

    api = int(lock['api'])
    target = lock['target']
    toolchain_bin = ndk / 'toolchains' / 'llvm' / 'prebuilt' / host_tag() / 'bin'
    cc = toolchain_bin / f'{target}{api}-clang'
    run([
        cc,
        '-shared',
        '-fPIC',
        '-O2',
        '-Wl,-z,max-page-size=16384',
        '-Wl,-soname,libawt_xawt.so',
        '-Wl,--no-as-needed',
        f'-L{jre_lib}',
        '-lawt_headless',
        str(ROOT / 'stub' / 'awt_xawt_stub.c'),
        '-o', str(jre_lib / 'libawt_xawt.so'),
    ])

    for rel in REMOVED_FROM_JRE:
        target_path = jre_dir / rel
        if target_path.is_dir():
            remove_tree(target_path, jre_dir)
        elif target_path.exists() or target_path.is_symlink():
            target_path.unlink()

    shutil.copy2(ROOT / 'config' / 'fontconfig.properties', jre_lib / 'fontconfig.properties')

    strip_tool = toolchain_bin / 'llvm-strip'
    for so_file in sorted(jre_dir.rglob('*.so')):
        run([strip_tool, '--strip-unneeded', so_file])

    return jre_dir


def parse_release(release_path: Path) -> dict[str, str]:
    fields: dict[str, str] = {}
    for raw in release_path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        fields[key.strip()] = value.strip().strip('"')
    return fields


def parse_class_method_names(data: bytes) -> set[str]:
    """Read declared method names from a JVM class file (JVMS §4.1)."""
    magic, _minor, _major, cp_count = struct.unpack_from('>IHHH', data, 0)
    if magic != 0xCAFEBABE:
        raise RuntimeError(f'Invalid classfile magic: {hex(magic)}')
    offset = 10
    utf8: dict[int, str] = {}
    index = 1
    while index < cp_count:
        tag = data[offset]
        offset += 1
        if tag == 1:  # CONSTANT_Utf8
            length = struct.unpack_from('>H', data, offset)[0]
            offset += 2
            utf8[index] = data[offset:offset + length].decode('utf-8', 'replace')
            offset += length
        elif tag in (3, 4, 9, 10, 11, 12, 17, 18):
            offset += 4
        elif tag in (5, 6):  # Long / Double occupy two constant-pool entries
            offset += 8
            index += 1
        elif tag in (7, 8, 16, 19, 20):
            offset += 2
        elif tag == 15:
            offset += 3
        else:
            raise RuntimeError(f'Unknown constant-pool tag {tag} at index {index}')
        index += 1

    offset += 6  # access_flags, this_class, super_class
    iface_count = struct.unpack_from('>H', data, offset)[0]
    offset += 2 + 2 * iface_count
    names: set[str] = set()
    for _section in range(2):  # fields, then methods
        count = struct.unpack_from('>H', data, offset)[0]
        offset += 2
        names = set()
        for _ in range(count):
            _access, name_idx, _desc_idx, attr_count = struct.unpack_from('>HHHH', data, offset)
            offset += 8
            names.add(utf8[name_idx])
            for _ in range(attr_count):
                _attr_name, attr_len = struct.unpack_from('>HI', data, offset)
                offset += 6 + attr_len
    return names


def audit_runtime_features(jre_dir: Path, build_jdk: Path, toolchain_bin: Path):
    """Check the JLI generation and native patches used by this branch."""
    # Confirm DirectMethodHandle$Holder has pre-generated invoke* methods (FFM / MethodHandle).
    # Extract via build JDK's jimage and parse bytecode directly so we keep lib/jrt-fs.jar excluded.
    jimage = build_jdk / 'bin' / 'jimage'
    with tempfile.TemporaryDirectory(prefix='jre-jli-audit-') as audit_dir:
        run([
            jimage,
            'extract',
            '--dir', audit_dir,
            '--include', 'glob:/java.base/java/lang/invoke/DirectMethodHandle$Holder.class',
            jre_dir / 'lib' / 'modules',
        ])
        holder_class = (
            Path(audit_dir) / 'java.base' / 'java' / 'lang' / 'invoke' / 'DirectMethodHandle$Holder.class'
        )
        if not holder_class.is_file():
            raise RuntimeError('DirectMethodHandle$Holder.class missing from lib/modules')
        methods = parse_class_method_names(holder_class.read_bytes())
    if not {'invokeStatic', 'invokeSpecial'}.issubset(methods):
        raise RuntimeError(f'DirectMethodHandle$Holder lacks pre-generated JLI methods: {sorted(methods)}')

    # Confirm statx patch took effect in libjava.so (Linux < 4.11 safety).
    libjava_bytes = (jre_dir / 'lib' / 'libjava.so').read_bytes()
    if b'statx' in libjava_bytes:
        raise RuntimeError('lib/libjava.so still contains statx reference!')

    nm = toolchain_bin / 'llvm-nm'

    # Confirm libsyslookup.so exports Bionic-missing FFM POSIX/GNU symbols (e.g. for oshi-core-ffm).
    syslookup_out = subprocess.check_output(
        [str(nm), '-D', '--defined-only', str(jre_dir / 'lib' / 'libsyslookup.so')],
        text=True,
    )
    syslookup_syms = {line.split()[-1].split('@')[0] for line in syslookup_out.splitlines() if line.strip()}
    missing_utmpx = {'setutxent', 'getutxent', 'endutxent'} - syslookup_syms
    if missing_utmpx:
        raise RuntimeError(f'lib/libsyslookup.so missing exported utmpx stubs: {sorted(missing_utmpx)}')


def audit_jre(ndk: Path, jre_dir: Path, build_jdk: Path, lock: dict) -> dict:
    for rel in REQUIRED_JRE_FILES:
        file_path = jre_dir / rel
        if not file_path.is_file() or file_path.stat().st_size == 0:
            raise RuntimeError(f'Required JRE file missing or empty: {rel}')

    if list(jre_dir.rglob('*.ttf')) or list(jre_dir.rglob('*.ttc')):
        raise RuntimeError('Unexpected bundled font file found in JRE output')

    release_fields = parse_release(jre_dir / 'release')
    java_ver = release_fields.get('JAVA_VERSION', '')
    if java_ver.partition('.')[0] != str(major_version(lock)):
        raise RuntimeError(f'Unexpected JAVA_VERSION in release: {java_ver}')
    if release_fields.get('OS_ARCH') != 'aarch64':
        raise RuntimeError(f'Unexpected OS_ARCH in release: {release_fields.get("OS_ARCH")}')
    if release_fields.get('OS_NAME') != 'Linux':
        raise RuntimeError(f'Unexpected OS_NAME in release: {release_fields.get("OS_NAME")}')

    present_modules = set(release_fields.get('MODULES', '').split())
    missing_modules = sorted(set(lock['modules']) - present_modules)
    if missing_modules:
        raise RuntimeError(f'Missing modules in release: {missing_modules}')

    toolchain_bin = ndk / 'toolchains' / 'llvm' / 'prebuilt' / host_tag() / 'bin'
    audit_runtime_features(jre_dir, build_jdk, toolchain_bin)
    readelf = toolchain_bin / 'llvm-readelf'

    so_files = sorted(jre_dir.rglob('*.so'))
    internal_sonames = {p.name for p in so_files}
    allowed_needed = SYSTEM_ALLOWED_NEEDED | internal_sonames

    elf_reports = {}
    for so_file in so_files:
        elf = subprocess.check_output([str(readelf), '-h', '-d', '-l', str(so_file)], text=True)
        if 'AArch64' not in elf:
            raise RuntimeError(f'Incorrect ELF architecture: {so_file}')
        for line in elf.splitlines():
            stripped = line.strip()
            if stripped.startswith('LOAD') and int(stripped.split()[-1], 16) < 16384:
                raise RuntimeError(f'ELF LOAD alignment below 16 KiB in {so_file.relative_to(jre_dir)}: {stripped}')
        needed = re.findall(r'\(NEEDED\).*\[(.*?)\]', elf)
        unexpected = set(needed) - allowed_needed
        if unexpected:
            raise RuntimeError(f'Unexpected DT_NEEDED in {so_file.relative_to(jre_dir)}: {sorted(unexpected)}')
        rel = so_file.relative_to(jre_dir).as_posix()
        if rel == 'lib/server/libjvm.so' and 'libc++_shared.so' not in needed:
            raise RuntimeError('libjvm.so must link against the shared Android C++ runtime')
        elf_reports[rel] = {
            'sha256': digest(so_file),
            'bytes': so_file.stat().st_size,
            'needed': needed,
        }

    return {
        'java_version': java_ver,
        'temurin_release': lock['temurin_release'],
        'abi': lock['abi'],
        'api': lock['api'],
        'ndk': (ndk / 'source.properties').read_text(encoding='utf-8').strip(),
        'modules': sorted(present_modules),
        'sources': lock['sources'],
        'libraries': elf_reports,
    }


def package_jre(jre_dir: Path, manifest: dict, name: str):
    DIST.mkdir(parents=True, exist_ok=True)
    tar_path = BUILD / 'jre.tar'
    zst_path = DIST / f'{name}.tar.zst'
    tar_path.unlink(missing_ok=True)
    zst_path.unlink(missing_ok=True)

    def reset_tarinfo(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.mtime = 0
        info.uid = 0
        info.gid = 0
        info.uname = 'root'
        info.gname = 'root'
        if info.isdir():
            info.mode = 0o755
        elif info.name.endswith('.so') or (info.mode & 0o111):
            info.mode = 0o755
        else:
            info.mode = 0o644
        return info

    with tarfile.open(tar_path, 'w', format=tarfile.PAX_FORMAT) as tar:
        for item in sorted(jre_dir.rglob('*'), key=lambda p: p.relative_to(jre_dir).as_posix()):
            rel = item.relative_to(jre_dir).as_posix()
            tar.add(item, arcname=rel, recursive=False, filter=reset_tarinfo)

    zstd_bin = shutil.which('zstd')
    if not zstd_bin:
        raise RuntimeError('zstd CLI not found in PATH')
    run([zstd_bin, '--ultra', '-22', '--long=27', '-T0', '--check', '--rm', str(tar_path), '-o', str(zst_path)])

    manifest_path = DIST / 'manifest.json'
    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')

    sums_lines = [
        f'{digest(zst_path)}  {zst_path.name}',
        f'{digest(manifest_path)}  {manifest_path.name}',
    ]
    (DIST / 'SHA256SUMS').write_text('\n'.join(sums_lines) + '\n', encoding='utf-8')
    print(f'Packaged {zst_path} ({zst_path.stat().st_size / (1024 * 1024):.2f} MiB)', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ndk', help='Path to Android NDK (defaults to ANDROID_NDK_HOME or ANDROID_HOME)')
    parser.add_argument('--sdk', help='Path to Android SDK (for CMake/Ninja)')
    parser.add_argument('--boot-jdk', help='Path to host JDK (defaults to JAVA_HOME)')
    parser.add_argument('--build-jdk', help='Path to host build JDK (defaults to --boot-jdk)')
    parser.add_argument('--jobs', type=int, default=os.cpu_count() or 4, help='Parallel compile jobs')
    parser.add_argument('--fetch-only', action='store_true', help='Only download and verify locked sources')
    parser.add_argument('--populate-lock-sha', action='store_true', help='Compute missing sha256 into sources.lock.json')
    parser.add_argument('--patch-only', action='store_true', help='Fetch sources and verify OpenJDK patch applies')
    parser.add_argument('--skip-fetch', action='store_true', help='Reuse already extracted sources in build/src')
    args = parser.parse_args()

    lock = load_lock()

    if not args.skip_fetch:
        updated = fetch(lock, populate_missing_sha=args.populate_lock_sha)
        if updated:
            LOCK_PATH.write_text(json.dumps(lock, indent=2) + '\n', encoding='utf-8')
            print('Updated missing sha256 values in sources.lock.json', flush=True)

    if args.fetch_only:
        return

    apply_patches(lock)
    if args.patch_only:
        return

    ndk = resolve_ndk(args.ndk, lock['ndk_version'])
    sdk = Path(args.sdk).resolve() if args.sdk else (
        Path(os.environ['ANDROID_HOME']).resolve() if os.environ.get('ANDROID_HOME') else None
    )
    boot_jdk_raw = args.boot_jdk or os.environ.get('JAVA_HOME')
    if not boot_jdk_raw:
        raise RuntimeError('Specify --boot-jdk or set JAVA_HOME')
    boot_jdk = Path(boot_jdk_raw).resolve()
    build_jdk = Path(args.build_jdk).resolve() if args.build_jdk else boot_jdk

    # OpenJDK derives HOTSPOT_BUILD_TIME from SOURCE_DATE_EPOCH.
    if 'SOURCE_DATE_EPOCH' not in os.environ and (ROOT / '.git').exists():
        os.environ['SOURCE_DATE_EPOCH'] = subprocess.check_output(
            ['git', 'log', '-1', '--format=%ct'], cwd=ROOT, text=True,
        ).strip()

    ft_prefix = build_freetype(ndk, sdk, int(lock['api']), args.jobs)
    jdk_build_dir = build_openjdk(ndk, boot_jdk, build_jdk, ft_prefix, lock, args.jobs)
    jre_dir = assemble_jre(ndk, jdk_build_dir, build_jdk, ft_prefix, lock)
    manifest = audit_jre(ndk, jre_dir, build_jdk, lock)
    package_jre(jre_dir, manifest, artifact_name(lock))


if __name__ == '__main__':
    main()
