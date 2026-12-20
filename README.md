# AndroidJre-build

从 OpenJDK 源码交叉编译并打包适用于 Android 的 Java 运行时（JRE），支持 **arm64-v8a，Android 10（API 29）及以上**。

从 [Releases](https://github.com/Anmican/AndroidJre-build/releases) 下载对应版本的压缩包、构建清单和 SHA-256 校验文件。

| Release | Branch |
| --- | --- |
| [JRE 25](https://github.com/Anmican/AndroidJre-build/releases?q=tag%3A25) | [jre25](https://github.com/Anmican/AndroidJre-build/tree/jre25) |
| [JRE 21](https://github.com/Anmican/AndroidJre-build/releases?q=tag%3A21) | [jre21](https://github.com/Anmican/AndroidJre-build/tree/jre21) |
| [JRE 17](https://github.com/Anmican/AndroidJre-build/releases?q=tag%3A17) | [jre17](https://github.com/Anmican/AndroidJre-build/tree/jre17) |

各版本独立构建和发布。`main` 的[上游检查](.github/workflows/check-upstream.yml)每天在北京时间 08:00 运行，也可手动触发。检测到新的 Temurin 发行版后，工作流会向对应版本分支提交更新 `sources.lock.json` 的 PR。

本仓库的构建脚本和配置采用 [MIT 许可](LICENSE)。OpenJDK、第三方组件和补丁的来源及许可见各版本分支的 `THIRD-PARTY.md`。
