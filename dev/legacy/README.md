# GTSteam 1.12.2 最小开发环境

在 Windows x64 上构建原作者的 GTSteam，使用 Java 8 的 Forge 独立服务端验证模组加载、建档及停服。需要 Git、Python 3.11+ 和三个 JDK。脚本使用 Python 标准库。只需克隆这个 fork 的环境分支，首次准备需要联网。

## 版本

| 用途 | 固定版本 |
| --- | --- |
| 可运行的 SteamTech 源码 | [2ce5e1e](https://github.com/GTQT/GregTech-SteamTech/commit/2ce5e1e8b9423ea33a0d71f1c123e909053b0e0e)，上游 1.9.0 |
| 对照的上游 master | [ccbb394](https://github.com/GTQT/GregTech-SteamTech/commit/ccbb394cfc155b8df24cff064cfa9c75ed7af9c1)，紧接着的一个提交 |
| 编译环境 | Gradle Wrapper 8.5、RetroFuturaGradle 1.4.1、Forge 14.23.5.2847、MCP stable_39 |
| 编译用 GregTech | [GTQT 组织留存的 1.9.0 开发 JAR](https://github.com/GTQT/VisualOres-Meowmel/blob/a9f5e8e3/libs/gregtech-gtqt-1.12.2-1.9.0.jar)，SHA-256 与来源见同目录 dependencies.lock.json |
| 独立服务端 | Minecraft 1.12.2、Forge 14.23.5.2860、Java 8 |

使用固定依赖时，master 的蒸发池在第 70、273 行调用了缺失的零参数 `StructureDefinition.builder()`。上一个作者提交在这两处使用该依赖公开的三参数方法，已经实际构建并进服。默认命令在独立 Git worktree 中构建这个提交，主检出及 fork 的 master 保留上游代码。

## 构建

```powershell
git clone --branch codex/legacy-dev-env https://github.com/UnivmemorN/GregTech-SteamTech.git GTSteam-1.12.2
cd GTSteam-1.12.2
git remote add upstream https://github.com/GTQT/GregTech-SteamTech.git
```

将解压后的 JDK 根目录分别放在 `.legacy-dev/jdks/java8`、`java16`、`java17`（各自应含 `bin` 和 `release`），或者将 `GTSTEAM_JAVA8`、`GTSTEAM_JAVA16`、`GTSTEAM_JAVA17` 指向其安装目录。Java 17 运行 Gradle，Java 16 供 Jabel 编译，产物为 Java 8 字节码。Windows 验证使用了 [Azul JDK 8u512](https://cdn.azul.com/zulu/bin/zulu8.98.0.111-ca-jdk8.0.512-win_x64.zip)、[Azul JDK 16.0.2](https://cdn.azul.com/zulu/bin/zulu16.32.15-ca-jdk16.0.2-win_x64.zip) 和 [Azul JDK 17](https://www.azul.com/downloads/?version=java-17-lts&os=windows&architecture=x86-64-bit&package=jdk)。

```powershell
python -B dev/legacy/build.py
```

命令验证补充 Maven 依赖的哈希，准备 Mojang 和 Forge 开发资源，并调用上游 Gradle Wrapper。下载和工作目录默认都位于本检出的 `.legacy-dev`。首次成功后可用 `python -B dev/legacy/build.py --offline build` 重建。生产 JAR 位于 `.legacy-dev/baseline/build/libs/gtsteam-1.9.0.jar`。本版的 Gradle 与文件名标记为 1.9.0，原作者的 `@Mod` 在游戏中报告 0.0.1-beta。

如需复现最新上游的编译情况，执行 `python -B dev/legacy/build.py --current compileJava`，它编译主检出的实际代码。后续上游修复或更换依赖后也可用 `--current build` 验证。环境工具单独保存在 fork 分支。

## 独立服务端启动验证

选择专用于测试、已由服主接受 Minecraft EULA 的目录，首次使用可选仅含已接受的 `eula.txt` 的目录。脚本读取该文件。每一次运行都会创建新的本地世界，监听回环地址和临时端口。将命令末尾的路径换成自己的测试服目录。

```powershell
python -B dev/legacy/verify.py --server-dir 'D:/Minecraft-Test/gtsteam'
```

验证工具从官方安装器准备 Forge 2860 及其库，按哈希取五个辅助模组（CodeChickenLib、ModularUI、MixinBooter、ConfigAnytime、The One Probe）。编译用的 GregTech JAR 混用了 MCP 和 SRG 名称。独立服务端启动前按 stable_39 生成单独的运行 JAR，校验固定输出的 SHA-256。这一步只转换依赖的符号名及对应转发方法。运行 JAR、Minecraft 文件和玩家存档均不随仓库分发。

服务端到达 `Done` 后，脚本执行保存和正常关服，检查 FML 已加载、主世界已卸载、全新 `level.dat` 记录了 `gregtech` 和 `gtsteam`。每次结果在 `.legacy-dev/checks/<时间>/verified.json`，同目录的 `console.log` 可用于诊断。此项验收覆盖启动与注册；机器加工、客户端画面和整包兼容性各需另外验证。

本地可用 `.legacy-dev/settings.json` 的 `server_dir` 保存测试服路径，之后直接运行 `python -B dev/legacy/verify.py`。构建默认使用项目内的 Gradle 缓存；需复用自己的缓存时可设置 `GTSTEAM_GRADLE_CACHE`。
