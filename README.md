# AndroidJre-build

为 **AnmicanLauncher** 构建 **OpenJDK 25 / Android `arm64-v8a` / API 29+** 运行时（JRE 25）。

这是一个独立的源码构建仓库：版本、commit 与 SHA-256 全部锁定在 [sources.lock.json](sources.lock.json)，由 GitHub Actions 自动编译、审计并发布 Release 产物；启动器侧只消费发布的 `.tar.zst` 产物，不在 App 构建过程中编译 OpenJDK。

---

## 产物与版本

| 项目 | 选型与说明 |
| --- | --- |
| 目标架构 | `arm64-v8a`（`aarch64-linux-android`） |
| Android NDK / API | NDK `28.2.13676358`（r28c，默认 16 KiB ELF 页对齐），API `29` |
| JDK 上游源码 | `openjdk/jdk25u`（当前锁定见 [sources.lock.json](sources.lock.json)，起始 `jdk-25.0.5.1-ga`） |
| Boot / Build JDK 与 `cacerts` | 同版本 Eclipse Temurin 25（由 CI 中 `actions/setup-java` 拉取，不自编宿主机 JDK） |
| FreeType | `freetype/freetype` `VER-2-15-0`（修复 2.14.3 漏洞；极简纯 C CMake 构建，不拉取 zlib/png/harfbuzz/bzip2/brotli） |
| CUPS | `openprinting/cups` `v2.4.21`（仅编译期使用头文件，运行时不链接 `libcups.so`） |
| CI 运行环境 | `ubuntu-26.04` |
| 发布产物 | `jre25-android-arm64.tar.zst`（`zstd --ultra -22 --long=27`）+ `manifest.json` + `SHA256SUMS` |

---

## 补丁来源与模块化拆分

OpenJDK 25 跑在 Android Bionic 上所需的补丁存放在 [patches/](patches/README.md)，按功能拆分为 7 个顺序编号文件（`0001` → `0007`）：

