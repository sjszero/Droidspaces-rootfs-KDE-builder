[文档目录](README.md) · [项目主页](../../README.md)

# ArmadaOS 容器维护

ArmadaOS 的日常维护在云端构建产物导入后的 Droidspaces 容器内进行，构建入口为 `~/Droidspaces-rootfs-KDE-builder/ArmadaOS.Dockerfile`。修改运行环境后，应把需要保留的依赖和配置同步到这份仓库，避免下次重建丢失。

## 工作方式

- 使用现有的容器终端会话；执行前核对用户名、主机名与仓库状态。
- 修改前检查 `git status` 和相关脚本。迁移仓库后先修复所有权，再正常使用 Git。
- 查看用户目录时使用 `getent passwd USER`。Armada 的 `/var/home` 和 `/home` 可能指向同一目录，不能仅根据路径字符串判断数据是否搬迁。
- 普通环境检查只读取状态和日志；会话切换、图形测试及服务重启应单独执行。
- 修改构建脚本后记录验证范围。现有镜像的测试结果不能代替修改后完整镜像的构建结果。

## 2026-10-27 环境基线

以下为该日导入镜像的实测状态，后续维护时应重新检查：

| 项目 | 状态 |
| --- | --- |
| 系统与架构 | Armada `20261026.3446cca`，Fedora 44 系，`aarch64` |
| 维护账号 | `Gold`，UID/GID `1001:1001`，passwd 家目录 `/var/home/Gold` |
| 上游游戏账号 | `armada`，UID/GID `1000:1000` |
| 仓库 | `main`，基线提交 `7468e90`；origin 为 `sjszero/Droidspaces-rootfs-KDE-builder` |
| 仓库归属 | 迁移后的工作副本已改为 Gold 所有，Git 可正常访问 |
| 系统状态 | 系统和 Gold 用户实例均无 failed unit |
| 运行中服务 | SDDM、`plugin_loader.service`、SSH、Gold 的 `armada-container-session-manager.service` |
| gamescope | `terra-gamescope-3.16.31^1-1.fc44.armada.anland.aarch64`，`--help` 包含 `anland` 后端 |
| Anland 源码 | 镜像内 `/usr/local/src/anland` 提交 `22e063c` |
| 游戏会话后端配置 | `BACKEND=anland`，`ANLAND_SOCKET=/run/display.sock` |
| 当前 SDDM 登录目标 | `armada-plasma.desktop`；检查时 gamescope 用户服务未运行，未验证图形显示 |

`/etc/droidspaces-desktop.conf` 在该镜像中不存在。ArmadaOS 使用自己的 SDDM、gamescope 与会话管理路径；通用 TUI 对此镜像的组件识别仍需单独核对，不能直接套用其他 Fedora 模板的桌面启动服务。

## 开发与测试依赖

本次在运行容器中补装了 `ripgrep`、`ShellCheck` 和 `zip`。对应的构建配置为：

- `ENABLE_kfgj_ARG=true`：在原有编译器、CMake、Python 开发工具之外，安装 `ripgrep` 和 `ShellCheck`。
- `ENABLE_zip_ARG=true`：安装压缩工具，其中已经包含 `zip`。

运行回归测试需要 Python 3、Bash、`zip`、`split` 和 7-Zip。权限切换测试需要 root；普通用户没有免密 sudo 时会跳过相关用例。可在仓库根目录运行：

```bash
sudo env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
shellcheck scripts/armada/as-user.sh
bash -n scripts/armada/as-user.sh
```

实测结果：23 项测试中 22 项通过；唯一跳过项为需要显式设置 `RUN_LARGE_ZIP_TESTS=1` 的 4,936,509,568 字节 ZIP64 回归用例。

另外，使用 `capsh --drop=cap_sys_resource` 在子进程中复现了 PAM 会话失败。相同条件下，仓库的 `as-user` 包装器成功以 Gold 身份执行命令、传递环境变量，并得到 soft/hard `nofile=524288/524288`。该检查不改变容器主会话的 capability。

## Steam 大屏幕自启动修复（同日）

开机日志确认 `container-boot-mode` 已选择 `gamescope-session-steam.desktop`，SDDM 也确实启动了 gamescope。失败发生在图形初始化：镜像只设置了 KGSL 环境变量，没有实际调用共享 Mesa 安装器；Fedora 自带 Vulkan 驱动仅枚举出 llvmpipe，gamescope 随后在 `vkAllocateMemory` 失败处断言退出。短会话重试触发了上游恢复逻辑，最终切换到 Plasma。

修复采用其他容器共用的 `mesa-for-android-container` 驱动：

- `install-mesa`（源自 `Gold-bug-tui` 发布包；仓库内的 `scripts/tui/` 旧副本已删除）将 `ID=armada` 按 `VERSION_ID` 映射到相应 Fedora 目标，不修改系统的 `/etc/os-release`。
- `ArmadaOS.Dockerfile` 在最后的软件包事务之后、删除安装器之前，按 `ENABLE_mesa_ARG` 调用共享安装器；驱动随后使用相同的 DNF 锁定机制。
- 运行容器从同一分发 Release 的 CNB 镜像安装了 `mesa-for-android-container_26.3.0-devel-20260824_fedora_44_arm64.tar.gz` 与媒体解码驱动，下载校验沿用共享安装器。
- Gold 的 Steam 路径指向 armada 的预装数据，原目录仍归 UID 1000 所有。构建脚本现在将共享的 `.local/share/Steam` 和 `.steam` 实体目录归给所选图形用户，使 Steam 能写入和更新；此共享客户端由该用户维护。运行容器已应用相同修复，并将旧归属快照保存到 `~/.cache/armada-driver-maintenance/steam-ownership.jsonl`。

运行验证中，`vulkaninfo --summary` 识别到 Turnip Adreno 750，gamescope 日志确认选择了该 GPU。Steam 已完成首次客户端更新。更新期间还发现两个独立问题：

- 启动画面进度文件由上游硬编码的 `armada` 用户维护，Gold 无法写入。`scripts/armada/configure/configure-armada-splash.py` 现在将状态写入脚本和 `/etc/tmpfiles.d/armada-run.conf` 的 splash 目录归属设为所选用户，同时保留 root 所有的 `/run/armada` 和其他规则。运行容器已应用相同修复。
- 更新后的 ARM Steam 在原生 KGSL GL 路径中出现 DRI3/GBM dma-buf 导出失败，`steamwebhelper` 的 `SIGTRAP` 和 Steam 主进程退出码 1 已由进程跟踪确认。单独关闭 CEF GPU 加速以及禁用共享纹理均未解决。对照镜像内 Anland 参考启动脚本，游戏会话改用同一 Mesa 驱动包中的 Zink/Turnip，并只为 Steam 客户端命令预加载 `libXrandr.so.2`，解决 `XRRGetOutputInfo` 符号查找问题；无需关闭 GPU 加速。`scripts/armada/anland/armada-steam-anland.sh` 只对 Anland 后端生效，并保留显式指定的 Vulkan ICD 和现有预加载库。

正式脚本已安装到运行容器，清除临时跟踪覆盖及无效测试参数后重新启动了游戏会话。Steam 使用 `-gamepadui -steamos3 -steampal -steamdeck`，大屏幕登录页已完成加载，读取到二维码登录与账号密码表单；gamescope 焦点为 Steam AppID `769`，实际 X11 窗口截图包含渲染内容。诊断证据和截图保存在 `~/.cache/armada-driver-maintenance/`。该验证未重启容器，冷启动和重建镜像仍需单独验证。

本轮完整回归共 37 项：36 项通过，1 项大于 4 GiB 的 ZIP64 测试按默认条件跳过。新增覆盖包括 ArmadaOS/Fedora 43、44 驱动目标一致性、媒体解码目录、未知版本拒绝、Debian 独立目标、splash 配置幂等性及失败保护、Anland Steam 环境与其他后端隔离。ShellCheck、Shell 语法和 `git diff --check` 通过。

## Steam 画面定格修复（同日续）

上一轮的 Zink 修复让 Steam 大屏幕登录页成功渲染，但闲置约 8 分钟后画面再次定格：CEF 的 DevTools 目标仍可读取，DOM 文本完整，而 X11 焦点窗口与 CEF 截图同时退化为纯黑（`getextrema` 全 0）。

`cef_log.txt` 给出链路：CEF 的 GPU 进程反复 `exit_code=5`（SIGTRAP）后不再重生，`pgrep -f 'steamwebhelper.*--type=gpu'` 为 0，两个渲染进程各自占用约 90% CPU 空转（`eu-stack` 显示 `__lll_lock_wake` / Mesa `util_queue_thread_func`），页面日志随之静默。

根因与 Zink 无关：`/proc/<renderer>/maps` 显示 `steamwebhelper` 加载的是 Steam 自带的 `steamrtarm64/libEGL.so`、`libGLESv2.so`（ANGLE），CEF 不会使用系统 Mesa，因此 `MESA_LOADER_DRIVER_OVERRIDE=zink` 从未作用到 UI 的 GPU 进程，ANGLE 仍在原生 KGSL 上触发崩溃。镜像内 `producers/gamescope/ArmadaOS_v5/startup.sh` 中已标注为已验证的 KGSL/ANGLE 变通方案此前没有生效。

修复在 `scripts/armada/anland/armada-steam-anland.sh` 中追加 ANGLE 覆盖，并与 XRandR 预加载一样只作用于 Steam 客户端命令，不改动 gamescope：

```bash
angle_features=${ANGLE_FEATURE_OVERRIDES_ENABLED:-}
case :${angle_features}: in
*:disableTimestampQueries:*) ;;
*) angle_features="${angle_features:+${angle_features}:}disableTimestampQueries" ;;
esac
CLIENTCMD="env LD_PRELOAD=libXrandr.so.2${LD_PRELOAD:+:${LD_PRELOAD}} ANGLE_FEATURE_OVERRIDES_ENABLED=${angle_features} ${CLIENTCMD}"
```

保留用户已设置的其他 ANGLE 特性，并保证重复 source 时不产生重复项。运行容器按同一路径 `/usr/libexec/armada/steam-anland-env` 部署后重启会话验证：全部 `steamwebhelper` 进程均带 `ANGLE_FEATURE_OVERRIDES_ENABLED=disableTimestampQueries`，GPU 进程崩溃计数在重启前为 12、约 3 分钟内无新增，大屏幕截图由纯黑恢复为 18,257 种颜色、随后持续刷新到 26,413 种颜色并显示 `MENU`/`SELECT`/`BACK` 底栏。

本轮回归共 40 项：37 项通过，3 项按条件跳过。新增覆盖为 ANGLE 覆盖存在性、既有特性保留和幂等性。仍未执行冷启动验证与完整镜像重建。

## Steam 大屏幕居中偏移修复（同日续）

截图确认右侧多选弹窗的偏移来自 gamescope 输出几何错误，而不是 Steam 面板布局：Android 当前横屏逻辑画布为 `2480x1116`，但 Anland gamescope 未收到 `SCREEN_WIDTH`/`SCREEN_HEIGHT`，Xwayland 因此使用默认 `1280x720` 的 16:9 画布。Steam 的居中计算基于这个错误画布，显示到实际面板后就表现为向右偏移。

`scripts/armada/anland/armada-steam-anland.sh` 现在在 Anland 后端默认导出 `SCREEN_WIDTH=2480`、`SCREEN_HEIGHT=1116`，同时允许外部环境变量覆盖，非 Anland 后端保持不变。运行容器已同步部署；重启 `gamescope-session-plus@steam.service` 后实测命令行包含 `-W 2480 -H 1116`，Xwayland 报告 `current 2480 x 1116`，输出为 `gamescope connected 2480x1116+0+0`，Steam 与 `steamwebhelper` 进程均保持运行。这确认 Steam 现在使用完整面板几何。

本轮新增 2 项自动化测试；针对性测试 10 项通过，完整回归 71 项通过、1 项按条件跳过，Shell 语法和 `git diff --check` 通过。Android 截图工具未能从当前帧提取文字，因此弹窗的最终视觉位置仍需用户在设备上重新打开同一多选弹窗确认。

## 登录横幅中的 bluetooth.service 失败（同日续）

每次打开交互式 shell 都会打印：

```
[systemd]
Failed Units: 1
  bluetooth.service
```

横幅由上游 Armada 的 `/etc/profile.d/console-login-helper-messages-profile.sh` 提供，它对 `systemctl list-units --state=failed` 的每一项直接列名，因此只有清掉失败 unit 才会消失。

根因是容器没有蓝牙硬件：

- bluetooth.service 的 ConditionPathIsDirectory=/sys/class/bluetooth 通过（目录存在但为空），unit 因此照常启动。
- 容器内 /sys/class/bluetooth 无任何适配器，/dev/rfkill 也不存在。
- bluetoothd 于是报 src/adapter.c:adapter_init() Failed to access management interface，Adapter handling initialization failed，以 status=1/FAILURE 退出。

蓝牙在这种环境下不可能工作，属于第 3 节「假设真实硬件的服务」同一类，因此把 bluetooth.service 加入 ArmadaOS.Dockerfile 的 mask 列表，沿用既有的 ln -sf /dev/null 机制，而不是新增单独处理。

运行容器已就地创建同一 mask 链接，systemctl is-enabled bluetooth.service 返回 masked，重启后不会再启动。当次会话中的历史失败记录需要 polkit 认证的 reset-failed 才能清除，因此下次开机后横幅才彻底消失；这属于运行时残留，不影响镜像行为。

本轮回归共 43 项：40 项通过，3 项按条件跳过。新增覆盖为 mask 列表包含 bluetooth.service、沿用同一 mask 机制，以及 sddm/seatd/armada-control 等会话与电源 unit 不被误 mask。

## 桌面模式缺 Anland KWin（同日续）

切换到桌面模式后，SDDM 反复以 `Session crashed (exit code 1)` 重试并回退到游戏模式。直接运行 KWin 得到真实原因：

```
$ kwin_wayland --xwayland --socket test
kwin_core: Failed to open drm node : 没有那个文件或目录
kwin_vulkan: Device Turnip Adreno (TM) 750 misses required Vulkan extensions
kwin_vulkan: VK_EXT_physical_device_drm
kwin_wayland_drm: No suitable DRM devices have been found
```

KWin 本体装了（`kwin-6.7.5-1.fc44.armada`），但它是普通 Fedora 构建，只有 DRM 后端。容器只暴露了渲染节点 `/dev/dri/renderD128`，没有 KMS 主节点 `card0`，DRM 后端因此找不到可用输出设备。缺失的是 Anland 后端：`kwin_wayland --help` 中原本没有 `--anland`。

有两个构建缺口使桌面模式无法自行修好：

1. `ArmadaOS.Dockerfile` 从未 `COPY scripts/tui/install-anland-kde.sh`，而 `install-anland-desktop` 的 `kde` 分支正需要它，因此 `ENABLE_ANLAND_OVERLAY=true` 也无法装出 Anland KWin。
2. `install-anland-kde.sh` 的 `detect_target()` 只匹配 `fedora:44*`，ArmadaOS 的 `ID=armada` 会被直接判为不支持。

修复沿用共享安装器的既有模式：

- `detect_target()` 按 `install-mesa.sh` 的做法把 `ID=armada` 归一化为 `fedora`，仍用 `VERSION_ID` 选择版本化归档；同时把 os-release 路径改为可用 `ANLAND_KDE_OS_RELEASE` 覆盖，便于测试。
- Dockerfile 补上 `install-anland-kde.sh` 的 COPY 与 `chmod +x`。
- 第 10 节补充说明：`terra-gamescope` 不覆盖 KWin，桌面模式必须 `ENABLE_ANLAND_OVERLAY=true` 且 `DESKTOP=kde`。

运行容器已用官方归档 `anland-kde-fedora44-kwin-6.7.5-aarch64.tar.gz`（Goldzxcbug/droidspaces-package 的 `anland-kde-packages`）完成安装，`kwin`/`kwin-libs`/`kwin-common`/`xorg-x11-server-Xwayland` 均为 `6.7.5-1.anland.fc44`，`--anland` 选项已出现，`kwin_backend_anland` 能加载。安装器同时把四个包写入 DNF exclude，避免后续更新覆盖。

实测时 `/run/display.sock` 是失效的残留 socket（连接报「没有那个设备或地址」），显示 daemon 与 consumer 都未运行，因此 Anland 后端报 `consumer disconnected, entering fallback`。这属于运行环境的显示链路状态，不改变 KWin 自身能力结论；桌面模式的完整显示验证仍待显示 daemon/consumer 在线时进行。

本轮回归共 46 项：43 项通过，3 项按条件跳过。新增覆盖为 Armada→Fedora 44 KWin 归档映射、原生 Fedora 映射不变，以及不支持的 Armada 版本被拒绝。

## 桌面模式最终打通：会话脚本缺 producer 环境与会话总线

装好 Anland KWin 后桌面仍然打不开，最终定位在 armada 自己的会话脚本上。`/usr/libexec/armada/armada-plasma-session` 在 `standalone` 分支的结尾是：

```bash
export DESKTOP_SESSION=plasma
exec "${ARMADA_STARTPLASMA:-/usr/bin/startplasma-wayland}"
```

这是真机上的写法：桌面由正在运行的 Game Mode 交接而来，显示栈已经就绪。容器里走 Anland 时缺两样东西，缺任一样 KWin 都会在毫秒级退出（`status=0`，日志里只有 `startplasma-wayland: Shutting down...`）：

1. **producer 环境**。`kwin_wayland` 是顶层合成器，通过内建 `anland` 后端直连显示 daemon，靠 `ANLAND`/`ANLAND_SOCKET`/`ANLAND_DRM_DEVICE`/`ANLAND_SKIP_IMPLICIT_SYNC_WAIT` 加 KGSL Mesa 选择来决定后端和 GPU。没有这些变量它会退回 DRM 后端，在容器里找不到 KMS 设备后退出。
2. **会话总线**。SDDM 启动 Wayland 会话时不会建 session bus，`startplasma-wayland` 在 dbus-daemon 缺席时直接关停。

