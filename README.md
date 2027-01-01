# AndroidJre-build · JRE 25

从 OpenJDK 25 源码交叉编译并打包适用于 Android 10（API 29）及以上版本的 ARM64 Java 运行时。源码提交和 SHA-256 校验值见 [sources.lock.json](sources.lock.json)。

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

OpenJDK 25 跑在 Android Bionic 上所需的补丁存放在 [patches/](patches/README.md)，按功能拆分为 8 个顺序编号文件（`0001` → `0008`）：

- **上游来源声明**：主体补丁借鉴整理自 **[FCL-Team/Android-OpenJDK-Build](https://github.com/FCL-Team/Android-OpenJDK-Build)**（`Build_JRE_25` 分支）；禁用 Android `statx()` 探测的修复同时参考了 **[termux/termux-packages#24652](https://github.com/termux/termux-packages/pull/24652)**。
- **本仓库针对性整理**：删除了全部 32 位 `arm` / `x86` 补丁，以及 API 29 Bionic 已原生提供的 `ifaddrs` / `getgrgid_r` / `getgrnam_r` / `nl_langinfo` / `posix_spawn` 兼容桩，直接使用 Bionic 的 `iconv`，不再内置 TinyIconv；再按“构建系统、HotSpot、JLI、NIO statx、网络 DNS/IPv6、Headless AWT、禁用 Serviceability Agent、FFM”拆分为 8 个独立补丁文件，详细说明见 [patches/README.md](patches/README.md)。

---

## 目录职责划分

- `.cache/`：**只存放下载并校验过 SHA-256 的原始 `.tar.gz` 压缩包**（便于 CI 按 `sources.lock.json` 缓存，调整补丁不会让下载缓存失效）。
- `build/src/`：解压后的源码工作树与打好补丁的目录。
- `build/`：FreeType 编译输出、OpenJDK 编译中间产物与组装中的 JRE。
- `dist/`：最终生成的 `jre25-android-arm64.tar.zst`、`manifest.json` 与 `SHA256SUMS`。

---

## 运行时内容与依赖

- 使用 NDK r28c 构建，要求所有原生库的 ELF 加载段至少按 16 KiB 对齐。
- 宿主应用需提供 `libc++_shared.so`。JRE 包内包含供 `java.desktop` 使用的 `libfreetype.so`，字体通过 [fontconfig.properties](config/fontconfig.properties) 映射到 Android 系统字体。定制系统若缺少对应字体，AWT 的字体渲染可能受影响。
- 使用 `jlink` 按锁文件中的模块清单组装运行时，保留 `java.instrument`、`jdk.incubator.vector`、`jdk.jdwp.agent`、`jdk.jfr` 等模块。包内不含 `bin/`、`javac`、`jrt-fs.jar`、`ct.sym`、`jexec` 和 `jspawnhelper`。
- 构建时通过 `--generate-jli-classes` 预生成方法句柄适配代码，打包前用宿主 JDK 的 `jimage` 验证。

## 发布

[查看 JRE 25 的全部发布版本](https://github.com/Anmican/AndroidJre-build/releases?q=tag%3A25)

[构建工作流](.github/workflows/build.yml) 在推送到 `jre25` 或向该分支提交 PR 时编译、审计并上传产物。默认以 Git 提交时间设置 `SOURCE_DATE_EPOCH`，也可在本地显式指定。

推送 `25.*-android.*` 标签时，版本号必须与 [sources.lock.json](sources.lock.json) 一致。发布流程只复用 `jre25` 分支上同一提交的成功推送构建，发布前校验压缩包和清单的 SHA-256。

- 若分支构建仍在排队或运行，发布任务会等待。查询和等待合计限时 20 分钟。
- 若 60 秒内未找到构建、构建被取消，或产物缺失、过期，则从标签重新构建，跳过源码缓存并禁用 `ccache`。
- 若分支构建失败、查询超时或校验失败，则停止发布。

## 本地构建与验证

- 完整交叉编译需在 **Linux x86_64** 宿主机执行（依赖 OpenJDK `configure` / `make`、宿主 Clang/Clang++ 和 LLD、X11/fontconfig 编译期头文件、`zstd` 与 JDK 25）。
- Android 目标使用 NDK 自带的 Clang。若已安装 `ccache`，构建脚本会启用 OpenJDK 的编译缓存。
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