- **上游来源声明**：主体补丁借鉴整理自 **[FCL-Team/Android-OpenJDK-Build](https://github.com/FCL-Team/Android-OpenJDK-Build)**（`Build_JRE_25` 分支）；禁用 Android `statx()` 探测的修复同时参考了 **[termux/termux-packages#24652](https://github.com/termux/termux-packages/pull/24652)**。
- **本仓库针对性整理**：删除了全部 32 位 `arm` / `x86` 补丁，以及 API 29 Bionic 已原生提供的 `ifaddrs` / `getgrgid_r` / `getgrnam_r` / `nl_langinfo` / `posix_spawn` 兼容桩；再按“构建系统、HotSpot、JLI、NIO statx、网络 DNS/IPv6、Headless AWT、TinyIconv/Agent”拆分为 7 个独立补丁文件，详细说明见 [patches/README.md](patches/README.md)。

---

## 目录职责划分

- `.cache/`：**只存放下载并校验过 SHA-256 的原始 `.tar.gz` 压缩包**（便于 CI 按 `sources.lock.json` 缓存，调整补丁不会让下载缓存失效）。
- `build/src/`：解压后的源码工作树与打好补丁的目录。
- `build/`：FreeType 编译输出、OpenJDK 编译中间产物与组装中的 JRE。
- `dist/`：最终生成的 `jre25-android-arm64.tar.zst`、`manifest.json` 与 `SHA256SUMS`。

---

## 为什么做这些架构选择？

1. **只编 `arm64-v8a` + API 29 + NDK r28c**
   - 与启动器及原生库（LWJGL 等）统一工具链到 **NDK r28c**，保证所有 `.so` 原生支持 Android 15+ 的 **16 KiB 页对齐**。
   - 目标 API 为 `29`（Android 10+），免去旧版 API 兼容桩导致的头文件冲突。
2. **不打包 `libc++_shared.so`**
   - OpenJDK C++ 库（如 `libjvm.so`、使用 `libtinyiconv` 的 `libjava.so` / `libinstrument.so` / `libjdwp.so`）统一以 `-nostdlib++ -lc++_shared` 链接动态 C++ 运行时，防止引入两份 `libc++` 引发冲突。
   - **`libc++_shared.so` 由宿主 Android 应用统一打包**，JRE 压缩包内不再重复携带；请确保宿主 App 编译所用 NDK 版本不低于本仓库 NDK r28c。
3. **JRE 自带独立 `libfreetype.so`（2.15.0）**
   - 与桌面端职责划分一致：JRE 包内的 `libfreetype.so` 专供 OpenJDK `java.desktop` / `libfontmanager.so` 使用；Minecraft 本体调用的 FreeType 由启动器原生库分发侧按游戏版本提供，两边解耦、互不依赖。
4. **使用 `jlink` 精简运行时，并显式保留 JLI Holder 预生成方法**
   - 剔除 `javac` / `bin/` / `jrt-fs.jar` / `ct.sym` / `lib/jexec` / `lib/jspawnhelper` 等开发工具与 Android 上不可用的子进程辅助程序，保留游戏、Mod（含 `java.instrument` Agent、`jdk.incubator.vector`、`jdk.jdwp.agent`、`jdk.jfr` 等）所需的完整运行期模块。
   - 交叉编译时将 `--generate-jli-classes=@.../default_jli_trace.txt` 传给 `jlink`，预生成 `DirectMethodHandle$Holder` 等类的调用适配方法。构建审计使用宿主机 `jimage` 提取 `DirectMethodHandle$Holder.class` 并直接解析字节码方法表，无需为了审计而在最终产物中保留 `lib/jrt-fs.jar`。
5. **不自带字体文件（无闭源 Lucida 字体）**
   - `java.desktop` 字体配置文件 [config/fontconfig.properties](config/fontconfig.properties) 直接映射至 Android 系统字体目录 `/system/fonts/`（如 `Roboto`、`NotoSerif`、`DroidSansMono` 与 `NotoSansCJK-Regular.ttc`）。
   - **包内不附带任何 `.ttf` / `.ttc` 字体文件**，彻底避免老版 OpenJDK 闭源 Lucida 字体的体积冗余与版权隐患。若在极少数魔改系统或极端定制 ROM 中系统字体路径完全缺失，调用 AWT `Font` 渲染的 Mod 可能会找不到物理字体；Minecraft 本体文字渲染走 LWJGL + FreeType，不受此配置影响。
6. **单一 `.tar.zst` 高压分发**
   - 压缩计算全部交给 GitHub Actions（`zstd --ultra -22 --long=27 -T0 --check`），兼顾高压缩比与 Android 端 `zstd-jni` 秒级解压体验。
7. **监控 Eclipse Temurin 25 自动提 PR 更新 & 严格按 Tag 发版**
   - 每日定时任务 [check-upstream.yml](.github/workflows/check-upstream.yml) 查询 Adoptium API，仅在同版本 **Temurin 25** 二进制也已就绪后才自动更新 `sources.lock.json` 并发起 PR，保证 CI 中源码 tag 与宿主机 `--with-boot-jdk` / `--with-build-jdk` 版本严格一致。
   - 仅在推送符合 `25.*-android.*` 规范的 Git Tag（且前缀匹配 `sources.lock.json` 的 `jdk_version`）时触发发布 GitHub Release，不提供无 Tag 的自动兜底发布，保证每个 Release 严格对应唯一源码提交与 Tag。

---

## 本地构建与验证

- 完整交叉编译需在 **Linux x86_64** 宿主机执行（依赖 OpenJDK `configure` / `make`、GCC 宿主编译器、X11/fontconfig 编译期头文件、`zstd` 与 JDK 25）。
- 在 Windows / Linux 均可先执行源码拉取校验与补丁检查：

```sh
# 仅下载并校验锁定源码的 SHA-256（产物只保存在 .cache/，解压到 build/src/）
python build.py --fetch-only

# 下载/解压源码并逐个验证 patches/*.patch 是否无冲突应用
python build.py --patch-only
```

Linux 完整构建命令：

```sh
python build.py \
  --ndk /path/to/android-sdk/ndk/28.2.13676358 \
  --sdk /path/to/android-sdk \
  --boot-jdk /path/to/temurin-25-jdk
```

手动检查上游是否有新版 Temurin 25：

```sh
python scripts/update_upstream.py --check
```

---

## 审计门禁

每次构建结束都会在打包前自动执行审计，任一项不通过即失败：
- 校验 `release`（`JAVA_VERSION="25..."`、`OS_ARCH="aarch64"`、`OS_NAME="Linux"`、`MODULES` 完整）；
- 校验 `DirectMethodHandle$Holder` 包含预生成 `invokeStatic` / `invokeSpecial` 方法；
- 校验 `lib/libjava.so` 中不包含 `statx`（确保低内核版本兼容性补丁生效）；
- 用 `llvm-readelf` 扫描所有 `.so`：确认全部为 `AArch64`、**每个 `PT_LOAD` 段对齐 ≥ 16 KiB**、`DT_NEEDED` 严格限制在系统库（`libc.so` / `libm.so` / `libdl.so` / `libz.so` / `libc++_shared.so`）及 JRE 内部库白名单内；
- 确认包内无任何 `.ttf` / `.ttc` 字体文件与开发工具残留。

---

## 许可说明

本仓库自身的构建脚本与配置采用 [MIT 协议](LICENSE)开源；第三方上游源码与产物各自保留其原有许可证，详情见 [THIRD-PARTY.md](THIRD-PARTY.md)。OpenJDK 遵循 **GPLv2 with Classpath Exception**，FreeType 遵循 **FTL / GPLv2**，CUPS 头文件遵循 **Apache-2.0**。