一个关键陷阱：这些变量**不能**从 `sddm.service` 的 drop-in 注入。`sddm-helper` 会用 PAM 加自己的白名单重建会话环境，实测 `systemctl show sddm -p Environment` 明明列着 `ANLAND=1`，会话进程里却是空值（`set -x` trace 显示走了 `[[ 0 == 1 ]]` 的未命中分支）。所以修复必须落在会话脚本自身。

修复方式（`scripts/armada/anland/patch-armada-plasma-session.py` + Dockerfile 第 7i 节）：

- 脚本自己检测 `/run/display.sock`，命中就导出全套 Anland 环境，并改用 `exec dbus-run-session startplasma-wayland`；没命中则保持上游原样的裸 `exec`，非 Anland 容器行为不变。
- 补丁是精确匹配的：上游改了这段就构建失败，而不是静默跳过产出一个没有 Anland 后端的桌面。重复执行会识别为已打过补丁，保持幂等。

同轮还修了两个直接影响桌面可用性的问题：

- **进桌面要密码**：自动登录没有密码，`pam_kwallet5` 拿不到 wallet key（日志 `pam_kwallet5: open_session called without kwallet5_key`），KWallet 于是在每次登录弹出「首次使用」设置向导。容器内没有需要保护的密钥库，因此在 `/etc/xdg/kwalletrc` 与构建用户的 `~/.config/kwalletrc` 里写入 `Enabled=false` / `First Time=false`。
- **桌面没有「切换到大屏幕模式」图标**：`/usr/share/applications/armada-return-to-gamemode.desktop` 存在，但只有 armada 自己的 `~/Desktop` 有一份，而 `~`（构建用户）的桌面是空的；Plasma 桌面 applet 渲染的是 `~/Desktop` 目录内容，所以看不到入口。现在构建时把 `armada-return-to-gamemode` 与 `armada-anland-game-mode` 两个启动器装进 `~/.config` 同级的主目录桌面。

实测（运行容器）：`systemctl start sddm` 后 `dbus-run-session` → `startplasma-wayland` → `kwin_wayland` → `kded6` → `plasmashell` 全部起来，`wayland-0` 建立，`NRestarts=0`；经 `container-request desktop` 重启会话后依然能完整拉起。本轮新增回归 10 项（补丁正常路径、幂等、上游变更失败、缺参用法错误、非 Anland 回落、shell 语法，以及 Dockerfile 的会话补丁、钱包禁用、桌面启动器三处断言），全套 56 项测试通过、1 项按条件跳过。

仍待确认：显示端 `com.anland.consumer` 当前处于断开状态，`kwin_backend_anland` 报 `consumer disconnected, entering fallback`，因此画面输出尚未验证；这属于 Android 侧显示链路，不是容器内脚本问题。

## 桌面图标、关机授权与模式切换耗时

### 桌面图标

armada 只在自己的账号桌面上放了游戏模式入口，构建用户的 `~/Desktop` 是空的，而 Plasma 桌面 applet 渲染的正是该目录，于是面板里能看到、桌面上却点不到。现在构建时把 `切换到大屏幕模式`（`armada-return-to-gamemode`）和 `关闭容器`（`armada-container-poweroff`）两个启动器装进桌面。

`armada-anland-game-mode.desktop` 不再放到桌面并主动删除：它的 `Exec` 是 `/usr/bin/armada-anland-game-mode`，直接 `exec /usr/libexec/gamescope-anland/startup.sh`，在有会话时启动一个嵌套 gamescope，实际什么都不会发生。真正做完整会话交接的是走 `container-request` 的 `切换到大屏幕模式`。

### KDE 和 Steam 的关机不关容器

两边的电源按钮都经系统总线调 `org.freedesktop.login1.power-off`，默认策略是 `auth_admin_keep`。容器会话里没有 polkit 认证代理，所以请求要么被拒、要么一直等密码。实测以普通用户调用 `CanPowerOff` 返回 `challenge`。

新增 `scripts/etc/polkit/49-armada-container-power.rules` 放行 `power-off`/`reboot`/`suspend`/`hibernate` 及其 `-multiple-sessions`、`-ignore-inhibit` 变体。规则**不能**用 `subject.active` 作为条件：容器里 `pam_systemd` 注册会话就失败（`io.systemd.Login.CreateSession` 返回 `InvalidParameter`，因为没有 VT），`loginctl list-sessions` 看不到桌面用户的会话，任何 subject 都会被判为 inactive。改用 `wheel` 组成员作为条件，范围不超过容器本身。生效后 `CanPowerOff`/`CanReboot` 均返回 `yes`。

`hibernate` 保留在允许列表里但没有实际意义：容器内 `CanSuspend` 返回 `EROFS`（只读文件系统），系统本身也不支持挂起。

### 顺带修掉的条件判断错误

`armada-container-poweroff.service`、`armada-container-reboot.service`、`armada-container-session@.service` 原本用 `ConditionVirtualization=container`。systemd 把 Droidspaces 容器识别为 `container-other`（`/run/systemd/container` 里的 `droidspaces` 不是它认识的已知容器管理器），于是 `systemctl show <unit> -p ConditionResult` 一直显示 `no`，单元看起来像是被跳过。改用 `ConditionPathExists=/run/systemd/container`，与脚本里既有的判断保持一致。

需要注意 `ConditionResult` 会保留上一次执行的结果，oneshot 单元跑完后也不会刷新，所以判断是否被跳过要看 `journalctl` 里有没有实际执行记录，不能只看这个字段。

### 模式切换慢

根因是 SDDM 停止超时。`98-armada-container-ux.conf` 里 `TimeoutStopSec=15`，而 SDDM 收到 SIGTERM 后并不退出：它把信号转给会话，然后等会话消失，容器里没有 VT 可以完成注销，于是每次都要等满整个超时。实测 `container-action` 日志里 `Selected` 到下一步 `RUN ... stop` 之间正好卡 15.1 秒（`21:29:21.007` → `21:29:36.123`）。

会话拆除本来就由 `container-action` 自己做（它随后会 stop `graphical-session.target` 和 plasma/gamescope 的单元），SDDM 不需要再等。改为 `TimeoutStopSec=3` + `KillMode=control-group` + `SendSIGKILL=yes`：

| 路径 | 改动前 | 改动后 |
|---|---|---|
| `systemctl stop sddm` | 15.1 s | 3.4 s |
| 切到桌面 | ~15 s | **0.6–0.7 s** |
| 切到大屏幕 | ~24 s | ~10 s |

切到大屏幕剩余的约 10 秒是 gamescope 自身的启动开销（headless backend + 两个 Xwayland 实例），不属于会话切换逻辑。

本轮回归 65 项通过、1 项按条件跳过。新增覆盖桌面图标安置与游戏模式图标移除、SDDM 停止超时、unit 条件写法、polkit 规则内容（动作覆盖、变体覆盖、不使用 `subject.active`、只处理会话动作）。

## Protontricks 与残留启动器

### 游戏模式启动器没删干净

只从 `~/Desktop` 删掉是不够的：`/usr/share/applications/armada-anland-game-mode.desktop` 仍然存在，它属于 `terra-gamescope-anland-session` 包。直接 `rm` 会被下一次包更新还原，而且会留下「rpm 数据库记录的文件不存在」的不一致状态。

改用 freedesktop 的隐藏机制：在 `/usr/local/share/applications/` 放一个**同名**文件并写 `Hidden=true`。按文件名做覆盖，`/usr/local/share` 在默认 `XDG_DATA_DIRS` 中排在 `/usr/share` 之前，因此菜单读到的是隐藏版本，原文件原样保留。实测 `Hidden=true` 生效，`Hidden=false` 的原件不再被采用。

### Protontricks 找不到 Proton：这是 Steam 侧的兼容性设置

装了游戏之后 `protontricks -l` 能列出（`Stardew Valley (413150)`），但真正执行命令失败：

```
protontricks (ERROR): Active compatibility tool was found, but it's not a Proton
installation supported by Protontricks.
Proton installation could not be found!
```

`--verbose` 揭示了原因：

```
User has configured app Proton version (CompatToolMapping): steamlinuxruntime_steamrt4-arm64
User has configured default Proton version (CompatToolMapping): proton-cachyos-11.0-arm64
Found active compatibility tool: Steam Linux Runtime 4.0 - Arm64
```

Armada 是 ARM64，Steam 给这个游戏的按应用配置写的是 **arm64 Steam Linux Runtime**（Proton 运行在它里面），而 Protontricks 的 `find_proton_app()` 只接受 `is_proton` 为真的工具（判定条件是安装目录里存在名为 `proton` 的文件）。Runtime 目录没有这个文件，于是判为「不是受支持的 Proton 安装」。

这是 **Steam 自己的兼容性设置写错了**，不属于容器缺陷。修法是在 Steam 里给该游戏强制指定 Proton（游戏属性 → 兼容性 → 强制使用特定 Steam Play 兼容工具），`config.vdf` 里对应条目的 `name` 就会从 `steamlinuxruntime_steamrt4-arm64` 变成 Proton 的名字，Protontricks 随即能正常解析。

镜像**不**为此加 `PROTON_VERSION` 包装。那样做有两个问题：一是把 Proton 版本固定死，用户换不了别的 Proton；二是掩盖了真正的原因（Steam 侧的映射），使问题在别的游戏上重复出现。`protontricks` / `protontricks-launch` 保持 RPM 原样，`/usr/local/bin` 下没有同名文件。
本轮回归 69 项通过、1 项按条件跳过。新增覆盖启动器隐藏覆盖层（同名前缀、落点目录、不删包内文件），以及「镜像不携带 Protontricks 包装」这一约束。

## 2026-10-29 重新导入镜像后：桌面模式再次黑屏

本轮镜像是重新导入的（Armada `20261027.ebe101d`），容器于 16:17 重启。切换桌面模式后黑屏，`/var/lib/anland-kde/` 不存在，说明 **Anland KWin 从未在本次镜像里安装过**。

与上文「桌面模式缺 Anland KWin」一节的关系需要说明：那一节记录的修复（`detect_target()` 归一化、Dockerfile 补 COPY）确实在仓库里生效了 —— `install-anland-kde.sh` 现在能识别 `ID=armada` → `fedora:44` 并选到 `anland-kde-fedora44-kwin-6.7.5-aarch64.tar.gz`。但**Dockerfile 只 COPY 脚本、从未执行它**，且 COPY 上方的注释明确写着桌面安装器「meaningless here because the desktop already comes from the armada image」。对其它安装器成立，对这一个不成立：armada 基础镜像自带的 KWin 没有 Anland 后端。因此新镜像里依旧是发行版 KWin。

真实症状比上文记录的更隐蔽：SDDM 没有报 `Session crashed`，而是**静默崩溃循环**。

```
kwin_wayland[19918]: No backend specified, automatically choosing drm
kwin_wayland[19918]: Failed to open drm device /dev/dri/card0
kwin_wayland[19918]: No suitable DRM devices have been found

16:39:07 armada-plasma-session: starting surface=standalone shell=desktop pid=18493
16:39:12 armada-plasma-session: starting surface=standalone shell=desktop pid=18673
16:39:17 armada-plasma-session: starting surface=standalone shell=desktop pid=18870
```

每 5 秒一轮，用户看到的就是「切过去什么都没有」。环境变量 `ANLAND=1`/`ANLAND_SOCKET` 都已正确传给 KWin（`/proc/<pid>/environ` 实测），但那版 KWin 没有可用的 Anland 后端。`org.kde.kwin.waylandbackends` 插件目录在全盘都不存在 —— 后端是编进二进制里的，找插件文件会得出错误结论。

安装时还撞到一个此前未记录的 dnf 冲突：`xorg-x11-server-Xwayland-devel` 按精确版本要求发行版 Xwayland，而归档要把它降级为 `24.1.14-1.anland.fc44`，事务直接失败。该包没有任何包依赖（`rpm -q --whatrequires` 为空），只带头文件，移除后 Xwayland 本体保留。

本轮修复：

- 运行容器：`systemctl stop sddm` → `dnf remove xorg-x11-server-Xwayland-devel --setopt=clean_requirements_on_remove=False` → `install-anland-kde -1` → 校验 → `systemctl start sddm`。
- 仓库：`ArmadaOS.Dockerfile` 在 `DISPLAY_BACKEND=anland-wayland` 分支里实际执行安装（含上述 devel 冲突处理），并修正了那段过时注释。
- 仓库：新增 `scripts/armada/anland/verify-anland-kwin.py`，构建期断言所有 KWin 包为 `anland` 构建且二进制导出 `AnlandBackend`，不满足就让构建失败。

实测（运行容器）：`kwin`/`kwin-common`/`kwin-libs` 均为 `6.7.5-1.anland.fc44`，`xorg-x11-server-Xwayland` 为 `24.1.14-1.anland.fc44`，`strings /usr/bin/kwin_wayland | grep AnlandBackend` 命中。`systemctl start sddm` 后 KWin PID 稳定在 27892（连续 9 秒不变），`plasmashell`、`kioworker` 均在运行，画面恢复。日志出现 `consumer disconnected, entering fallback`，说明 Anland 后端已接管。

期间还观察到一段 `Rendering a layer failed!` / `Failed to find a working output layer configuration!` 的密集重试，随后自行消失、画面正常。**该现象的确切成因未定位**，只能确认它发生在「后端已选对、consumer 未连上」阶段，不是后端选择问题。

仍未验证：

- 镜像未重建。上述 Dockerfile 改动只经过 `bash -n`、`shellcheck`、`git diff --check` 和抽取块语法校验，没有跑过真实构建。
- 未提交 git。`ArmadaOS.Dockerfile` 为 modified，`scripts/armada/anland/verify-anland-kwin.py` 等脚本为新增。
- 冷启动桌面模式未验证。
- `Rendering a layer failed!` 未复现定位。

同时确认了另外两件与本文档既有记录不符的事实，后续复核请注意：

1. `/run/display.sock` 不是「失效的残留 socket」，而是 Android 侧的 bind mount（`/dev/block/dm-51[/local/Droidspaces/Net/anland-a4b95...sock]`），宿主侧应用为 `com.anland.consumer`，本轮它在运行。容器内 `ss -xl` 看不到监听者属正常现象。
2. 会话切换链路双向可用：D-Bus `SwitchToGameMode` → `mode=gamemode` → gamescope 起来；`SwitchToDesktopMode` → `mode=desktop` → kwin 起来。切换逻辑本身没有问题，黑屏在于桌面会话自身起不来。

## 后续核对项

- 完整镜像重建后验证可选工具是否保留；本次已在运行容器安装共享 GPU 驱动并验证 gamescope/Steam 进程，尚未完整重建镜像。
- 核对通用 TUI 对 ArmadaOS 的发行版、桌面和组件识别，确认其更新入口适配 Armada 自带会话栈。
- 单独安排 Steam、Plasma 和 Anland consumer 的图形验证，并记录实际会话与日志。

## ArmadaOS 构建：从 KDE 任务栏移除 Bazaar（2026-10-30）

Armada 基础镜像会从两个配置入口把 Bazaar 固定到 Plasma 任务栏：首次初始化脚本 `armada-pins.js` 的 `icontasks.launchers` 默认列表，以及 `kicker-extra-favoritesrc` 的 `Prepend` 收藏列表。只删桌面文件或 Flatpak 包不够，因为 pin 配置仍会保留失效图标。

仓库新增 `scripts/armada/configure/patch-armada-remove-bazaar-pin.py`，在 Dockerfile 构建期只移除精确 ID `io.github.kolunmi.Bazaar.desktop`，其余启动器顺序与配置不变。脚本会先同时校验两个文件的锚点，再写入；重复执行通过 marker 幂等；上游结构变化或目标项数量不符时构建失败，避免半改或静默漏改。Dockerfile 随后对两处文件做 `grep` 断言，并在成功后移除临时脚本。

验证：独立副本首次运行和第二次运行均通过；目标 ID 在两个配置副本中都不存在；人为移除预期锚点的反例返回非零，且另一文件未被部分改写。Python 编译、Dockerfile 该 RUN 块 `bash -n`、`git diff --check` 通过。

运行容器已同步处理：从 Gold 的 `plasma-org.kde.plasma.desktop-appletsrc`、`kactivitymanagerd-statsrc`，以及系统默认的 `armada-pins.js`、`kicker-extra-favoritesrc` 中删除精确的 `io.github.kolunmi.Bazaar.desktop`。Firefox、Steam、Konsole、Dolphin 启动器保留；修改后 `plasmashell` PID 仍为 `278379`，没有重启图形会话。

未验证：未重建镜像（用户要求不要本地编译容器）；当前运行中的 Plasma 是否立即刷新已加载的任务栏内存状态尚未通过重启验证，但配置文件和默认 pin 均已无 Bazaar。下一份镜像构建后仍需在新用户会话确认任务栏无 Bazaar 图标。未提交或推送 Git。

## ArmadaOS 容器：强制移除并阻止 xdg-desktop-portal（2026-10-30）

用户报告其特殊 Droidspaces/ArmadaOS 环境可能在安装 `xdg-desktop-portal` 后被 Android 杀死 `plasmashell`。这是外部反馈，本容器此前未复现；按风险规避处理，不宣称已证实因果。

当前容器原先安装了 `xdg-desktop-portal`、`xdg-desktop-portal-gtk`、`xdg-desktop-portal-kde`。其中 `rpm -q --whatrequires` 显示 portal 被 GTK/KDE portal、Firefox、`plasma-workspace` 依赖。为严格遵守“只删除 portal 包”的要求，容器内使用 `rpm -e --nodeps` 逐个移除所有名称前缀为 `xdg-desktop-portal` 的 RPM，不运行 DNF erase，也不移除 Firefox、Plasma 或其他依赖方。移除后 RPM 查询确认该前缀无残留；systemd/图形会话没有重启。

容器内 `/etc/dnf/dnf.conf` 的 `excludepkgs` 与 `exclude` 均加入 `xdg-desktop-portal*`。仓库 `ArmadaOS.Dockerfile` 在早期构建阶段写入相同排除规则并清除基础镜像可能已有的匹配 RPM；末尾软件包事务之后再执行一次 `rpm -e --nodeps`，并断言无残留及两条 DNF 排除规则存在。这样既阻止后续 DNF 事务安装，又覆盖绕过 DNF 的基础镜像初始状态。

