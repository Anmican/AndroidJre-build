# Android 补丁说明

本目录下的补丁在打包前按编号顺序（`0001` → `0007`）应用到 `openjdk/jdk21u` 源码树。

## 上游来源与致谢

- 主体补丁整理自 **[FCL-Team/Android-OpenJDK-Build](https://github.com/FCL-Team/Android-OpenJDK-Build)**（`Build_JRE_25` 分支提交 `e1f447b392`）。
- 其中禁用 Android `statx()` 系统调用探测的修复与 **[termux/termux-packages#24652](https://github.com/termux/termux-packages/pull/24652)** 一致，用于避免旧版 Android 内核（Linux < 4.11）加载类时触发异常或崩溃。

## 针对本仓库目标（`arm64-v8a` + `API 29`）的精简

为降低维护复杂度，在合并进本仓库时做了如下拆分与清理：
- **剔除非目标架构补丁**：移除 32 位 `arm` 与 `x86` 专用源码修改；
- **剔除低版本 API 兼容桩**：由于目标平台为 **Android API 29+**，Bionic 已原生提供 `ifaddrs`（API 24+）、`getgrgid_r` / `getgrnam_r`（API 24+）、`nl_langinfo`（API 26+）与 `posix_spawn`（API 28+），已移除这些在 API 29 头文件中会产生符号或定义冲突的 polyfill 代码；
- **模块化拆分**：补丁按职责拆成 7 个独立文件，后续跟随 `jdk21u` 升级时更容易定位冲突。

## 补丁清单

| 编号 | 文件 | 职责范围 |
| --- | --- | --- |
| `0001` | [0001-build-android-toolchain.patch](0001-build-android-toolchain.patch) | Autoconf / Makefile 交叉编译与 Android/Clang 标志适配（`platform.m4`、`toolchain.m4`、`libraries.m4` 等），并在 `JvmMapfile.gmk` 中仅收集已定义的外部符号，避免将局部虚表写入 `libjvm.so` 的导出表 |
| `0002` | [0002-hotspot-android-bionic-aarch64.patch](0002-hotspot-android-bionic-aarch64.patch) | HotSpot VM 对 Android Bionic 与 AArch64 的适配（`os_linux.cpp`、`os_posix.cpp`、`aarch64_get_thread_helper`、`elfFile.hpp`） |
| `0003` | [0003-jdk-jli-and-libjava-android.patch](0003-jdk-jli-and-libjava-android.patch) | OpenJDK 的 JLI 与核心库适配（`libjli/java_md.c` 路径解析、`jni_util_md.c`、`ProcessImpl_md.c` 在 Android 强制使用 `MODE_FORK` 避免 Bionic `posix_spawn` 底层 `vfork` 破坏 ART `libsigchain` 的 `SIGSEGV` 处理器） |
| `0004` | [0004-jdk-nio-disable-statx-on-android.patch](0004-jdk-nio-disable-statx-on-android.patch) | `UnixNativeDispatcher.c` 在 Android 上禁用 `statx` 探测 |
| `0005` | [0005-jdk-net-android-dns-and-ipv6.patch](0005-jdk-net-android-dns-and-ipv6.patch) | 网络与 DNS 适配（支持 `ext.net.resolvPath` 属性、绕过 `IPv6_supported` 探测异常与 `netinet/in.h` 头文件） |
| `0006` | [0006-jdk-desktop-headless-android.patch](0006-jdk-desktop-headless-android.patch) | Headless AWT 适配（禁用 `libjsound`/`libsplashscreen`、`libfontmanager` 链接 `libawt_headless`、`/proc/self/maps` 定位库路径） |
| `0007` | [0007-jdk-disable-saproc.patch](0007-jdk-disable-saproc.patch) | 跳过未打包的 Serviceability Agent 原生库 |

JDK 21 使用 `Awt2dLibraries.gmk` 构建字体库。API 29 可直接使用 Bionic 的 `iconv`，无需内置 TinyIconv。本分支未加入为 `oshi-core-ffm` 提供的 `utmpx` 桩，依赖这三个符号的应用需要单独验证。
