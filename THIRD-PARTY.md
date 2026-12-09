# Third-Party Licenses & Source Disclosures

`AndroidJre-build` builds and packages an Android `arm64-v8a` Java 25 runtime from locked upstream source archives.

## Components

1. **OpenJDK (`openjdk/jdk25u`)**
   - License: GNU General Public License, version 2, with the Classpath Exception (`GPLv2+CE`).
   - Modifications: Modular Android/Bionic compatibility patches in `patches/0001-*.patch` through `patches/0007-*.patch` and headless AWT stub in `stub/awt_xawt_stub.c`.
   - Upstream Android patch provenance: Derived from `FCL-Team/Android-OpenJDK-Build` (`Build_JRE_25`), which originates from `PojavLauncherTeam/android-openjdk-build-multiarch` (also referenced by `AngelAuraMC/angelauramc-openjdk-build`), together with the `statx` Android workaround aligned with `termux/termux-packages#24652`.
   - Corresponding source: Exact upstream commit and SHA-256 are pinned in `sources.lock.json`, and the full patch set + build scripts are maintained in this repository.

2. **FreeType (`freetype/freetype`)**
   - License: FreeType License (FTL) or GPLv2 (`LICENSE.TXT`, `FTL.TXT`, `GPLv2.TXT` in the FreeType source tree).
   - Built as a minimal pure-C shared library (`libfreetype.so`) without optional `zlib`, `bzip2`, `libpng`, `harfbuzz`, or `brotli` dependencies.

3. **CUPS (`openprinting/cups`)**
   - License: Apache License 2.0.
   - Used for compile-time headers only (`--with-cups-include`); no `libcups.so` binary is compiled or linked at runtime.

4. **Android NDK (`libc++_shared` / Bionic headers)**
   - The JRE archive does not bundle `libc++_shared.so`; host Android applications provide it via `ANDROID_STL=c++_shared`.
   - NDK `NOTICE` / `NOTICE.toolchain` files are included in the release `licenses/` directory when packaged.