验证边界：当前容器已实测三个 portal RPM 被移除、DNF 两条排除规则存在；未安装/卸载其他软件包，未重启 plasmashell 或游戏会话。仓库只做静态检查，未重建镜像（用户明确禁止本地容器编译），未提交或推送 Git。尚未验证应用 portal API 的程序行为；移除 portal 可能使依赖文件/选择器 portal 的应用回退到非 portal 路径，这是此规避措施的已知功能代价。

## ArmadaOS 镜像构建：Gamescope 固定版本不一致（2026-10-30）

> 本节记录的 `3.17.0-ogc1` / `4246b87` / 32 补丁口径**已过时**：2026-11-20 上游切到
> armadaos-freedom 后，它的补丁集改为 40 个、对应基座 `3.16.31-ogc1`（`afd6eac`），见文末
> “gamescope 移植到 armadaos-freedom 的基座”一节。同类问题（pin 与补丁数契约不一致）已两次
> 发生，所以现在把 pin、补丁数、重基补丁都收在 anland 仓库里，配方只做校验。

新编译的 ArmadaOS 容器首次执行 `ArmadaOS.Dockerfile` 时，在 Gamescope 编译入口之前退出：

```text
git clone --branch 3.16.31-ogc1 ...
HEAD = afd6eac6e1b5045119831b63854bad68ec4fd92c
build.sh: Unexpected Gamescope revision
```

这是输入版本配置错误，不是 C++ 编译失败。Dockerfile pin 的 `3.16.31-ogc1` 与 `/usr/local/src/anland/producers/gamescope/ArmadaOS_v5/build.sh` 硬校验要求不一致。Anland 的 `gamescope.patch` 头和构建脚本都要求 `3.17.0-ogc1`，commit 为 `4246b87f49d6116d5f863131dcc401fc52840644`。

检查时还发现同一 Dockerfile 另一处版本契约也不一致：它固定 Armada commit `ec7eda6b0318d22a6021a5ca0016616f21323cfb`，只包含 27 个 Gamescope 补丁；Anland `build.sh` 要求 32 个。当前 Armada checkout `f0a50c0a178d71c0ea3d1a67e385dce0ef6c2158` 的补丁数实测为 32，与 Anland 脚本及 `gamescope.patch` 的当前基线一致。

仓库修复已落在 `ArmadaOS.Dockerfile`：统一为 Gamescope `3.17.0-ogc1` / `4246b87f...`、Armada `f0a50c0a...`；Dockerfile 的补丁数断言改为 32；镜像内 `anland-rebuild-gamescope` 默认 Gamescope tag 和 Armada commit 同步更新。没有放宽 Anland 构建脚本的版本/补丁断言，也没有修改旧容器运行中的图形服务。

静态验证：仓库初始工作区干净；配置修复后 `git diff --check` 通过。曾误启动一次本地 rootful Podman 构建验证，30 分钟后仍停在拉取 `ghcr.io/armada-os/armada:testing` 基础镜像（当时的上游；2026-11-20 起已改为 `armadaos-freedom`），未进入 Dockerfile 步骤；随后按用户要求立即中止，不再本地编译容器。rootless Podman 的 `newuidmap` 受限，默认 rootful 存储位于 F2FS 且不支持 overlay；没有形成可用的本地镜像。后续只在用户指定的新编译环境中验证。

未验证：Dockerfile 实际构建、Gamescope RPM 产出、导出 RootFS、导入后的桌面/游戏会话；未提交或推送 Git。
## ArmadaOS 镜像构建失败：portal 排除断言（2026-10-31）
新镜像构建到 `[customizer 90/92]` 时失败，退出码 1。失败指令就是 Dockerfile 末尾的 portal 断言块：
```text
#120 1.105 + test -z ''
#120 1.106 + grep -q '^excludepkgs='      -> 通过
#120 1.107 + grep -q '^exclude='          -> 失败，exit code 1
```

### 取证
`test -z` 通过说明 RPM 侧无 portal 残留；`^excludepkgs=` 通过说明 dnf.conf 里有一行以 `excludepkgs=` 开头；紧随其后的 `^exclude=` 失败。两条断言同时成立只有一种解释：`excludepkgs` 与 `exclude` 被写进了**同一行**，该行只能以其中一个键开头。

把 HEAD 版本的两段 portal 相关 `RUN` 块按 Docker 的续行规则拼回 shell 脚本，在真实 `libdnf5` RPM payload 提取的初始 `/etc/dnf/dnf.conf`（63 字节，仅注释 + `[main]`）上执行，得到：
```text
[main]
excludepkgs=xdg-desktop-portal*\nexclude=xdg-desktop-portal*\n,kwin*,xorg-x11-server-Xwayland*
```
即字面 `\n` 未转义，两行被拼接；随后 `install-anland-kde` 的 hold 逻辑又把 `,kwin*,xorg-x11-server-Xwayland*` 追加到这条坏行上。对该结果执行 CI 的两条断言：`excludepkgs_rc=0`、`exclude_rc=1`，与构建日志完全一致。

### 根因
`ArmadaOS.Dockerfile` 中两处用了 4 个反斜杠的 `\\n`，而 Docker 不处理行内反斜杠，shell 收到的是 `\n`：

1. `printf '%s=xdg-desktop-portal*\\n'` 输出字面 `\n`，`excludepkgs=` 和 `exclude=` 挤在同一行；
2. `rpm -qa --qf '%{NAME}\\n'` 让 rpm 收到 `\\n`，输出字面 `\n`，所有包名连成一行，`grep '^xdg-desktop-portal'` 的 `^` 锚定失效 —— 实测 `rpm -qa --qf '%{NAME}\\n' | grep -c '^libdnf5'` 返回 0，正确写法返回 4。这意味着 portal 的 `rpm -e` 循环**从未真正匹配到任何包**，即使断言偶然通过也不代表包被移除。

### 修复（仅 `ArmadaOS.Dockerfile`）
- 第 65 行 `printf` 的 `\\n` → `\n`（shell 层正确转义，输出真实换行）。
- 第 68、71、2093、2096 行 `rpm -qa --qf '%{NAME}\\n'` → `rpm -qa`（一行一个包名，彻底绕开 `--qf` 转义问题）。
- 未改断言、未放宽条件、未动 `install-mesa.sh` / `install-anland-kde.sh` / `systemd257.sh` 的 hold 逻辑。

### 验证
以 `libdnf5` RPM payload 提取的真实初始配置为起点，按构建顺序串行执行四个阶段：早期 Dockerfile 块 → `install-anland-kde.sh:write_dnf_config_with_managed_block` → `install-mesa.sh:write_dnf_config_with_managed_block` → `systemd257.sh:write_dnf_config_with_systemd_hold`。

修复后结果：
```text
[main]
excludepkgs=xdg-desktop-portal*,kwin*,xorg-x11-server-Xwayland*
exclude=xdg-desktop-portal*,mesa*,systemd*
```
四阶段 rc 均为 0；`excludepkgs_rc=0`、`exclude_rc=0`；配置中字面 `\n` 计数为 0。

补充校验：两段 RUN 块拼回后 `sh -n` 均通过；同一块连续执行两次结果不变（幂等）；已存在 `excludepkgs`、已存在 `exclude`、两者都已含 portal 三种初始状态下断言均通过；全仓库 8 个 Dockerfile 与 `*.sh`/`*.py` 扫描无残留双重转义；`git diff --check` 通过。
### 仍未验证
未重建镜像（本容器 rootless Podman 因 `newuidmap` 无 setuid/filecaps 无法启动，rootful 存储亦不可用），因此 `#120` 之后剩余 2 层与最终导出 RootFS 未实测。上述验证是等价的 shell 级复现，不是容器内真跑。未提交或推送 Git。

## 2026-11-07 game-tweaks 环境默认值
新增脚本 `scripts/armada/configure/configure-armada-game-tweaks-env.py`，接入 `ArmadaOS.Dockerfile` 的 `8c` 段。
Armada 读取两份配置：`/usr/share/armada/game-tweaks.json` 是工厂默认值（**没有 `env` 块**），`/etc/armada/game-tweaks.json` 是覆盖层，`armada_game_tweaks.py` 用 `data["global"].update(overrides)` 做浅合并。脚本只往覆盖层写入 `global.env.MESA_LOADER_DRIVER_OVERRIDE=kgsl`，不动工厂文件。
行为约束：
- 已有覆盖文件保留全部既有键，包括手工添加的 `env` 条目；
- 该键已存在但值不同（例如用户选了 `zink`）时**保留用户值并打印提示**，不覆盖；
- JSON 损坏时以非零退出，绝不静默重写；
- `ARMADA_GAME_TWEAKS_OVERRIDES` 可指向暂存副本，供镜像构建与测试使用。
实测 5 个场景全部通过：新建、幂等重跑、保留其它键、保留用户自定义值、损坏文件拒绝覆盖。
### MangoHud 改用上游源码（2026-11-12）
镜像现在从上游 MangoHud 源码构建，不再使用 armada 打过九个补丁的分支。原先的 `8c` 降级段（把 `0.8.4-1.fc44.armada` 降为 `0.8.3~rc1-2.fc44`）早已删除，`8d` 段也从「克隆 armada 树 + 套 armada 补丁集」改为「克隆上游 pinned commit + 套本仓库容器补丁」。

切换理由：armada 分支只在裸机上成立，容器里 GPU 占用/温度恒为 0；而 Fedora 仓库只有 `0.8.3~rc1`，比 armada 的 0.8.4 更旧，不能作为替代。上游 master 自带 `MSM_KGSL`/`MSM_DPU` 后端，正好对应容器暴露的 sysfs 布局。

失败的旧方案记录，避免重复踩坑：
- **`mangoapp` 与 `glfw` 存在硬冲突**：上游 `meson.build` 在 `mangoapp=true` 时追加 `imgui_options += ['glfw=enabled']`，而 `glfw-devel` 依赖 `pkgconfig(dri)`（来自 `mesa-libGL-devel`），本镜像 `dnf.conf` 有 `exclude=...mesa*`。**不要用 `--setopt=exclude=` 绕过该排除**：实测会把 Mesa 从 26.2.5 升级到 26.2.6 并删除多个 mesa 子包，破坏 KGSL/Turnip 栈。回滚需同样绕过 exclude 执行 `dnf history undo`。构建脚本在 mesa 尚未被锁定前运行，直接装 `glfw-devel`，失败时回退为「只提取头文件 + `glfw3.pc` + `libglfw.so` 符号链接」。
- **降级发行版包**：不可行，Fedora 只有 `0.8.3~rc1`，比 armada 的 0.8.4 旧。
### 仍未验证
未重建镜像；本次验证是在当前容器内直接执行脚本，等价于 Dockerfile 中对应 RUN 块的命令序列，但不是完整镜像构建。
### 2026-11-08 该脚本已删除
`configure-armada-game-tweaks-env.py` 与 Dockerfile 的 `8c` 段整体移除。
当初的理由是"容器内 render node 通过 Android 显示栈暴露，Mesa 会去找不存在的 DRM 设备"。这个判断不成立，而该覆盖层写入的是 `global.env`，对**所有**游戏生效，包括原生 ARM64 Proton：
- 原生路径上强制 `kgsl` 正常（`glxinfo` 出 FD750），不强制时走 zink 也正常，两者都可用，所以覆盖值本身不是必需的；
- 强制 `kgsl` 反而有害：容器里的 `/usr/lib/dri` 指向 guestos 的 x86 Mesa，Mesa 会去加载跑不起来的 x86 DRI 驱动，日志报 `failed to load driver: kgsl`，回退 zink 又撞上 Vulkan 串连失败，最终 GL 完全起不来。
`/etc/environment` 里那份 `MESA_LOADER_DRIVER_OVERRIDE=kgsl`（Dockerfile 第 8a 段）保留不动：它只用于原生 aarch64 会话，实测正常。

## 2026-11-07 MangoHud 容器指标补丁
容器里的 MangoHud 指标全为 0，实测日志给出三处失效：
```text
[warning] kgsl: /sys/class/kgsl/kgsl-3d0/cur_freq is not found
[debug]   hwmon: failed to find hwmon directory
[error]   Error opening directory '/sys/class/hwmon/'
[debug]   load = 0, proc_vram = 0, power = 0, core = 0, temp = 0
```
根因是 armada 补丁集只读 devfreq `cur_freq`（Hz），而容器内核暴露的是老式 `kgsl-3d0` 布局，频率在 `clock_mhz`（MHz），`cur_freq` 不存在；同时 `/sys/class/hwmon` 整个未挂载。
### 补丁：`scripts/armada/mangohud/mangohud-container-metrics.patch`

补丁基于上游 `MANGOHUD_COMMIT=791f920` 重写，共 3 个文件、304 行。上游 master 自带 `MSM_KGSL` 后端（`mangohud-next/server/metrics/gpu/msm/kgsl.*`），已经把 kgsl-3d0 当作 hwmon 目录来读，所以旧版针对 `init_kgsl()`/`get_kgsl_clock()` 的改动不再需要。

| 位置 | 改动 |
| --- | --- |
| `mangohud-next/server/metrics/hwmon.cpp` `find_sensors()` | 去掉「文件名必须含 `_`」的前置过滤，改为仅在需要读 `*_label` 时才检查。kgsl-3d0 的 `temp` 没有下划线也没有 label，旧逻辑直接丢弃它，导致温度恒为 0 |
| `src/cpu.h` | 新增 `CPU_POWER_ENERGY_MODEL`、`CPUPowerData_energy_model(_domain)` |
| `src/cpu.cpp` `read_time_in_state()` / `get_cpu_power_energy_model()` | 读 EAS 功耗表 × 频率驻留增量，做加权平均 |
| `src/cpu.cpp` `init_cpu_power_data_energy_model()` | 解析 `/sys/kernel/debug/energy_model/<域>/cpus` 与 `ps:<freq>/{frequency,power}` |
| `src/cpu.cpp` `InitCpuPowerData()` | 在 hwmon/APU/deckard/powercap 全部失败后回退到 energy model |

实测（安装新 RPM 后，`MANGOHUD_LOG_LEVEL=debug` 跑 `vkcube`）：`hwmon: temp reading found at /sys/class/kgsl/kgsl-3d0/temp`、`load 0→3`、`CoreClock 231`、`temp 0→33`，`energy_model` 识别出 4 个域（cpu0/2/5/7，18/32/29/37 个 OPP）。

仍然为 0 的是 `power`/`proc_vram`/`fan`/`voltage`：msm 驱动只通过 hwmon 暴露这些，容器无 hwmon 即无数据源；统一内存架构也没有独立 VRAM。这些不做假值填充。
### CPU 功耗：走内核 EAS energy model
`cpu_power` 原先恒为 0，因为 MangoHud 只会从 `hwmon`（k10temp/zenpower/zenergy/apm_xgene）、`powercap`（RAPL）或 AMD APU 取功耗，这台设备三者都没有。实测确认：

| 检查项 | 结果 |
| --- | --- |
| `/sys/class/hwmon` | 整机不存在（`CONFIG_HWMON` 未启用） |
| `/sys/class/powercap` | 目录存在但**零条目**（`CONFIG_POWERCAP=y` 但无驱动注册） |
| `walt` / `qcom_llcc` 等能量计数器 | 均不存在 |

但内核发布了厂商标定的 EAS 功耗表，补丁据此新增数据源：

| 数据源 | 路径 | 内容 |
| --- | --- | --- |
| 静态功耗表 | `/sys/kernel/debug/energy_model/<域>/ps:<freq>/power` | 每个 OPP 的功耗 |
| 频率驻留计数 | `/sys/devices/system/cpu/cpuN/cpufreq/stats/time_in_state` | 各 OPP 累计驻留时间 |

`get_cpu_power_energy_model()` 对驻留增量做功耗加权平均，再按域求和——与 Android Power HAL 同一套模型。注册为 `CPU_POWER_ENERGY_MODEL`，排在 hwmon / APU / powercap 全部失败之后，裸机行为不变。

**单位坑（务必注意）**：debugfs 的 `power` 属性由内核 `em_debug_power_show()` 输出为 `ps->power * 1000`，即 **µW**；而内核内部 `em_perf_state.power` 字段是 mW。第一版按 mW 换算算出 243 W（整机仅 0.6 W），已改为 `/1000000`。变量名同步用 `uw` 以免再误读。

实测（本机 4 簇）：

| 域 | CPU | OPP 数 | 当前功耗 |
| --- | --- | --- | --- |
| cpu0 | 0-1 | 18 | 0.017 W |
| cpu2 | 2-4 | 32 | 0.052 W |
| cpu5 | 5-6 | 29 | 0.048 W |
| cpu7 | 7 | 37 | 0.129 W |
| 合计 | | | **0.246 W** |

同期整机电池 `power_now` 为 0.606 W，CPU 占 41%，量级合理。

GPU 功耗**无法获取**：`energy_model` 只含 cpu0/2/5/7，GPU OPP 的 `u_watt`/`u_volt_target`/`u_amp` 全为 0（厂商未填充），kgsl debugfs 无任何功耗节点。要真实读数只能改内核让 kgsl 注册 hwmon/powercap，超出容器范围。

### 开机自动放行：`scripts/armada/mangohud/mangohud-energy-model.service`
`energy_model` 在 debugfs 下，挂载点权限是 `drwx------ root:root`，普通用户读不到。装成 systemd oneshot：

- `ExecStart`：debugfs 未挂载则先挂，再把挂载点 `chmod 0755`（只放开目录，内部文件仍由内核控制）
- `ExecStartPost`：`test -r /sys/kernel/debug/energy_model`，失败则单元可见地报错，避免 `cpu_power` 静默消失
- `WantedBy=multi-user.target`，镜像构建时 `systemctl enable`

冷启动场景已实测：手动 `chmod 700` 模拟重启后权限状态 → 用户读不到 → `systemctl restart` → 恢复可读 → MangoHud 重新识别出 4 个域。
### 构建脚本：`scripts/armada/mangohud/build-mangohud-container.sh`
从上游 `MANGOHUD_COMMIT` 取源码，套本仓库容器补丁后产出 RPM。脚本不再依赖上游源码树（`~/armada`，现为 `~/armadaos-freedom`）：`MANGOHUD_COMMIT` 在 Dockerfile 与本脚本中各有一份默认值，两者必须一致。
```bash
scripts/armada/mangohud/build-mangohud-container.sh              # 只构建
scripts/armada/mangohud/build-mangohud-container.sh --install    # 构建并安装
scripts/armada/mangohud/build-mangohud-container.sh --dry-run    # 只打印解析结果
```
接入 `ArmadaOS.Dockerfile` 的 `8d` 段：`git clone` 上游 → checkout pinned commit → 构建 → 安装 → 清理。
脚本处理了三个宿主限制：
1. **glfw-devel 装不上**（`pkgconfig(dri)` ← `mesa-libGL-devel`，被 `exclude=...mesa*` 挡住）。改为 `dnf download` 后只提取头文件、`glfw3.pc` 和 `libglfw.so` 符号链接，不碰 mesa。
2. **BuildRequires 无法满足** `pkgconfig(dri)`/`pkgconfig(glfw3)`。用 `--nodeps` 只跳过这道门禁，实际编译仍链接已提取的 glfw。
3. **`mangoplot` 的 `#!/usr/bin/env python` shebang 被 rpm 判为 ambiguous**（`%install` 阶段直接失败）。在 spec 里改写成 `#!/usr/bin/python3` 并联同其它文件一起打包。
构建前会先用 `--fuzz=0` 验证补丁可干净应用，漂移即硬失败，不会静默偏移。
meson subproject 全部预下载并做 SHA256 校验，通过 `MESON_PACKAGE_CACHE_DIR` 交给 meson，避免 `%build` 阶段才去联网。
### 仍未验证
脚本已在容器内端到端实跑（含 `--install`，产出 1.9M RPM 并生效）；未重建完整镜像。

## 2026-11-18 x86-64 游戏：box64 与 Steam 兼容层

### 现象与根因

Steam 库里唯一的 Linux 游戏 `Slay the Spire 2`（AppID 2868840）启动后进程在 1 秒内 added→removed。`file` 确认游戏本体与全部 `.so` 都是 **x86-64**，数据目录叫 `data_sts2_linuxbsd_x86_64`，depot 里没有 aarch64 构建；但 `config.vdf` 的 `CompatToolMapping` 把它映射到 `steamlinuxruntime_steamrt4-arm64`（runtime AppID 4185400），而那套运行时里只有 aarch64 库。

`compat_log.txt` 显示这是映射优先级的结果，不是用户随手选的：

```text
Requesting mapping AppID 2868840 from appinfo to tool "SteamLinuxRuntime_sniper"   (priority 90)
Mapping AppID 2868840 to tool "steamlinuxruntime_steamrt4-arm64" with priority 250  (用户映射)
```

arm64 客户端把游戏声明的 "Steam Linux Runtime 4" 解析成 arm64 变体。arm64 运行时本身**不是无用**——它是给原生 aarch64 游戏的容器，不负责翻译 x86-64；对当前库（只有 x86-64 内容）确实没有用途。FEX 路线按用户决定不再维护，`fex-emu-*` 与 `ArchLinux.sqsh` 原样保留不动。

复现：在 arm64 运行时里执行游戏 → `Syntax error`（shell 解析）；直接执行 → `无法执行二进制文件`（ENOEXEC）。

### 方案：`scripts/armada/box64/`，Dockerfile `8e` 段

| 组件 | 作用 |
| --- | --- |
| `build-box64.sh` | 从上游 pinned commit 编译 box64（含 32 位 BOX32 前端），strip 后放 `/usr/local/libexec/box64/`，并作为普通文件装到 `/usr/bin/box64`（不走 alternatives，避免优先级竞争） |
| `install-x86-64-libs.sh` | 用 `dnf download --forcearch=x86_64` 取 Fedora 的 x86_64 RPM，提取 `.so*` 到 `/usr/lib/box64-x86_64-linux-gnu`（box64 在 `src/core.c` 里固定搜索的目录） |
| `box64-binfmt` + `.service` | 挂载 `binfmt_misc`，然后按 `/usr/lib/binfmt.d/box64.conf` 注册 x86 与 x86-64 两条（`box64-x86_64` / `box64-i386`），开机生效 |
| `compatibilitytool.vdf` / `toolmanifest.vdf` / `box64-run` | Steam 自定义兼容层，游戏属性里可选 `box64 (Armada)` |

透明运行的证据：不显式调用 box64，直接 `./SlayTheSpire2`，内核 binfmt 接管，GPU 14–15%、窗口 1280×720、locale 与存档加载完成。

`systemd-binfmt` 在本容器里永远不会启动：它是 `static` 且带 `ConditionPathIsMountPoint=/proc/sys/fs/binfmt_misc`，而没有任何东西在开机时挂载那个目录（实测 `systemctl status` 为 condition unmet），因此 `binfmt.d` 的条目全部静默失效。自建 oneshot 单元先挂载，再按同一个 `/usr/lib/binfmt.d/box64.conf` 注册两条。FEX 声明同样的 ELF magic，`binfmt_misc` 选**最后注册**的 handler（实测），所以 `fex-binfmt on|off` 按 `interpreter` 字段注销 box64 与 FEX 的全部条目（不依赖条目名），再注册要保留的一侧。

### 三个必须踩过的坑

1. **发行版 box64 0.3.6 跑不了 .NET 游戏**。Godot Mono 高频使用 `MOVQ xmm, FS:[abs32]`（`64 F3 0F 7E 04 25`）做 TLS 访问，0.3.6 的 dynarec 未实现该形式，SIGILL 在 `0x13703d5`。`BOX64_DYNAREC=0` 走解释器不崩但慢到不可用。上游 0.4.4（`2f130fab`）实现后同一二进制直接过。
2. **CoreCLR 的 GC 预留 box64 满足不了**。默认配置在 `GC heap initialization failed with error 0x8007000E`（E_OUTOFMEMORY）处中止，`Failed to create CoreCLR`。加 `DOTNET_GCHeapHardLimit=0x20000000`（512MB）+ `DOTNET_gcServer=0` 后可启动。反直觉的是**调大上限更糟**：改成 1GB 时窗口都没创建就 5 秒退出，512MB 是必要值而不是保守值。
3. **禁用并发 GC 不够，真正的竞态在内存序**。Steamworks 初始化成功后游戏会走云存档/Finalizer 路径，然后在 `System.GC.RunFinalizers()` 抛 `System.ArgumentException: Disposable not registered`（Godot 的 disposables tracker 竞态）并中止。它**非确定性**，所以单次通过不算证据：

| 配置 | 运行次数 | 结果 |
| --- | --- | --- |
| 512MB + `gcServer=0`（基线） | 1 | 12 s 崩 |
| 同上，另一轮 | 1 | 24 s 崩 |
| `+gcConcurrent=0` | 3 | 30 s 通过 / 3 s 崩 / 24 s 活（不稳定） |
| `GCHeapHardLimit=0x40000000` + `gcConcurrent=0` | 1 | 5 s 崩，无窗口 |
| `+BOX64_DYNAREC_STRONGMEM=1` | 6 | 全部 28–30 s 跑满，0 崩溃 |
| `+BOX64_DYNAREC_STRONGMEM=2` | 4 | 全部 28–30 s 跑满，0 崩溃 |

box64 的 dynarec 默认弱内存模型，.NET GC 的无锁算法需要真实内存序；`STRONGMEM=1` 足够且比 `2` 便宜得多，因此 `box64-run` 里默认设 1（可被外部覆盖）。`gcConcurrent=0` 一并保留。

### x86-64 库只需要 41 MB，不需要 rootfs

box64 把 libc/libm/libpthread/libdl/ld-linux、libvulkan/libGL/libX11、libssl/libcrypto、libasound/libpulse/libudev/libdbus/libfontconfig/libz 等**全部 native wrap** 到宿主的 aarch64 库，所以这些库一个都不能打包（打包会遮蔽宿主 wrapper）。`BOX64_LOG=1` 统计一次完整运行里实际被 emulated 的库只有 8 个：`libstdc++`、`libgcc_s`、`libcurl` 及其 `libnghttp2`/`libnghttp3`/`libngtcp2`/`libssh2` 链，加上 CoreCLR 需要的 ICU。

| 库集 | 大小 | 来源 | 实测 |
| --- | --- | --- | --- |
| 早期方案：解包 FEX 的 `ArchLinux.sqsh` | 4.4 GB | Arch Linux rootfs | 可运行，但体积荒谬 |
| 只放 libstdc++/libgcc_s | 3 MB | Arch rootfs | 在 ICU 处失败 |
| 补 ICU + curl 链（ICU 78） | 43 MB | Arch rootfs | 通过 |
| 现方案（ICU 77，Fedora 44） | 41 MB | `dnf download --forcearch=x86_64` | 2/2 运行 30 s 通过，无 ICU/libstdc++ 报错 |

ICU 大版本随 Fedora 走（fc44 是 77），CoreCLR 的 dlopen 版本列表能接受，所以不需要跟 Arch 的 78 对齐。

### Steam 兼容层

`/usr/share/steam/compatibilitytools.d/box64-armada/`，模板取自同目录已有的 `lepton-armada`：

```text
compatibilitytool.vdf   box64_armada / "box64 (Armada)" / from_oslist linux, to_oslist linux
toolmanifest.vdf        "commandline" "/box64-run %verb% --"，无 require_tool_appid
box64-run               过滤 arm64 库路径 + 设置 .NET/STRONGMEM 变量 + 判定 ELF 架构
```

关键点：

- **不设 `require_tool_appid`**。同目录的 `proton-cachyos-11.0-arm64` 设了 `4185400`，因此 Steam 先把命令塞进 aarch64 的 pressure-vessel 容器，容器里没有宿主 `/usr/bin/box64`。box64 要用的正是宿主的 aarch64 glibc/Mesa/Vulkan，必须留在宿主执行。
- **必须自己导出环境变量**。`/etc/environment` 由 pam_env 加载，但实测 Steam 客户端进程环境里 `BOX64_LD_LIBRARY_PATH`/`DOTNET_*` 一个都没有（只有 `LD_LIBRARY_PATH=<steamrtarm64>`、`LD_PRELOAD=libXrandr.so.2`、`SYSTEM_PATH`）。兼容层脚本因此无法依赖全局配置。
- **必须过滤 Steam 注入的 arm64 路径**。x86-64 进程继承 `LD_LIBRARY_PATH=/…/steamrtarm64:/…/lib/aarch64-linux-gnu` 与 arm64 的 `LD_PRELOAD` 会让加载器解出错误架构，脚本按 `*steamrtarm64*|*linuxarm64*|*aarch64*|*gameoverlayrenderer*` 丢弃。
- 目标可执行文件若是 ELF 且 `e_machine=62` 才交给 `box64`；若是 shell 启动脚本（`launch_vulkan.sh` 之类）就原样 `exec`，脚本内部的 x86-64 子进程由 binfmt 接管并继承同一套环境。
- Steam 对 2868840 的启动链是 `/bin/sh -c /usr/libexec/armada/armada-game-launch <steam-launch-wrapper> … reaper SteamLaunch AppId=2868840 -- <runtime>/_v2-entry-point --verb=waitforexitandrun -- <game>/SlayTheSpire2`，选定本工具后 `_v2-entry-point` 那一段被替换为 `/usr/share/steam/compatibilitytools.d/box64-armada/box64-run`，`armada-game-launch`（FEX 的 per-game 配置器）仍在最外层，不冲突。

### 仍未验证 / 待办

- 兼容层要在 Steam **启动时**扫描才会注册（`compat_log.txt` 里自定义工具以 `Posting tool registration callback 0 <name>` 出现，AppID 0）。因此 `box64 (Armada)` 进入游戏属性的下拉列表需要重启 Steam；映射改成 `box64_armada` 也必须写 `config.vdf`，而 Steam 运行中不读该文件。
- Dockerfile `8e` 段未在完整镜像构建中跑过；本次是在现有容器内逐条执行等价命令验证的。

## 2026-11-19 `/etc/box64.box64rc` 针对本机调优

发行版自带的那份 `box64.box64rc`（19 KB，2025-06 生成）是 0.3.6 时代的**按程序名堆叠的节**，没有全局 `[*]` 节，对我们这个"大量 .NET 游戏 + 异构 8 核 + Android 内核"的组合等于没配置。改为本仓库维护的配置，原文件保留为 `/etc/box64.box64rc.distro`。

### 必须先记住的三条机制

| 机制 | 事实 | 影响 |
| --- | --- | --- |
| 优先级 | `~/.box64rc` > `/etc/box64.box64rc` > **环境变量** | rcfile 会覆盖启动器 export 的值，所以 `.NET` 的稳定参数必须同时写在 rcfile 里 |
| 全局节 | `[*]` 是唯一的"对所有程序生效"节，`[*setup*]`/`[*install*]` 是名字通配节 | 具体节只覆盖自己定义的键 |
| 预设 | 0.4.x 内置 `BOX64_PROFILE=safest/safe/default/fast/fastest`，用 `SET_IF_EMPTY` 语义 | 显式写的键不会被预设覆盖，但 `fast` 会带 `STRONGMEM=1 DIRTY=1 BIGBLOCK=3 SAFEFLAGS=0 FORWARD=1024` |

### 本机环境实测的事实

| 项 | 值 | 对调优的意义 |
| --- | --- | --- |
| CPU | 8 核，`cpu_capacity` = 369 369 897 897 897 842 842 1024 | **确有小核且排在前**，`BOX64_SKIPCPU` 理论可用 |
| `vm.max_map_count` | 2147483642 | 不是瓶颈，不需要为映射数让步 |
| `vm.overcommit_memory` | 1 | CoreCLR 的大块预留能过 |
| `vm.swappiness` | **180** | 高换出倾向，长会话下 DynaBlock 膨胀会被压到 swap |
| 页大小 | 4096 | 无常规坑 |
| DynaCache | `~/.cache/box64` 已有 237 MiB | 缓存确实在工作，值得设上限 |

### 测法与两个负载

发行版 box64 是 arm64 二进制，要给别人量化"更快"，只能用 x86-64 负载。`dnf install gcc-x86_64-linux-gnu` 提供交叉编译器（Fedora **没有**交叉 glibc 开发包，所以负载写成 `-ffreestanding -nostdlib -static` + 裸 `syscall`，连带省掉了「库调用是否 native wrapped」这个混淆因素）：

| 负载 | 内容 | 针对的参数 |
| --- | --- | --- |
| `bench/bench_fs.c` | ALU 依赖链、数组读写、SSE 双精度、call/return 密集混合，跑 ~0.5 s | `FORWARD` `SAFEFLAGS` `BIGBLOCK` `CALLRET` `SEP` |
| `bench/bench_fs_mt.c` | 4 个 fork 进程用 `MAP_SHARED` 页抢同一 cache line 做 `LOCK` 原子操作 | `STRONGMEM` `WEAKBARRIER` `PAUSE` `ALIGNED_ATOMICS` |

两点经验：`sha256sum` 这类"看起来是计算"的 coreutils 负载**无效**——x86 版本会走到被 wrap 的宿主加速路径，128 MB 只要 134 ms（≈1 GB/s）；交叉编译又缺 glibc 头文件时不要试图拼 sysroot，直接写 freestanding 更省事。

### 单变量结果（中位数，5 次；**未锁频，事后证明不可靠**）

| 设置 | 单线程 ms | 原子 ms |
| --- | --- | --- |
| base（仅 `STRONGMEM=1`） | 503.9 | 792.9 |
| `STRONGMEM=0` | 500.3 | **602.5** |
| `STRONGMEM=2` | 493.0 | 813.0 |
| **`FORWARD=1024`** | **457.1** | 806.1 |
| **`SAFEFLAGS=0`** | **443.6** | 818.9 |
| `BIGBLOCK=3` | 480.2 | 764.1 |
| `SEP=1` | 646.0 | 801.7 |
| `SEP=2` | 646.3 | 797.3 |
| `CALLRET=1` | 504.9 | 814.2 |
| `PAUSE=1` / `PAUSE=3` | 506.4 / 505.6 | 766.8 / 762.5 |
| `ALIGNED_ATOMICS=1` | 514.9 | 819.3 |
| `WEAKBARRIER=2` | 509.2 | 796.9 |
| `DIRTY=1` | 506.5 | 813.3 |

组合（`FORWARD=1024 + SAFEFLAGS=0 + BIGBLOCK=3`）：单线程 **448.5**（−11%），原子 819.0（不变）；去掉 `BIGBLOCK=3` 是 453.4，说明 `BIGBLOCK` 的贡献在噪声内。

**反直觉但明确的三点**：

1. **`SEP` 是陷阱**：文档说它是 `CALLRET` 的进一步优化，实测单线程 **+28%**，两档一样；锁频复测里依然 +27.8%，是唯一跨两种条件都成立的结论。
2. **`STRONGMEM=0` 快 18–24%（原子场景）**，但它是游戏崩溃的根因，绝不能为了这个数字动它；`STRONGMEM=2` 只慢 2.5%，同样不需要。
3. **`BIGBLOCK=3` 在锁频下没有任何收益**，而它不再检查代码页是否被写过就直接复用块，.NET JIT 一直在写代码页——拦下它的从来是安全性，不是性能。留在默认的 2。

### 游戏级 A/B（未锁频窗口，绝对值不可比；锁频结论见下一节）

用兼容层跑 `Slay the Spire 2`，测到首个窗口的时间（日志里的 `Window changed!` 是游戏自己打的），每种配置 3 次：

| 配置 | 到窗口时间 | RSS |
| --- | --- | --- |
| 仅环境变量（今日状态） | 5.2 / 5.2 / 5.8 s；复测 4.7 / 5.2 s | 1.54–1.59 GB |
| 调优 rcfile（初版，含 `PURGE=1`） | 8.4 / 9.0 / 9.0 s | 1.24 GB |
| 调优 rcfile（**去掉 `PURGE`**） | **4.5 / 4.5 / 4.5 s**（三次几乎无抖动） | 1.27–1.29 GB |
| 同上，在**被限频到 1.0–1.08 GHz** 的窗口内复测 | base 13.8 / 14.3 s vs 调优 **12.8 / 12.9 s**（仍快 8.6%） | — |

最后一行是审查时意外得到的额外证据：设备中途被限到约 1/3 频率（`scaling_max_freq` 1.02–1.08 GHz，硬件上限 2.26–3.4 GHz，温度仅 29–30℃ 所以不是热降频；`/run/armada/perf-state.json` 里也没有相关设置，来源在 Android 侧），所有绝对耗时翻了 2.6 倍，但**相对收益不变**。教训：这类对比必须在同一会话内交替进行，跨时间的绝对数字不可比。

- 初版慢 3 秒的元凶是 `BOX64_DYNAREC_PURGE=1`：启动期生成的块在还没被二次命中时就被回收，于是反复重编译。**已关闭**，并在配置注释里写明这条数据。
- 最终版本比现状**快约 9–10%**，同时 RSS 少 250–300 MB（三次一致，不是单次抖动）。RSS 下降来自 `FORWARD`/`SAFEFLAGS` 改变代码形状，未再细分归因。
- `BOX64_DYNAREC_PURGE` 对**长会话**的内存价值仍未验证（需要数分钟级别的 RSS 曲线），所以只关不删注释。

### 锁频复测：把 CPU 钉在硬件满档

上面那些绝对值不可比，因为测量期间设备先被限到约 1/3 频率、之后又被拉满。把 `scaling_max_freq` 钉到硬件上限后重测（policy0/2/5/7 = 2265600 / 3148800 / 2956800 / 3398400，三次采样稳定；温度 35–43℃，不是热降频），每个格子 5 次和 7 次中位数各一组：

| 设置 | 单线程 ms | 原子 ms | 相对 base |
| --- | --- | --- | --- |
| base（仅 `STRONGMEM=1`） | 413.7 / 412.1 | 657.2 / 677.9 | — |
| **`SAFEFLAGS=0`** | **372.0 / 367.9** | 677.9 / 670.3 | **单线程 −10%，原子 −1%** |
| `FORWARD=1024` | 411.2 / 412.7 | 688.4 / 695.6 | 单线程持平，**原子 +2.6…4.8%** |
| `PAUSE=1` | 411.3 / 411.8 | 703.6 / 701.2 | 单线程持平，**原子 +3.4…7.1%** |
| `BIGBLOCK=3` | 413.8 | 665.3 | 单线程持平，原子 +1% |
| `ALIGNED_ATOMICS=1` | 411.8 | 694.5 | 原子 **+5.7%** |
| `SEP=2` | 528.8 | 682.9 | 单线程 **+27.8%** |
| `STRONGMEM=0` | 410.3 | **537.1** | 原子 −18%（游戏会崩，不可用） |
| `shipped`（`FWD+SF0+PAUSE`） | 371.6 / 369.8 | 681.7 / 681.8 | 与单独的 `SF0` 相同 → 另两项是负担 |

**结论修正**（配置与注释已按此更新）：

1. **`SAFEFLAGS=0` 是唯一真实的收益项**：单线程 −10%，原子场景还不吃亏。
2. **`FORWARD=1024` 没有收益**（那条 −9% 是限频窗口里的伪差异），原子场景反而慢 2–5% → **已从配置移除**。
3. **`PAUSE=1` 在原子场景反而慢 3–7%** → **已移除**。
4. `BIGBLOCK=3`、`ALIGNED_ATOMICS=1` 在锁频下同样没有收益，继续按安全性否决。
5. 最终只剩两个键：`STRONGMEM=1`（稳定性）+ `SAFEFLAGS=0`（性能）。

### 游戏级 A/B，锁频窗口内

预热一次（让各配置的 DynaCache 都命中）后交替跑 3 轮：

| 配置 | 到首个窗口 | RSS |
| --- | --- | --- |
| base（仅环境变量） | 4040 / 4048 / 4035 ms | 1.43–1.45 GB |
| tuned（`/etc/box64.box64rc`） | **3529 / 3528 / 3536 ms** | **1.13–1.17 GB** |

**−12.6% 到窗口、−306 MB RSS、6/6 次无崩溃**，抖动只有 ±10 ms。这是全套改动最干净的一组证据。

### 最终配置（`scripts/armada/box64/box64.box64rc` → `/etc/box64.box64rc`）

| 键 | 值 | 依据 |
| --- | --- | --- |
| `DYNAREC_STRONGMEM` | 1 | .NET GC 必须；相对 0 在原子场景慢 31%（barrier 的真实代价），2 只再慢 2.5% |
| `DYNAREC_SAFEFLAGS` | 0 | 锁频复测里唯一真实的收益：单线程 −10%、原子 −1%；安装器用 `[*install*]` 覆盖回 2 |
| `DYNACACHE` / `LIMIT` / `COMPRESS` | 1 / 1024 / 1 | 冷启动最贵的一环；上游默认 2 GiB 对手持设备偏大 |
| `DYNAREC_PURGE` | 不设（默认 0） | 实测让启动慢 60% |
| `BOX64_NOBANNER` | 1 | 去掉 banner，`BOX64_LOG` 保持默认以便排障 |

显式否决的项（以锁频数据为准）：`SEP`（+28%）、`FORWARD=1024`（无收益，原子 2–5% 更差）、`PAUSE=1`（无收益，原子 3–7% 更差）、`ALIGNED_ATOMICS=1`（原子 −6% 且非对齐 `LOCK` 变 SIGBUS）、`NOHOTPAGE=1`（未在锁频下复测；它不再捕获自修改代码，对 JIT 不安全）、`BIGBLOCK=3`（锁频下无收益且有 JIT 风险）、`SKIPCPU=2`（收益在噪声内，却少用两个核）。

### 仍未验证

未重建镜像；Dockerfile `8e` 段新增的 rcfile COPY 未在完整构建中执行过。基准与 A/B 都是在当前容器内直接跑的。
## 2026-11-19 星露谷崩溃根因与 box64 的 RPM 化

### 现象

星露谷（413150，box64 链路装好后第一个 x86-64 Linux 游戏）从 Steam 界面启动必定失败：进程树在 11 s / 31 s / 47 s / 72 s / 74 s / 138 s 的随机时刻消失，无窗口，`~/.config/StardewValley` 下没有任何日志，Steam 的 console_log 只有 `Game process added` → `removed`。

两个“看不见”的原因：游戏本身不写日志（除非装 SMAPI），Steam 又会把游戏 stderr 丢掉。

### 根因

用 `strace -e trace=none -e signal=all` 挂在游戏进程上抓到 SIGSEGV，再用 `BOX64_SHOWSEGV=1 BOX64_SHOWBT=1 BOX64_ROLLING_LOG=32`（临时写进 `box64-run`、事后已撤）拿到现场：

```
x64pc=0x30000e73 "box64/vulkan_layer_getinstanceprocaddr + 0x13"
EmulatedBT: libSDL2-2.0.so.0(X11_GL_GetVisual+105)
SIGSEGV for accessing (nil)
```

崩溃前是一整墙 `Calling vulkan_layer_getinstanceprocaddr(...) => return 0x0`。容器的 GL 是 Mesa zink（`MESA_LOADER_DRIVER_OVERRIDE=zink`，Steam 只对游戏设置，且游戏拿到的是 `DISPLAY=:1`），zink 建 GL 上下文时批量查 instance proc 全得 NULL，SDL2 随后把其中一个当函数指针调用 → 调 NULL → 崩。

二分（每次都以真 Steam 启动 + 观察 90~220 s 为准）：单独禁 gamescope WSI（`VK_LAYER_FROG_gamescope_wsi_aarch64`）、MangoHud、`VK_LAYER_MESA_device_select`、Steam 注入的 `VK_INSTANCE_LAYERS`（VALVE_rpo / fdm_injection） —— 全都在同一地址崩；只有 `VK_LOADER_LAYERS_DISABLE=~all~` 不崩。结论：box64 0.4.4 对 native(aarch64) Vulkan **层链**的 `vkGetInstanceProcAddr` 桥接只要有任何层就崩，与具体哪个层无关。

修法（提交 `c45a178`）：`box64-run` 里 `export VK_LOADER_LAYERS_DISABLE="${VK_LOADER_LAYERS_DISABLE:-~all~}"`。代价是 x86-64 游戏里 MangoHud 覆盖层与 gamescope WSI 失效，原生游戏不受影响。

### 顺带量到的启动成本

手动/复现链（`DISPLAY=:0`、无 Vulkan 层）能把游戏跑到窗口：t≈71–75 s 出现 2480×1116 的 `Stardew Valley` 窗口，33–36 线程，RSS 1.17–1.23 GB，GPU busy 28–65%（确实在渲染）。同一个 box64 下 SS2（Godot Mono）到窗口只要 ~3.5 s —— 星露谷的时间全花在 CoreCLR 冷启动 + JIT 上。所以 Steam 的“启动中”要等一分多钟，别中途停止。

### RPM 化：`scripts/armada/box64/rpm/`

已装容器的人不该为升级 box64 去重建镜像，所以把整套东西打成一个 aarch64 包：

```
scripts/armada/box64/rpm/build-rpm.sh      # 组 SOURCES + rpmbuild，产物落到仓库 artifacts/
scripts/armada/box64/rpm/box64-armada.spec
scripts/armada/box64/rpm/README.md         # 装到 /usr/share/doc/box64-armada/ 给最终用户
```

包内容：`/usr/bin/box64`（按 pin 的 commit 现编，strip 后）、`/etc/box64.box64rc`、`/usr/lib/box64-x86_64-linux-gnu/` 的 18 个库、`/usr/libexec/armada/box64-binfmt` 与 `/usr/lib/systemd/system/box64-binfmt.service`、`/usr/share/steam/compatibilitytools.d/box64-armada/` 三件套、doc 与 license。

用户侧只需：`sudo dnf install --nogpgcheck ./box64-armada-0.4.4-1.fc44.aarch64.rpm`，装完重启一次 Steam，在游戏属性里选 **box64 (Armada)**。

两个打包坑：

1. **路径归属**。Fedora 的 `box64` 包拥有 `/usr/bin/box64`（alternatives 符号链接），`box64-data` 拥有 `/etc/box64.box64rc` —— 我们要装的恰好是这两个路径。所以包用 `Obsoletes: box64 / box64-data < 0.4.4` + `Provides:` 同名同版本，让 dnf 直接把 0.3.6 换掉，而不是用 alternatives 去抢。`box64-binfmts`（binfmt.d 条目）保持不动，我们的 unit 负责 mount + 确定性重注册。
2. **x86-64 库不能进依赖生成**。rpm 6.0.2 里 `__provides_exclude_from` 对 ELF 生成器无效；正确的开关是 `__elf_exclude_path`（且要保留 `^/lib/modules/.*` 那条默认值）。不排除的话，这个 aarch64 包会宣告 `Provides: libstdc++.so.6()(64bit)`（可能被拿去满足别的包的依赖，塞进去的却是 x86-64 文件）并凭空 `Requires: libssl.so.3`（那是包内 x86-64 libcurl 的依赖）。已用一个一次性小包验证开关有效（控制组有 `libcurl.so.4()(64bit)`，加排除后为空）。

构建注意：本机 `nproc` 够，但 **CPU 频率会被系统收回**（实测从满档掉到 1.02 GHz），box64 的 LTO 链接在低频下单步就要十几分钟；一次干净构建满频约 6 分钟、1 GHz 下 20 分钟以上。构建脚本支持 `BOX64_SOURCE_TREE=…` 用本地源码树跳过 codeload 下载（本机到 GitHub 只有 ~18 KB/s）。

## 2026-11-20 容器构建上游从 armada 改为 armadaos-freedom

`armada-os/armada` 已改名为 `ArmadaOS-Freedom/armadaos-freedom`，容器构建随之切换。
之后 `~/armadaos-freedom` 就是上游参照，`~/armada` 只作为历史仓库保留。

改动（`ArmadaOS.Dockerfile`）：

| 位置 | 旧 | 新 |
| --- | --- | --- |
| 基础镜像 | `ghcr.io/armada-os/armada:testing` | `ghcr.io/armadaos-freedom/armadaos-freedom:testing` |
| gamescope 补丁源 | `github.com/armada-os/armada.git` @ `d5c23cd` | `github.com/ArmadaOS-Freedom/armadaos-freedom.git` @ `be6fc783` |
| 补丁数量断言（gamescope 步骤） | `= 31` | `= 40` |
| `anland-rebuild-gamescope` | 硬编码旧 URL 与 `d5c23cd` | 统一走 `ARMADA_REPOSITORY` / `ARMADA_COMMIT` 变量 |

关键点：`anland` 的 `producers/gamescope/ArmadaOS_v5/build.sh` 里有一条写死的
`assert len(patches)==31`（对应 armada d5c23cd 的旧序列），而它同时决定生成 RPM spec 的
补丁清单。新上游序列是 40 个（`[0-9][0-9][0-9][0-9]-*.patch` 实测计数），直接换会在这一步
assert 失败。现在的做法是在 anland 克隆后用一段 python 把那个字面量改成“按钉住的
ARMADA_ROOT 实际文件数”，断言本身保留：它能抓住上游悄悄改变序列长度，anland 脚本形状
变化时会明确报错而不是静默通过。gamescope 构建步骤与镜像内
`/usr/local/bin/anland-rebuild-gamescope` 两处都做了同样处理。

验证：重定向片段在本机对真实 anland `build.sh` 跑过（31 → 40，`bash -n` 通过）；
`ArmadaOS.Dockerfile` 里已无 `armada-os/armada` 的功能性引用；新基础镜像 tag 已核实存在
（`ghcr.io/armadaos-freedom/armadaos-freedom:testing` 的 OCI index 可匿名拉取，HTTP 200；
旧 `armada-os/armada:testing` 同样可用，切换不会因镜像不存在而在 `FROM` 就失败）。

仍未验证：**没有重建镜像**。gamescope 仍钉在 `3.17.0-ogc1`（`4246b87f`，anland 侧同样断言
该 revision），armadaos-freedom 的 40 个补丁是否仍基于该 tag 未实测——首次重建若补丁打不上，
会停在 gamescope 步骤，届时需要同步升 `GAMESCOPE_TAG`/`GAMESCOPE_COMMIT` 或挑一组与
`3.17.0-ogc1` 兼容的补丁。`anland` 的 `ArmadaOS_v5` 目录名与预设路径未变，但若上游改了
`build.sh` 的断言写法，重定向片段会显式报错（期望恰好一条 `assert len(patches)==N`）。

## 2026-11-20 gamescope 移植到 armadaos-freedom 的 gamescope 基座（含 anland HDR）

上游的 gamescope 版本不是猜的，是从它的配方里读出来的：`Containerfile` 的 `GAMESCOPE_REF` 由
packages 流水线产出，而 `packages/gamescope/build.sh` 用 `packages/TERRA.env` 的
`TERRA_COMMIT=23ec8c9` 检出 terrapkg，再按 `terra-gamescope.spec` 的 `%global ver 3.16.31-ogc1`
拉源码、叠它自己的 40 个补丁。也就是说**上游交付的 gamescope = 3.16.31-ogc1 + 40 补丁**，
anland 的这条链要按这个基座做移植。

### 上一节留的未验证项，结论是两套补丁的基座不同
实测方法：本地克隆各 tag，`patch --batch -p1 --fuzz=0` 顺序整条序列应用，逐补丁记录成败。

| 补丁源 | 目标基座 | 干净应用 |
| --- | --- | --- |
| `~/armada` @`298ad1a`（31 个） | `3.17.0-ogc1`（`4246b87`） | 30/31 |
| `~/armada` @`298ad1a`（31 个） | `3.16.31-ogc1`（`afd6eac`） | 1/31 |
| `~/armadaos-freedom` @`be6fc783`（40 个） | `3.16.31-ogc1` | 39/40 |
| `~/armadaos-freedom` @`be6fc783`（40 个） | `3.17.0-ogc1` | 1/40 |

唯一失败项在四组里都是 `0020-libliftoff-fix-multiple-primary-plane-stacking.patch`，它只改
`subprojects/libliftoff`，探针树没初始化子模块，真实构建里正常应用。两套序列互不兼容，且
armadaos-freedom 的 40 个补丁对应的是 **`3.16.31-ogc1`**（也就是 terra spec 的 `%global ver`），
比旧 armada 的 `3.17.0-ogc1` 低一个小版本。上游参照既然定为 armadaos-freedom，基座随之切换：
`GAMESCOPE_TAG=3.16.31-ogc1`、`GAMESCOPE_COMMIT=afd6eac6e1b5045119831b63854bad68ec4fd92c`。

### anland 的 HDR 补丁必须重基
`~/anland` 三条 HDR 提交（`c92859e`/`9caac3b`/`55f6572`）改的 `gamescope.patch` 是在**没有** Armada
序列的树上生成的，于是在 `3.16.31-ogc1` + 40 补丁的树上 4 个 hunk 失去上下文：
- `src/steamcompmgr.cpp`：Armada 在 `backend.h` 之后插入了自己的 HDR 头文件，把 anland 的 `#include` 顶掉；
- `src/steamcompmgr.cpp`：Armada 的 SDR 白点缩放块正好落在 anland 的色管块位置；
- `src/steamcompmgr.cpp`：`paint_all` 一带的上下文被 Armada 改过（此基座上是 3 参签名）；
- `src/color_helpers.cpp`：`dest_from_source` 的上下文被 Armada 的色彩补丁重排。

重基结果直接落在 anland 自己的 `producers/gamescope/ArmadaOS_v5/gamescope.patch` 里（15 文件 /
47 hunk，与原补丁同构），仓库不再存第二份副本；镜像构建与 `anland-rebuild-gamescope` 都用
anland 自带的这份，按 `--fuzz=0` 整条应用。第一版重基踩到一个编译错误：注入的 `#include "anland_backend/hdr.hpp"`
在本仓库布局下解析不到（overlay 是解到 `src/Backends/anland/`，不是 `src/anland_backend/`），
已改为 `#include "Backends/anland/hdr.hpp"`（`-I../src` 即可解析）。

### 容器内实际重建（本次已跑通）
1. `/usr/local/src/anland` 的 `origin` 改到 `SuperTurtleDev/anland`（HDR 在那边；`sjszero/anland` 的
   `legacy` 停在 `dfa23cd`，两树历史被重写过、没有共同祖先），旧 origin 保留为 `origin-sjszero`，
   另有 `backup/legacy-dfa23cd` 分支与 `old-image-legacy` tag 兜底；`legacy` 先硬重置到
   `f7f01d6`（当时的 origin/legacy），随后由 `~/anland` 落出移植提交 `c1e076b`。最终按“提交要落在
   镜像内置树”的要求改了落位：同一份改动提交在容器树里（`5cbfa95`，tree 与 `c1e076b` 完全相同），
   `~/anland` 重置回干净的 `f7f01d6`，不留备份 ref。
2. `/usr/local/bin/anland-rebuild-gamescope` 换成仓库版本，并修掉一个真实 bug：脚本克隆到
   `$BUILD_ROOT/armada` 却从未定义 `ARMADA_ROOT`，`set -u` 下直接 "unbound variable"。现于头部定义。
3. 容器内 GitHub 直连超时，加系统级 `url.https://gh.monlor.com/https://github.com/.insteadOf`；
   ARMADA_ROOT 用本地 `~/armadaos-freedom`（该提交整树 466 MB，网络克隆不划算，`build.sh` 只读
   `packages/gamescope/patches/*.patch`）。
4. 镜像的 `exclude=mesa*` 挡住 `pkgconfig(gbm)` 唯一提供者，使 `wlroots0.18-devel` 不可满足；把
   `mesa-libgbm-devel` 钉到已装的 `26.2.6-1.fc44` 装上（不动 Mesa 主体）后依赖即解（56 装 / 1 升
   `libaom` / 1 替换）。
5. `git` 的 safe.directory 挡住 root（树被脚本 chown 给 uid 1000），把 `/usr/local/src/anland`
   加进系统配置。
6. `ArmadaOS.Dockerfile` 的 `ANLAND_REPOSITORY` 同步改到 `SuperTurtleDev/anland`：`sjszero/anland`
   的 `legacy` 停在 `dfa23cd`（没有 `anland_backend/hdr.hpp`），而重基补丁会 include 它，镜像若从
   旧地址构建会直接编译失败。

### 验证
- `%prep` 应用 42 个补丁（terra 2 + armada 40）；anland 补丁以 `--fuzz=0` 整条打进
  `src/steamcompmgr.cpp` 与 `src/color_helpers.cpp`，无 `.rej`。
- 748/748 目标编译、0 error；产物 `terra-gamescope-1:3.16.31^1-1.fc44.armada.anland` 装回。
- `gamescope --version` → `3.16.31-ogc1+`；`--help` 仍有 `anland => direct Anland output`；`ldd` 无 not found。
- HDR 证据：新二进制含 `Anland: imported %u consumer buffers, %s (SDR white %u nits)` 与
  `Anland: HDR SDR white %u nits, content gain %u%%`，旧基线二进制 0 条。二进制被 strip，`nm`
  看不到内部符号，故用字符串取证；旧二进制备份在 `~/.cache/gamescope-baseline/`。

### 移植体会在 anland 自己身上
基座对齐、补丁重基、以及 `ARMADA_ROOT` 的默认值，都当成 anland 的改动提交（`5cbfa95`，落在
镜像内置的 `/usr/local/src/anland`，`legacy` 领先 `origin/legacy` 一个提交，待推送）：
- Gamescope 版本断言改成 `afd6eac`（3.16.31-ogc1），补丁数断言改成 `40`；
- `ARMADA_ROOT` 默认值由 `$HOME/armada` 改为 `$HOME/armadaos-freedom`——上游改名后这才是正确路径，
  `~/armada` 只是历史克隆；
- `gamescope.patch` 换成重基版。
仓库侧因此不再有第二份补丁，也不再改写 anland 的脚本：`ArmadaOS.Dockerfile` 只在构建前做一次校验，
把 anland 声明的补丁数与 revision 跟实际钉住的 ARMADA_ROOT / GAMESCOPE_COMMIT 对比，不一致就带明确
信息停下（“push the ported anland before rebuilding”），而不是在外部静默改写。
容器里 `/usr/local/src/anland` 的 `origin` 直接指 `SuperTurtleDev/anland`（经 `gh.monlor.com`
代理），旧源保留为 `origin-sjszero`；移植提交目前只存在这棵树里，推到 `SuperTurtleDev/anland`
即可（推上去之后重建才会把它当成远端内容）。

`anland-rebuild-gamescope` 更新 anland 的方式也随之从硬重置改成 `git merge --ff-only`：远端前进
而本地带着移植提交时只报一行警告并保留本地树（硬重置会把这个提交连同 gamescope 基座 pin 一起
冲掉）。三种语义都实测过：已是最新时 `rc=0`、可快进时 HEAD 前进、分叉时 `rc≠0` 且本地提交与
工作区完好。

### 遗留
- 运行中的 Steam 会话仍是旧二进制，新版本在下次会话启动时生效；本次没有重启会话。
- 有意新增 `mesa-libgbm-devel`（钉 `26.2.6`）与系统级 git 代理、`safe.directory` 配置。
- HDR 的端到端功能（APP 控制 10bit 输出、桌面亮度、内容增益）需 APP 侧触发，不在本次验证范围内；
  本次证明的是代码进入二进制、构建与安装链路完好。

## 2026-11-21 新镜像收尾：单元、TUI 组件、FEX/Waydroid 清理

新编译的 ArmadaOS-Freedom 环境（`20261119.be6fc78`，`/etc/os-release` 里 `ID=armada`）有三个问题，
都在容器内实测后一并修回仓库：

### 1. 两个开机失败单元
| 单元 | 真实原因 | 处理 |
|---|---|---|
| `armada-usb-network.service` | `modprobe: FATAL: Module libcomposite not found in /lib/modules/6.1.25-sjszero` —— 容器里没有内核模块可加载 | mask |
| `armada-steam-bridge-guard.service` | `netlink: cache initialization failed: Invalid argument` + `failed to install the nftables guard (NF_TABLES_INET?)` —— 容器命名空间里建不了 `inet` 表 | mask |

两者都是“依赖真实内核能力”的服务，和 `armada-guestos.service` 同类，进镜像的 mask 列表；
容器内 mask 后要 `systemctl reset-failed` 才会从 `--failed` 里消失。

### 2. TUI 组件改为跟发布包走
镜像原来只从仓库 `COPY` 三个 TUI 文件（`droidspaces-tui.sh`、`install-anland-kde.sh`、`install-mesa.sh`），
比发布包旧一代，且容器里 `/usr/local/sbin` 只有 4 个脚本。现在改成其他模板的同一套机制：
`sync-tui.sh` 下载并校验 `Gold-bug-tui` 发布包（当前 revision `7c148a70`，TUI 1.8），构建把它作为
`droidspaces-tui` build context 传进去，`install-rootfs-tools.sh --tui-dir` 决定装什么。
容器内实测装了 21 个组件（TUI、GPU/视频脚本、6 个 anland 安装器 + `install-anland-desktop`、
mesa/hangover-wine/winefonts、USB 管理器、systemd257、fcitx5、configure-*、`lib/*.sh`）。

`install-rootfs-tools.sh` 只认 `debian|fedora|arch|...`，`ID=armada` 会直接 `die`，因此补上
`armada)` 分支（本仓库与发布流程共用）。

仓库里原本还留着 `scripts/tui/` 的三个旧副本（`droidspaces-tui.sh`、`install-anland-kde.sh`、`install-mesa.sh`），
迁移到发布包后已无任何引用，现已删除。发布包的 `install-mesa` 自己的系统检测仍只按 `ID` 精确匹配，
`ID=armada` 会被判为 `Unsupported system: ArmadaOS-Freedom ...`；该映射由上游提交 `d4e41c3`
（`fix(tui): treat armada* as fedora in system detection`）补上。**在 `Gold-bug-tui` 重建到包含该提交之前，
`ENABLE_mesa_ARG=true` 的构建会在第 12 步失败**。核对办法：发布 manifest 的 `revision=` 应等于或晚于 `d4e41c3`。

构建链只依赖发布包，所以不需要在 Dockerfile 里给 `install-mesa` 打补丁；重发滚动 tag `Gold-bug-tui`
后 `sync-tui.sh` 会自动拿到新脚本。

发布包里的 TUI 不认识 `armada*`，会让所有支持判断落到 “unsupported”。镜像里**不再**打补丁：
容器内 TUI 每次自我更新都会把补丁顶掉，所以这一处改由上游支持（等 TUI 自己把 `armada*`
按 `fedora:44` 处理）。这意味着在补丁落地前，容器里 TUI 的组件动作是灰的，但
`install-rootfs-tools.sh` 已接受 `armada`，镜像本身仍能正常装出全部组件。

### 3. FEX 与 Waydroid 移除，FEX 脚本改接 box64
- 删包：`fex-emu{,-filesystem,-thunks,-utils,-devel}`（`/usr/share/fex-emu` 1.3 GB rootfs）
  与 `waydroid{,-selinux}`；dnf 连带清掉的依赖（lxc、dnsmasq、wget2、gbinder）在容器内确认无人引用。
- 删残留：`/usr/lib64/fex-emu`、`/usr/include/FEXCore`、`/usr/share/guestos`、
  `/usr/share/armada/{fex-profiles.json,waydroid}`、`/var/lib/waydroid`、`armada-guestos-mount`、
  waydroid 的 input/mesa 脚本与桌面项、`waydroid-container.service.d`。
- box64 接手：`armada-control` 的兼容性页原来读写 FEX 预设（`/usr/share/armada/fex-profiles.json`），
  `armada-game-launch` 原来给每个游戏写 FEX 配置（`FEX_APP_CONFIG`）。现在预设换成
  `/usr/share/armada/box64-profiles.json`（default/fast/compatible → `BOX64_DYNAREC_*`），
  启动包装器改为生成 per-game rcfile 并设 `BOX64_RCFILE`——box64 的 rcfile 优先级高于环境变量，
  光导出 `BOX64_DYNAREC_*` 会被系统 rcfile 覆盖。旧键名（`fexProfile`/`fexConfig`）继续兼容。
  实测三种预设生成的 rcfile：`STRONGMEM` 依次 1 / 0 / 2，`SAFEFLAGS` 0 / 0 / 2，
  每游戏 appid 独立成文件（`570.<pid>.box64rc`），旧键名仍可驱动。
- 幂等：`scripts/armada/port-fex-to-box64.py` 检测已打过补丁就跳过；在容器里先把插件还原成
  原始 FEX 版本再跑一遍，产出与手工结果**逐字节相同**，且 `armada-game-launch` 语法编译通过。

### 4. 包策略对齐
`ArmadaOS.Dockerfile` 补上了其他模板都有的包策略：`/etc/rpm/macros.image-language-conf` 写
`%_install_langs all`（否则容器内 dnf 新装的 RPM 会把非 en_US 翻译裁掉，fcitx5 这类中文界面
首当其冲），以及 `max_parallel_downloads=10` / `fastestmirror=True` / `defaultyes=True`。
写法的幂等：先 `grep -qx` 判存在，避免重复追加。

已知但不处理：`pkg-config gbm` 由上游驱动自带的 `/usr/lib64/pkgconfig/gbm.pc` 提供（不属于任何
RPM），容器内重建 gamescope 时会看到 `mesa-libgbm-devel` 未安装却能找到 gbm —— 属驱动侧现状，不动。

## 2026-11-22 StS2 的 RitsuLib / BaseLib 在 box64 下恢复 Harmony

### 现象与事实纠正
StS2（Steam AppID `2868840`）在 box64 下启动时，RitsuLib 的 Harmony patch 曾大批失败。此前「.NET `Process.Modules` 可能走 `dl_iterate_phdr`」的推断有误；直接核对 .NET 9.0.7 源码后确认，Linux 实现调用 `ParseMapsModules`，通过 `File.ReadLines("/proc/self/maps")` 解析进程映射。枚举器要求映射行同时具有 pathname 和包含 `r`、`x` 的权限；box64 旧版对匿名 ELF 段没有可供模块发现的 pathname。

### 修复
- 新增 `scripts/armada/box64/patches/proc-self-maps.patch`：重写映射快照生成，给命中的匿名 ELF load segment 标注完整 `h->path`；在 box64 的 maps 文件打开包装路径返回该快照。
- `box64-armada.spec` 升至 Release 2 并应用补丁；`build-rpm.sh` 纳入 patch 文件。`build-box64.sh` 增加幂等补丁应用、检查补丁文件及 Dockerfile 内置 patch 路径回退；`ArmadaOS.Dockerfile` 复制补丁并传给构建脚本。
- 移除 `box64-run` 中无效的全大写 `MONOMOD_JITPATH` / `MONOMOD_JIT_PATH` 注入。此次验证不改 RitsuLib、BaseLib 或游戏文件。

### 实测证据
- 独立 .NET 9.0.7 x64 `Process.Modules` 对照：旧 box64 返回码 1，`NAMED_CODE=False JIT_MODULES=0`；新 RPM 解出的 box64 返回码 0，maps 有带完整路径的 `r-xp` 段，`NAMED_CODE=True JIT_MODULES=1`。
- 用新二进制在现有 Xvfb `:99` 离屏复现 150.9 秒；到观察限时游戏仍存活，退出信号是验证器随后清理时发出的 SIGTERM（`process_exit=-15`，非启动崩溃）。MonoMod 日志有 `Got jit path: .../libclrjit.so` 1 次，`was not loaded in this process` 0 次。
- RitsuLib 0.6.15 的 436 个核心 patch 全部应用（0 failed）；BaseLib 3.4.8 报 `Applied 286 patches successfully, 0 failed`；日志出现 `Loaded 3 mods (3 total)` 与主菜单加载完成；此轮游戏日志 `[Critical]` 数为 0。
- RPM `box64-armada-0.4.4-2.fc44.aarch64.rpm`：16,745,876 字节，SHA-256 `a8f0c381b97abe3fd1a79aa2e6b35a8dd68285efb4dbf35ab58f979e75b95ad9`，`rpm -K` 摘要确定；其中 box64 运行横幅确认 v0.4.4 dynarec。`bash -n`、`git diff --check` 均通过。

### 边界与未验证项
这次验证使用 RPM 解包的独立 box64，不代表已替换系统 `/usr/bin/box64`；容器当前仍由 update-alternatives 指向旧 `/usr/local/libexec/box64/box64-0.4.4`。系统 RPM 安装需要管理员授权，本轮未安装，也未重启 Steam / 图形会话；需在容器执行 `sudo dnf install --nogpgcheck /home/Gold/Droidspaces-rootfs-KDE-builder/artifacts/box64-armada-0.4.4-2.fc44.aarch64.rpm` 后做用户正常 Steam 启动确认。本次离屏测试设置了独立 `XDG_DATA_HOME`，但借用运行中的 Steam 客户端；日志出现 cloud-save 同步提示，未据此声称 Steam Cloud 端到端隔离已验证。构建镜像尚未重建，改动未 commit / push；仓库状态仍为本地未提交改动。

## 2026-11-24 32 位 box64、FEX 接入镜像、binfmt 单一真源

- **box64 开 BOX32**：`build-box64.sh` 加 `-DBOX32=ON` 与补丁 `box32-sched-cpualloc.patch`（补 `__sched_cpualloc/__sched_cpufree`，否则 32 位 guest 的 PLT resolver 直接 abort），spec 同步。
- **补丁目录是唯一真源**：镜像曾只 COPY 一个 `.patch`、循环却按文件名 glob，导致 `box32` 补丁在镜像里从不应用。现在 COPY 整个 `patches/`，脚本用 `PATCH_DIR`（脚本目录 → `/usr/local/share/armada/box64` 回退）。
- **binfmt 条目单一真源**：新增 `box64-binfmt.conf`（x86 + x86-64），由 `build-box64.sh` 装到 `/usr/lib/binfmt.d/`，`box64-binfmt` 单元、镜像、RPM 都读同一份；开机只注册 x86-64 的老问题随之消失。
- **FEX 接入镜像**（Dockerfile 第 8f 节）：`scripts/armada/fex` → `/usr/local/libexec/fex`，跑 `build-fex.sh --install --thunks` + `install-x86-64-libs.sh`，装 `/usr/local/bin/steam-fex`，清 `/var/tmp` 临时树。
- **不再提供 FEX 兼容层**：删掉 FEX 的 `compatibilitytool.vdf` / `toolmanifest.vdf` / `fex-run`。FEX 只负责 Steam 本体和 x86 图形测试；`armada-game-launch` 仅在 `ARMADA_X86_TOOL=fex` 时才走 FEX 层，并把选择打到 stderr。
- **审查修正**：`fex-binfmt` 与 `box64-binfmt` 改为按 interpreter 注销（原名列表漏了遗留的 `box64`）；`install-zink.sh` 的 mesa/llvm soname 改 glob（原本写死 26.0.3/22.1，镜像升级即挂）、结束清理 `/var/tmp`；`fex-deps.py` 缺 `readelf` 时报错而非输出 COMPLETE；`build-fex.sh` 补丁循环加空目录保护并清理旧的 `/usr/local/lib/binfmt.d/FEX-*.conf`。

## 2026-12-01 默认预装 Armada Compat 容器版

### 现象与取证

构建仓库基线为 `1b0f21f`，修改前工作区干净。运行容器为 ArmadaOS-Freedom 44、`aarch64`，维护用户 Gold（UID/GID `1001:1001`）。`/usr/share/decky-plugins` 只有 `DeckyClash`、`armada-control`、`armada-store` 和 `uu-accelerator`；Gold 的 `~/homebrew/plugins/armada-compat/package.json` 则是手工安装的 `0.0.0-dev`。已有安装不能证明镜像自带该插件。

`/usr/lib/decky-loader/armada-decky-sync` 使用 `src=/usr/share/decky-plugins`，调用 `armada-plugin-seed.py` 同步到构建用户的 `~/homebrew/plugins`。`configure-armada-decky.py` 已支持替换用户名，因此无需增加新的开机服务或硬编码 Gold 的安装目录。

### 仓库改动

- 新增 `scripts/armada/configure/install-armada-compat.py`，获取公开 Release `sjszero/armada-compat/v0.0.1` 的 `armada-compat-ds.zip`。固定 SHA256 为 `f9b082982be5e3abd46ae56e6e4aad711bc1ab2106f4a11401fa07bdc402c26c`；构建时检查归档摘要、包名、版本及完整文件清单，拒绝错误包、符号链接与目录穿越，校验失败返回非零。
- 在 `ArmadaOS.Dockerfile` 第 13 节预置 `/usr/share/decky-plugins/armada-compat`。目录统一为 `0755`、文件为 `0644`；相同内容重复执行不变，已有不同内容拒绝覆盖。步骤位于原生编译之后，更新插件时可复用编译缓存。首次启动复用现有 Decky 同步机制。
- `ARMADA_COMPAT_RELEASE_BASE_URL` 构建参数可指定 Release 镜像下载源，仍要求同一个固定 SHA256；安装器的 `--archive` 可使用已缓存的发布 ZIP。升级时须同时更新安装器中的版本与摘要。
- 中英文项目说明补充默认内置版本、容器版资产及首次启动安装路径。

### 容器侧实测

使用 `~/.cache/armada-compat-builder-validation/` 下的隔离目录运行安装器和容器中现有的 `armada-plugin-seed.py`，共 **12 项检查通过**：安装所得 **30 个文件**与发布包逐字节相同，容器版标识与权限正确；重复安装不改变 inode/mtime；原生版 ZIP、损坏 ZIP、已有不同内容和符号链接目标均以非零退出；包内 Python 模块可编译；Gold 和自定义用户 DeckyProbe 的首次同步、重复同步与本地修改保留通过；较新安装版本保留；现有 Decky 配置的自定义用户名通过；新增 Dockerfile RUN 块通过 Bash 语法和 ShellCheck error 级检查。检查报告保存在 `~/.cache/armada-compat-builder-validation/validation-report.json`。

实际联网安装也已执行：本机直连 GitHub 下载超时并以非零退出；改用 `https://gh.monlor.com/https://github.com/sjszero/armada-compat/releases/download` 后下载并安装成功（返回码 `0`），固定 SHA256 校验通过，安装目录位于上述缓存目录的 `network-root/usr/share/decky-plugins/armada-compat`。构建默认仍使用 GitHub 官方地址，网络受限时可显式覆盖下载基址。

### 未验证范围

本轮只验证隔离目录中的安装及真实同步 helper，没有替换运行中的 `0.0.0-dev`，也没有重启 Decky、Steam 或图形会话。完整 ArmadaOS RootFS 尚未重建，首次冷启动及 Decky 中的 UI 加载仍待新镜像实测；当前容器的 rootless Podman 因 `newuidmap: Operation not permitted` 无法启动。仓库改动尚未 commit / push。


## 2026-12-03 将 ~/anland 内容同步到 legacy 并重建 Gamescope

### 现象与处理

此前把 `/usr/local/src/anland` 切到了 `sjs`，与“保留 legacy 分支、按 `~/anland` 更新内容”的要求不符。已恢复 `legacy` 分支，HEAD 仍为 `dfa23cd2dc8a132148e8ab053c762dde2454884b`，把索引和工作树同步到 `~/anland` 的树 `67684c9b419f34db9c2cf7137b4ff935367d74f4`。当前变更为 254 个文件（+18,277/−6,553），留在暂存区，未提交。

### 构建障碍与绕行

镜像助手的 DNF 依赖安装被 `exclude=...mesa*` 阻挡：`wlroots0.18-devel` 依赖 `pkgconfig(gbm)`，而 GBM 开发包被排除。直接清除排除会选择升级 Mesa 图形运行时，因此没有执行该方案。经 `--assumeno` 核对，把 Mesa GBM、PipeWire 和 dav1d 开发包固定到与现有运行库匹配的版本后，事务新增 45 个包、升级现存包 0 个。安装前后 `/usr/bin/gamescope` 及 GBM/EGL/GL 运行库 SHA-256 均未变化；安装的 45 个新包中，构建后用 `rpm -e --test` 验证并移除了 `mesa-libgbm-devel` 与 `wlroots0.18-devel`，随后恢复原镜像私有 GBM 开发文件，`pkg-config --modversion gbm` 仍为 `27.0.0-devel`。其余构建依赖保留在容器内。

### 实测结果

用缓存内已校验的 Gamescope `afd6eac`、Terra 配方 `23ec8c9` 和 Armada 补丁集 `be6fc78`，以普通 Gold 用户运行 `producers/gamescope/ArmadaOS_v5/build.sh`。aarch64 构建使用 8 个并行任务，320 秒结束，748 个 Ninja 目标完成；Meson 测试 80/80 通过，RPM 摘要校验通过。已安装 `terra-gamescope`、`terra-gamescope-libs` 和 `terra-gamescope-anland-session`，版本均为 `1:3.16.31^1-1.fc44.armada.anland.aarch64`。`gamescope --help` 包含 `anland`，`/usr/bin/gamescope` 为 aarch64 ELF，`ldd` 未报告缺失库。

### 边界与未验证项

安装后原 gamescope PID 640 仍在运行，`/proc/640/exe` 显示旧映像已删除；没有自动重启游戏会话，故新二进制尚未经过真实图形会话回归。没有重建 ArmadaOS 镜像。Anland 254 文件改动尚未提交；为保持与 `~/anland` 完全一致，没有清理同步内容中的格式问题，`git diff --cached --check` 对两份 denial 补丁的 EOF 空行及 Gamescope 补丁的尾随空格/缩进给出警告。builder 仓库除本文外没有 Anland/Dockerfile 持久化改动，既有 box64 未提交变更未动。RPM 与完整构建日志保存在 Gold 的 `~/.cache/anland-gamescope-armada/`。

## 2026-12-04 上轮 Anland 提交与 Gamescope 状态补记
上一节记录的是当时的未提交状态。本日复核 `/usr/local/src/anland` 的 `legacy` 已创建本地提交 `61bfe90e214f58fc6ed5ae20d6652f1e8aea817a`（与 `~/anland` 的树一致），未 push。最新 `pgrep -a -x gamescope` 返回码为 `1`，当前没有 Gamescope 进程，不能继续沿用旧 PID 640 的状态，也不能据此声称新二进制已经过图形会话回归。

## 2026-12-04 跟进 Freedom thunk、Control v2 与 Steam 桌面修复
### 现象
对照 `~/armadaos-freedom` 的 `main@06d4485c` 和用户刚更新的 `decky/freedom-control@b1bfe7caa3b7b1320d5ad3c1d341555dea3f08dc`，发现 builder 的旧转换脚本会删除新版 Steam thunk 数据库辅助函数，却保留启动时调用；Control v2 改为内联加载 FEX profiles 后，旧 config 锚点也不再匹配。Armada Compat 的工具校验则一律要求 `proton` 文件，会误报使用 Lepton、FEX、box64 自有启动器的合法工具。

### 取证
- Freedom `22d322c6` 增加 `armada_fex_thunks.py`、thunk overlays 契约和启动器的 Steam thunk DB 初始化；`a75d1d1a` 增加 ARM Steam 的 XRandR preload 及 arm64 overlay tmpfiles 配置。
- 旧转换器处理最新启动器后，复现 `THUNK_DB_DEFINITION=False`、`THUNK_DB_CALL=True`；对新 Control 完整转换还复现 6 项 config 锚点计数为 0。
- Control v2 使用 `fex_profile_labels(load_fex_contract())`，并保留 `build_initial_config`、`build_profiles_config`、`build_device_config`、`build_experimental_config`、`build_about_config` 和 `build_config` 六个 API。
- 当前容器系统启动器尚不含本轮同步的 XRandR preload；没有把隔离目录中的验证结果当成已部署结果。源仓库的子模块 gitlink 差异属于用户的更新，本轮未改动源仓库或该子模块。

### 根因
启动器转换使用从 `load_fex_contract` 到 `cache_dir` 的跨函数范围正则；上游插入其中的新辅助函数被一起删除。Control v2 去掉独立的 `fex_contract` 局部变量并调整导入项，导致旧版字符串锚点失配。Compat 的 `proton` 文件名判断则把 Proton 的惯例误当作全部 Steam compatibility tools 的通用契约。

### 修复
- `scripts/armada/port-fex-to-box64.py`：使用 AST 精确替换指定顶层函数，保留新 thunk helpers；遇到缺失、重名或意外插入函数即失败。config 兼容旧版与 Control v2 两种结构，保留 factory-default / lazy-section API。先在 staging 完成全部转换及 Python / JSON 校验，再回拷目标；锚点失配不回写原文件。
- `~/armada-compat/py_modules/armada_compat/tools.py`：依据 `toolmanifest.vdf` 的 `commandline` 检查真正的相对启动器路径、文件和执行位；拒绝非法路径、目录穿越和未展开的启动器占位符。只检查、不执行；无 manifest 的旧 Proton 归档保留兼容路径。新增 `tests/test_tool_manifests.py` 的 9 项回归测试。
- 新增 `scripts/armada/configure/patch-armada-steam-desktop.py`，在唯一锚点插入 XRandR preload，保留继承的 `LD_PRELOAD`；已有完整上游修复不改写，缺失 / 重复锚点、残缺 / 重复修复块均拒绝。Dockerfile 在 Steam runtime 修复之后调用该脚本并检查 Bash 语法。
- 新增 `scripts/etc/user-tmpfiles.d/armada-steam-overlay-arm64.conf`，与 Freedom 上游逐字节一致，并复制到镜像的 `/usr/share/user-tmpfiles.d/`。
- 新增 builder 的 `tests/test_armada_upstream_sync.py`，可通过 `python3 -m unittest discover -s tests -v` 独立运行 10 项离线回归测试。保留本轮开始前已有的 box64、Dockerfile 与维护文档改动；原始非文档 diff 的 `git apply --reverse --check` 通过；追加条目前的维护文档全文以前缀比对确认保留。
- 容器侧只在 Gold 的 `~/.cache/armada-repo-optimization/` 隔离目录验证补丁和完整转换，真实 compatibility tools 只读检查；未修改运行中的系统启动器、Decky 插件或服务。为构建验证安装的 Node.js 22 / npm 留在容器内。

### 实测结果
- Armada Compat：206 项 Python 测试、56 项 Node 测试全部通过；TypeScript 检查、Rollup 构建、安装边界审计和开发包打包 / 包内容校验均返回 0。开发包为 `~/armada-compat/artifacts/armada-compat-dev.zip`（33 文件，446496 字节，SHA-256 `05788f4cfeaf9dd6b2dcd99bfdec9d96a764aaa624906796ffb4b6018add1a7b`），未部署。
- 使用新 freedom-control 的实际构建产物完整转换，首次及第二次返回码均为 0；7 个目标文件哈希与修改时间在第二次运行均不变。`thunk_settings`、`steam_fex_tool`、`install_steam_thunk_db` 的 AST 与上游一致，DB 初始化调用仍存在，六个 config API 均保留，转换后的 dist 通过 `node --check`。
- 故意破坏最新 config 的 profile 锚点，完整转换返回 1；7 个目标文件的内容及缺失状态均不变。builder 的 10 项回归测试通过，另覆盖缺锚点、重复锚点、残缺块、重复块及额外 marker 五种反例，均返回非零且不改原文件。
- 真实旧版 Steam 启动器的隔离副本成功打补丁；第二次运行内容及 mtime 不变；对已有修复的上游启动器不改写。补丁后脚本通过 `bash -n` 和 ShellCheck error 级检查；新 Dockerfile RUN 块通过 Bash 语法和显式指定 Bash 的 ShellCheck 检查。5 个新增 / 修改 Python 文件通过 `py_compile`，两仓库 `git diff --check` 通过。
- 当前容器 6 个工具目录只读校验均无 launcher findings：`box64-armada`、`lepton-armada`、`proton-cachyos-11.0-arm64`、`DroidDeck-Proton 11-14.1`、`armada-cachyos-cachyos-11.0-20261125-nightly-805780853`、`armada-geproton-GE-Proton11-15-807189135`。该结果仅证明启动器清单检查通过，不代表外部工具具有插件管理台账或完整性哈希证明。
- 日志、JSON 报告及 fixtures 位于 `~/.cache/armada-repo-optimization/`，重点为 `final-tests.json`、`builder-final-validation.json`、`full-port-final-report.json`、`live-tool-findings.json`。

### 仍未验证的部分
未重建 RootFS / Podman 镜像，未部署上述 Steam 修复或开发版插件，也未重启 Steam、Decky 或图形会话。XRandR 热插拔、桌面 Vulkan overlay、真实游戏 thunk DB 写入和新版 Control 的 Decky UI 仍需部署后验证；构建和语法检查不等于这些运行场景已通过。builder 继续使用原来固定版本和摘要的 Armada Compat ds 发布资产，本轮未替换该发布资产，也未同步独立 ds worktree；开发包不是容器版发布物。两目标仓库本轮修改均未 commit / push。

## 2026-12-04 编译部署、Steam 重启与杀戮尖塔 2 实测

### 现象与本轮范围
用户要求先编译、部署、重启 Steam，再使用《杀戮尖塔 2》（Slay the Spire 2，AppID `2868840`）尽可能覆盖运行测试。上一节的“未部署、未重启”描述只代表上一轮状态：本轮已实际构建两套插件、部署系统文件及插件，并重启 Steam 游戏模式会话。完整 RootFS 镜像仍未重建，不能把插件构建与系统镜像构建混为一谈。

### 取证与构建
- 容器身份：`Gold` / UID `1001`，hostname `ArmadaOS`，`ID=armada`、`VERSION_ID=44`，`/run/systemd/container=droidspaces`。Gold 的真实 home 为 `/var/home/Gold`。
- Freedom Control `0.4.3`：实际执行 Rollup 构建，命令返回 `0`，总耗时约 `11.56s`；`control-tests.log` 记录 Node 测试 `162/162` 通过，另有 i18n、TF integration、touch integration 检查通过。
- Armada Compat `0.0.1` 开发构建：实际执行 Rollup 构建，命令返回 `0`，总耗时约 `6.52s`；本轮 `compat-tests.log` 记录 Python `190/190`、Node `56/56` 通过，TypeScript 检查返回 `0`。以上是本轮日志中的测试数量，不与上一轮不同运行记录合并计数。
- `deployment-record.json` 记录部署时间 `13:13:20–13:13:22 +08:00`：9 个系统文件、4 个插件目录。收尾重新校验 9 个系统文件 SHA-256 全部匹配；Control 每目录核对 44 个文件、Compat 每目录核对 31 个文件，4 个目录均无差异（不计运行生成的 Python 缓存）。
- `post-test-system-errors.json`：实际读取 `13:22–13:49` system journal，返回 `0`，扫描 10,511 行，没有匹配到 `out of memory`、`oom-kill`、`killed process`、`segfault` 或 `Disposable not registered`。这只是该时间窗口的日志结果，不足以解释首轮退出原因。

### 部署与仓库两条线
- **容器已部署**：`launch-steam`、`armada-game-launch`、`armada-control`、`armada_fex_thunks.py`、`fex-thunk-overlays.json`、game-tweaks / box64-profiles / fex-profiles 三份默认契约，以及 arm64 overlay tmpfiles 配置；Control 和 Compat 同时更新 `/usr/share/decky-plugins/` 的预置目录与 Gold 的 `homebrew/plugins/` 活跃目录。部署前备份完整保留在证据目录的 `backup-before-deploy/`。
- **仓库已保留**：上一节的转换器、Steam 补丁、tmpfiles、工具 manifest 校验与回归测试改动；本轮追加维护记录，没有自行 commit / push，也没有覆盖原有 box64 等未提交改动。
- **仓库固化仍有缺口**：新增 thunk helper、overlays 契约、新版 `armada-game-launch` 源码和 Control v2 构建产物，尚未全部成为 builder 的独立固定输入。转换器支持新输入，不等于当前基础镜像已提供新输入。builder 的 Compat 安装仍固定原来的 ds 发布资产，不能复现当前容器所部署的开发构建；本轮也未同步独立 ds worktree。

### 游戏实际运行结果
以下为启动、资源加载与主菜单驻留测试，**不是战斗流程或帧率基准测试**。

| 轮次 | 预设与进程 | 时间及结论 |
|---|---|---|
| 第 1 轮 | `fast`，游戏 PID `69715` | Steam 在 `13:23:27–28` 创建进程，`13:24:36` 退出，存活约 68 秒；日志到达主菜单并完成资源加载，Steam 记录退出码 `-1`。退出原因未查明，不能记为通过。启动前还进行了约 69 秒 Vulkan shader 处理。 |
| 第 2 轮 | `fast`，游戏 PID `71130` | `13:26:26–13:37:25`，约 10 分 59 秒，持续运行至测试主动调用 `TerminateApp`；期间并发进行插件 RPC、QAM 操作和配置写往返。主菜单日志用时约 `54,536ms`，资源加载完成。 |
| 第 3 轮 | 游戏级临时 `default`，PID `76125` | 进程于 `13:38:32–33` 创建，`13:47:48` 经测试主动终止，约 9 分 15 秒；主菜单 `60,960ms`，Common 资源 823 项 / `14,516ms`，资源加载完成。结束前进程 CPU 约 `110%`、RSS `2,067,356 KiB`。 |

- 实际启动链：`armada-game-launch → steam-launch-wrapper / pw-audio-namespace → reaper → box64-run → /usr/bin/box64 → SlayTheSpire2`。这是 x86-64 Linux 版游戏经 box64 运行，不是已验证的 Windows / Proton 路径。
- 运行时 `/proc` 取证确认 `DISPLAY=:1`、`BOX64_RCFILE` 指向该次启动的游戏级 rc，`libvulkan_freedreno.so` / Turnip 已映射；Godot 日志识别 `Turnip Adreno 750`、Vulkan `1.4.363`，显示尺寸 `2480×1116`、刷新率 `119.89Hz`。刷新率不等于实测游戏 FPS。
- 第二轮 rc 确认 `fast` 的 `STRONGMEM=0`、`BIGBLOCK=3` 等设置；第三轮 rc 确认 `default` 的 `STRONGMEM=1`、`SAFEFLAGS=0`，没有 fast 专属 BIGBLOCK / FASTNAN / FASTROUND / X87DOUBLE 覆盖。不能仅凭环境中的 `STRONGMEM=1` 判断 fast 未生效；此启动链的 rc 优先级高于环境。
- `.NET` 四项既有保护在实际游戏进程中均存在：`DOTNET_GCHeapHardLimit=0x20000000`、`DOTNET_GCgen0size=0x4000000`、`DOTNET_gcServer=0`、`DOTNET_gcConcurrent=0`。第二轮观测 RSS 约 2.1GB、CPU 约 100–141%，温度 RPC 返回约 40°C；这些不是锁频条件下的 A/B 性能结论。
- 第三轮 stdout 捕获到 Sentry 扩展加载失败和 `csharp_interop_is_main_thread` 的 `EntryPointNotFoundException`；随后 Steamworks 初始化成功，游戏继续到达主菜单并稳定运行，故这些报错在本轮不是致命退出点。Steam overlay 的异架构 preload 告警也有保留，未据此判为游戏崩溃。

### 插件 RPC、UI 与配置写验证
- `rpc-modern-*.json` 10 项、`rpc-extra-*.json` 14 项，共 24 项检查符合预期，包含无效 AppID 负例（`ok:false`，不是把负例当成功诊断）。覆盖初始 / profiles / 完整 / 设备 / 实验 / about 配置、已安装游戏、兼容性状态、触摸、显示方向、温度、风扇、RGB、TF、bootstrap、游戏诊断、组件、任务、内存和恢复查询。
- 实际 Decky modern RPC 调用为 `DeckyBackend.call('loader/call_plugin_method', plugin, method, ...args)`；legacy 方法被禁用，传单个参数数组也不符合该路由契约。探索时的失败日志仍保留，不计入已通过检查。
- Control 游戏编辑页实测显示 `box64 (Armada)`、FEX 快速、box64 快速和高级设置，证明 v2 内联 profiles 数据到 UI 的链路可用。Compat 的工具、组件、日志、内存四页实际打开并取证；bootstrap 列出 6 个工具，工具 manifest 检查不再错误要求所有工具都含 `proton` 文件。
- Compat 内存页收尾显示系统可用约 `13.7 / 15.0 GiB`、Steam PSS 约 `723 MiB` / 9 个进程、PSI avg10 `0%`；只观察既有轻量界面与自动回收状态，没有为测试切换策略或执行实验性手动回收。
- `patch_tweaks` 已实际执行设值与 remove 往返；第三轮临时 `games.2868840.box64Profile=default` 也已清除。`/etc/armada/game-tweaks.json` 与测试前备份字节级一致。
- Steam 启动选项已恢复为 `/usr/libexec/armada/armada-game-launch %command%`，经 `RegisterForAppDetails` 回调和 Compat `diagnose_game` 再读确认；持久化 localconfig 中不再有临时 stdout 重定向。`third-game-state.json` 的 `restorePending=false`。

### 已确认但尚未修复的问题
`third-game-stdout.log` 中的 `session daemon unavailable: [Errno 13] Permission denied` 已独立复现：`/run/armada/session.sock` 为 `root:armada` / `0660`（gid `1000`），Gold 的 supplementary groups 不含 `1000`，以 Gold 直接连接返回 `PermissionError(13)`。部署前备份中的绑定语句同样是 `bind_socket(SESSION_SOCKET, 0o660, group="armada")`，因此有证据说明该硬编码不是本轮新引入的。

该拒绝发生在启动器通知性能 daemon 的环节；游戏仍然能够启动，但负 nice、scheduler 和 gamescope overrides 等由 daemon 应用的路径不能记为通过。本轮没有通过放宽 socket 到 world-writable、修改用户组或再次重启会话来掩盖问题；需要后续做自定义会话账号的容器与 builder 双线修复。证据为 `session-daemon-permission-evidence.json`。

### 收尾状态与仍未验证的部分
- 三轮测试进程均已退出，第三轮为主动终止；QAM 已关闭，Steam 留在运行状态。`gamescope-session-plus@steam.service`：`active/running`、MainPID `64234`、`NRestarts=0`；Decky PID `63705`、Control PID `63702` 均 active、`NRestarts=0`。
- 未重建完整 RootFS / Podman 镜像；当前 rootless Podman 的 `newuidmap: Operation not permitted` 限制仍在，不能宣称镜像构建通过。上述四项新输入的 builder 固化缺口和 Compat ds 发布资产差异仍待处理。
- 未取得可信的游戏画面像素或 FPS：CDP 截图只覆盖 Steam UI；X11 抓取所得游戏帧极暗，原因未证实；gamescopectl 截图未产出文件；按 gamescope-control v7 编译的监控客户端可运行，但性能请求未收到统计事件。进程、日志、窗口属性和 compositor 焦点证明不能替代实际画面与帧率验证。
- 未验证游戏内战斗 / 完整游玩、手柄实机操作、XRandR 物理热插拔、桌面 Vulkan overlay、FEX / Windows Proton 游戏路径和 thunk DB 真实写入。StS2 使用 box64 工具，Steam thunk DB 初始化在该路径为预期 no-op。
- 未调用会改变真实硬件或系统状态的风扇、RGB、调频、调度等写 RPC；未测试 UU 加速器、Armada Store、Decky Clash 三个非本轮插件。已确认的 session daemon 权限问题也仍未修复。
- 证据、构建日志、部署前备份及 UI 截图统一保存在 `~/.cache/armada-repo-optimization/deploy-test/`，入口为 `final-verification.json`、`deployment-record.json`、`third-game-state.json`、`all-game-rounds-gameprocess_log.txt` 与本文对应的 `deploy-test-report.md`。两仓库均未 commit / push。

## 2026-12-04 收尾修复：会话 socket、StS2 稳定预设与 builder 固定输入

用户授权“除了镜像构建其他问题都处理”。本节承接上一节的三个未关闭问题，记录修复后的当前状态；上一节的未修复结论只代表当时。完整 RootFS / Podman 镜像没有重建，两仓库均未 commit / push。

### 会话 socket 与性能应用链

- 新增 `scripts/armada/configure/patch-armada-session-socket.py`，绑定组取 `ARMADA_SESSION_USER` 对应账号的主组，`SO_PEERCRED` 只接受该账号的 UID，并继续拒绝 root。容器已部署并重启 `armada-control`：socket 现在是 `root:Gold`（gid `1001`）/ `0660`；Gold 直连成功，root 被拒绝，gamescope 会话没有重启。补丁与 Dockerfile 接线均已保留，坏锚点和半补丁负例必须失败且不改文件。
- 另查明 `armada-powerd.service` 在容器中被 mask，原 `perf_tick → armada_perf.apply_gamescope` 没有执行者。新增 `armada-container-perf.py` 与 systemd unit：仅在 Droidspaces 容器执行，每秒应用一次现有性能状态。容器已启用该服务，builder 已挂接 COPY、chmod 与 enable。
- 实测由 Gold 经 session socket 发起配置重应用：gamescope nice / affinity 从 `-20 / 0-7` 改为 `-5 / 6,7`，再恢复为 `-20 / 0-7`；配置文件在往返后字节级还原。启动游戏时 `perf-state.json` 的 override PID 也随启动更新，证明启动器通知链已接通。
- 宿主未提供 `/sys/kernel/sched_ext`，因此 cosmos / lavd 调度器无法在本容器生效；服务对此记录警告。nice 与 CPU 亲和性实测通过不等于 sched_ext 已通过。

### 首轮提前退出的复现与修复

- `fast` 复测在约 64 秒时再次退出，stdout 捕获到 `System.ArgumentException: Disposable not registered (Parameter 'weakReference')`，调用栈经过 `Godot.DisposablesTracker.UnregisterDisposable → Godot.Variant.Disposer.Finalize → System.GC.RunFinalizers`。退出发生在主菜单资源加载完成后、Common 资源预载期间，与此前约 68 秒退出的时序相符。
- 改用游戏级 `default` 后，对照轮稳定运行 336 秒并完成 Common 预载；最终持久化配置轮于 `14:33:33–14:44:38 +08:00` 运行 665 秒，Common 823 项预载耗时 `14,497ms`，没有上述异常，由测试主动终止。终止前 `14:43:28` 的稳定采样覆盖 595 秒。测试结束时已确认游戏及其跟踪进程退出。
- 新增 `configure-sts2-stability.py`，为没有显式游戏级预设的 AppID `2868840` 初始化 `box64Profile=default`，保留全局 `fast`、其他游戏及用户显式选择；同时处理 `/usr/share/armada/game-tweaks.json` 和 `/etc/armada/game-tweaks.json`。容器已应用，Freedom Control `get_config` 与 Compat `diagnose_game` 均读到该设置。
- 证据支持 `fast` 预设组合相关的 Godot/.NET 终结器崩溃；本轮没有逐项隔离 STRONGMEM、BIGBLOCK 等单个参数，不能把一个参数单独记作已证明的根因。该修复是游戏级稳定性规避，不代表所有 fast 游戏均有同样问题。
- Steam 启动选项已恢复为 `/usr/libexec/armada/armada-game-launch %command%`；Steam `RegisterForAppDetails` 与 Compat 读取持久化 localconfig 均确认不再包含测试 stdout 重定向，`game-fixed-state.json` 的 `restorePending=false`。持久化的游戏级 default 是本轮修复，按设计保留。

### builder 固定输入与可重放验证

- 新增 `scripts/armada/pinned-inputs/` 三套输入包：runtime 9 文件、Control 44 文件、Compat 31 文件；每套包含 `payload.zip` 和 `lock.json`，记录上游来源 / commit / 构建信息、压缩包摘要、逐文件 SHA-256 与安装权限。Compat 记录实测开发构建的源码差异摘要，未将其标作上游正式发布物。
- 新增 `install-pinned-armada.py`，先完整校验摘要、成员类型、路径白名单和目的地，再安装；插件整目录替换以清除陈旧文件，普通文件原子替换。坏包、坏摘要、路径穿越、意外目的地与 symlink 目的地均有拒绝且零写入负例。
- Dockerfile 在转换器前安装 runtime / Control 固定输入，Compat 段改装固定开发构建，替代旧 sjszero v0.0.1 下载；同时接入 socket 补丁、StS2 稳定配置与容器性能服务。另将 16 处既有 RUN 续行链内注释上移到 RUN 之前。
- 隔离目录重放固定输入、转换器及适配器后，88 个文件与容器对应文件逐字节一致；收尾还核对安装权限并对齐 shell hook 与 perf helper 的执行位。重复运行四个适配器均不再改写。该重放覆盖文件安装与适配逻辑，没有验证完整镜像构建或首启 systemd 顺序。

### 校验与证据

- builder 回归测试 `24/24` 通过；Dockerfile 58 个 RUN 块全部通过 `bash -n`，5 个改动块通过 ShellCheck error 级检查，新增 unit 通过 `systemd-analyze verify`；两仓库 `git diff --check` 通过。
- 证据位于 `~/.cache/armada-repo-optimization/deploy-test/followup/`：`socket-live-verification.json`、`game-fast-stdout.log`、`game-default-stop.json`、`game-fixed-stop.json`、`game-fixed-state.json`、`perf-roundtrip-verification.json`、`builder-repro-verification.json`、`source-validation.json`、`final-live-state.json` 及 RPC 复验 JSON。入口报告 `final-verification.json` 已更新，完整仓库状态另存 `followup/git-status.txt`。
- 未重建镜像（按用户排除范围，rootless Podman 的 newuidmap 限制仍在）；本轮覆盖启动、资源加载、主菜单驻留和配置链路，未取得可信 FPS / 游戏画面取证，也未把战斗流程、实机手柄、物理热插拔或其他兼容层路径记为通过。

## 2026-12-04 正式版收敛：Compat 双分支 v0.0.2 与 builder 固定来源

用户本轮明确授权为 builder 及 Compat 的两个分支创建提交。此前条目中的“未 commit / push”描述的是当时状态；本轮创建本地提交，未推送远端。

### 版本与来源

- Compat `main` 面向原生 ArmadaOS，正式版提交 `7bbbe36f117bd418f0f2fcd678dca725ea48443b`；`ds` 面向 Droidspaces，正式版提交 `f81a42bb9ee4a50a6360f34b4502df3513e2c870`。两分支统一版本 `0.0.2`、后端 `BUILD_STATE=release`、启动器 manifest 检查、确定性打包与发布校验，保留各自 Steam 路径和工具注册方式。
- 原生包 `armada-compat-v0.0.2.zip`，SHA-256 `09db6e7e6f8c7295e54be18370edd5b58d15a4c145c062f0e53fa0bfab28b7a2`；容器包 `armada-compat-ds-v0.0.2.zip`，SHA-256 `8853fa9609a4e24f429ec0b86e334f2adb5b3932477d173ea4591e0c1d173034`。两包均通过重打包确定性和 SHA256SUMS 校验。
- builder 的 Compat 固定输入由前节的 31 文件开发包切换为 `ds` 正式包的全部 32 文件，新增文件为 `CHANGELOG.md`。`compat/lock.json` 记录不可变提交、平台、版本、原始正式 ZIP 摘要及重放 ZIP 摘要；重放 ZIP SHA-256 为 `10eaad0ef04882f93696e040b24d57777721899aca746613f4e554346a69d98c`。转换只替换安装前缀，不改正式包成员内容。
- Dockerfile 第 13 段使用该固定输入，并在构建期断言 `release / 0.0.2 / droidspaces`；固定输入说明和原有数量回归断言同步更新。runtime / Control 的已实测来源保持不变。

### 本轮验证

- 两分支七项软件门禁通过：main 为 Python 213 项、Node 56 项；ds 为 Python 197 项、Node 56 项。包括类型检查、测试、安装审计、依赖审计、前端构建、正式打包和逐文件发布校验。
- builder 回归测试 `24/24` 通过。新的隔离根重放 runtime、Control、Compat 及 box64 / 桌面 / socket / Steam / StS2 适配器，生成 89 个文件；重复执行适配器后，内容、权限和 mtime 均不变。Compat 正式包 32 个成员的内容及安装权限全部匹配。
- Dockerfile 的 58 个 RUN 块全部通过 `bash -n`，正式包安装段通过 ShellCheck error 级检查。实际提取构建期断言并执行：正式包通过；分别替换为原生平台、旧版本 `0.0.1`、`development` 状态均返回 1，确认错误输入会阻止构建。
- 发布与验证证据位于 `~/.cache/armada-compat-v0.0.2/`：`release-commits.json`、`release-artifacts.json`、`builder-release-pin.json`、`builder-release-validation.json`、`builder-release-tests.log` 和 `builder-release-replay.log`。

### 仍未验证的部分

本轮未将正式 ZIP 重新部署到运行容器，未重启 Steam / Decky / 图形服务；此前游戏和 UI 证据属于前节的开发包。本轮正式包证据覆盖软件门禁与隔离安装。完整 RootFS / Podman 镜像构建仍按用户要求排除；冷启动顺序、原生部署、跨设备支持、完整战斗、实体输入、可信 FPS 与游戏画面取证均未新增结论。

## 2026-12-04 构建回归修复：OverlayFS 旧插件目录替换返回 EXDEV

### 现象与取证

- GitHub Actions `47293588361`（main 提交 `2575de3`）已明确结束为 failure。ArmadaOS/kde 构建在 Dockerfile 第 277 行、customizer 第 13/128 步退出，最终为 `Process completed with exit code 1`。
- runtime 的 9 个文件已安装成功；随后 Control 安装失败：`[Errno 18] Invalid cross-device link`，源目录为 `/usr/share/decky-plugins/armada-control`，目标为同级临时目录中的 `previous`。失败发生在安装脚本的旧目录备份 `target.rename(previous)`，尚未进入后续 box64 适配和原生编译。

### 根因与修复

- OverlayFS 的 lower / merged 目录在未启用目录重定向时，即使源与目标位于同一挂载，也可能拒绝 rename 并返回 EXDEV。此前在普通隔离目录中的重放没有覆盖这一镜像层语义，不能替代容器存储驱动验证。
- `install-pinned-armada.py` 保留正常的 rename 路径，仅遇 EXDEV 时先完整复制旧目录到临时备份（保留 symlink），再删除原目录并接入已验证的新目录。其他错误原样上抛；暂存目录接入失败或旧目录移除中断时，尝试清理残留并从备份恢复。坏包与目的地校验仍在任何安装写入之前完成。
- 新增 5 项回归测试，覆盖 Control / Compat 的 EXDEV 替换、暂存 rename 失败回滚、备份空间不足、旧目录部分移除失败回滚，以及非 EXDEV 错误不被吞掉。修复前 EXDEV 回归对两个插件均失败，修复后完整测试 `29/29` 通过。

### 实际构建与运行验证

- 在当前 ArmadaOS 容器内使用 sudo rootful Podman（独立缓存 storage），显式设置 `overlay.mountopt=nodev,redirect_dir=off`。rootless 的既有 newuidmap 限制仍在；本轮 rootful Podman 实际 build / run 可用，未改系统容器配置。
- 使用从本机 Python 运行时构造的最小 scratch 镜像，先把旧 Control / Compat 放入下层，再运行安装脚本。旧脚本实际构建返回 1，重现与 Actions 相同的 EXDEV；不是仅靠 mock 模拟。
- 修复脚本实际构建返回 0；连续两个 RUN 层均先确认下层目录 rename 返回 EXDEV，再完成 runtime 9、Control 44、Compat 32，共 85 个固定输入文件的安装和逐文件内容 / 权限核对。镜像 `localhost/armada-pinned-fixed:47293588361` 成功生成。
- 对该镜像执行 `podman run --rm`，退出码为 0，校验返回 `ok=true / files=85 / version=0.0.2 / target=droidspaces`；旧文件和旧 symlink 均未残留。测试使用 `--isolation=chroot` 的构建执行器，验证的是 OverlayFS 文件替换语义。
- 所有证据在 `~/.cache/armada-builder-ci-47293588361/`：`failed-log.log`、`regression-before.log`、`regression-after.log`、`podman-before.log`、`podman-fixed-build.log`、`podman-fixed-run.log`、`podman-verification.json`。构建上下文与原文件备份也保留在该目录。

### 仍未验证的部分

本轮验证了 Actions 的直接失败点及其修复，未重新运行完整 ArmadaOS RootFS workflow，不能把后续全部构建步骤记为通过。修复按用户指令创建本地提交，尚未推送；未改已发布的 Compat v0.0.2 资产，未重启 Steam、Decky 或图形会话。
