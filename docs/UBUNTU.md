# Ubuntu 音频服务器 / Ubuntu audio server

2026-12-19 · 现场只读采集 · Read-only reference profile. This is a hardware-specific example. Addresses, host and account names, serial numbers, active routes, logs and credentials have been excluded.

## 硬件与系统 / Hardware and OS

| 项目 / Component | 现场值 / Observed |
| --- | --- |
| 主机 / Host | Dell OptiPlex 3050 |
| CPU | Intel Core i3-7100T, 3.40 GHz, 2 cores / 4 threads |
| 可用物理内存 / OS-visible RAM | 11.57 GiB (12,418,740,224 bytes reported by Linux) |
| 存储 / Storage | SK hynix BC511 NVMe SSD, 256 GB |
| 核显 / Graphics | Intel HD Graphics 630 |
| USB | Intel 200 Series/Z370 xHCI, FLOW 8 USB interface |
| 音频网口 / Audio LAN | Realtek RTL8111/8168/8411 family, 1 Gbit/s full duplex, MTU 1500 |
| 管理无线网卡 / Management Wi-Fi | Realtek RTL8821CE 802.11ac |
| 系统 / OS | Ubuntu 22.04.5 LTS, Linux 6.8.0-40-generic |

系统版本记录用于复现，部署时应选择受支持且已安装安全更新的系统。内存为 Linux 报告值，未推断内存条规格。The kernel version documents the measurement environment. Use a supported, patched system for new deployments.

## 实测运行参数 / Measured configuration

| 子系统 | 调优与取舍 / Configuration and trade-offs |
| --- | --- |
| ALSA | 48 kHz, interleaved S32_LE, 10 capture / 4 playback channels, 12 frames per period (0.25 ms), 96 frames per buffer (2 ms) |
| Playback | Start threshold 36 frames (3 periods, 0.75 ms), avail_min 12, stop threshold 96. Startup threshold does not predict end-to-end latency. |
| Clock | Inferno native engine, Statime PTPv1 software timestamping on the dedicated wired port. Wi-Fi is for management. |
| CPU | intel_pstate active, performance governor on all policies. All logical CPUs 0–3 eligible. No CPU pinning. |
| Scheduling | Main audio thread and RX/TX threads observed at SCHED_RR 40. Background workers run under normal scheduling. Kernel RT runtime budget observed at 950000 µs. |
| Limits | Audio service RTPRIO 40, MEMLOCK 128 MiB, RTTIME soft/hard 200000/350000 µs, TimerSlackNSec 1 ns. |
| Preemption | Active performance service requests and checks full dynamic preemption via debugfs. It holds a 20 µs CPU latency QoS request while running. |
| Graphics | Intel PCI graphics power/control = on, runtime_status = active. The scoped udev rule prevents runtime suspend for this device. Higher idle power is possible. |
| Recovery | User linger enabled. Audio and console use Restart=always via overrides. Audio restart delay 4 s. Watch and health services run at Nice=10. |
| Maintenance | APT daily timers, unattended upgrades and firmware refresh timer masked on this host. Snap refresh held. No update suppression is installed by these examples. |

先测默认配置，再逐项比较 USB 欠载、TX 未写齐、时钟失锁和回放队列。核显电源事件和欠载有时间相关性，尚未证实因果。参考机没有固定 CPU 亲和性。关闭自动更新会增加漏洞暴露时间，建议保留更新并安排维护窗口。不要将现场值当成所有主机的推荐默认值。

Compare USB underruns, short TX packets, clock lock and playback queue depth with one change at a time. GPU activity correlated with some incidents. Causality has not been established. Keep a security update schedule and test restarts outside live sessions.

## 编译与部署 / Build and deployment

1. 用户服务模板使用 `~/flow8-next`。将源码放到这个目录或统一调整模板路径。先按 README 创建独立登录密码。Use a normal service account with access to the mixer and Bluetooth. Confirm card names, permissions and interface names locally. The supplied bridge targets `hw:F8,0` and `eno1`. Review hard-coded guards before adapting hardware.
2. 原生模式需要 Rust/Cargo、GCC、Git、pkg-config、ALSA 开发包。私有音频工具链还需要 Meson、Ninja、libsndfile、D-Bus 开发包以及 PipeWire 1.6.x 和 linuxptp 4.4 源码。The audio unit uses `bridge/local.sh` even for native mode. Install its private dependencies first. Fetch upstream source trees separately and substitute their paths below.
3. 运行以下步骤前请确认安装路径没有已有部署。Use a clean staging account. The build scripts create local artifacts and do not start audio services.

```sh
cd ~/flow8-next
python3 -m pip install --target vendor -r requirements.txt
sh bridge/build-local.sh /path/to/pipewire-1.6.0 /path/to/linuxptp-4.4
sh bridge/build-inferno.sh
# On a standard system toolchain this file may be empty. Preserve any existing settings.
touch "$HOME/flow8-build/inferno/toolenv"
sh bridge/build-native.sh
```

Native builds run offline after the initial Cargo builds. If Cargo reports missing packages, use `cargo fetch --locked` in the pinned Inferno checkout. The native script runs DSP tests and creates `~/flow8-build/inferno/native-staged`. Test on an isolated network. Only on a new installation with no running engine, install that file as `native-candidate` in the same directory. Do not replace a live executable.

4. 复制 [console.env.example](../deploy/console.env.example) 到 `~/.config/flow8/console.env`，权限 0600。初始模式只采集电平。确认引擎和时钟后再启用示例内的 Inferno 模式和下述实时服务配置。For network discovery install `avahi-daemon`, `avahi-utils` and `iproute2`. The matrix reads IPv4 ARC announcements on the configured local subnet, UDP 4440. Only explicit confirmation sends subscriptions. Managed or locked devices can reject writes.
5. [deploy](../deploy/) 中的 user services 放在 `~/.config/systemd/user/`。Install `flow8-audio.service`, `flow8-console.service` and optionally `flow8-watch.service`. The password file must exist. Do not run direct USB capture concurrently. Use `systemctl --user daemon-reload` and enable the selected units after checking hardware. Enable linger for the service account if boot without login is needed.

## 调优文件与回退 / Tuning and rollback

Back up existing unit files and record the current governor, power/control and preemption values before changing them. Apply system-level changes only on matching hardware during maintenance. Install system files as root-owned, with scripts executable and configuration files read-only to other users.

| Source under deploy/ | Destination or action |
| --- | --- |
| flow8-manager.conf | System manager drop-in for the intended user@UID.service. Check PAM limits and the actual UID. The example raises the allowed hard RT priority to 40. |
| flow8-realtime.conf | User drop-in under flow8-audio.service.d/ for native mode only. Enables the native path and requests scheduling limits. |
| flow8-performance.service | System unit under /etc/systemd/system/. Adjust user@1000.service to the intended UID. Requires debugfs dynamic preemption and /dev/cpu_dma_latency. |
| flow8-governor, governor.conf | Install executable as /usr/local/sbin/flow8-governor and drop-in under /etc/systemd/system/flow8-performance.service.d/. Check available governors first. |
| 99-flow8-igpu.rules | Optional /etc/udev/rules.d/ rule restricted to Intel 8086:5912 and the reference PCI slot. Skip on other hardware. |
| 70-flow8-audio.rules | Reference sound permissions. This affects all sound devices. Prefer existing distro permissions when sufficient. |
| install-health.sh | Optional user installer. Requires the performance service and linger. Enables recovery overrides and starts services immediately. |
| health.sh, flow8-health.service | Check every 10 s. Request recovery after three failures for the same active process, with a 120 s cooldown. Explicit stops are respected. |
| watch_audio.py, audio_report.py | Local diagnostics. Keep runtime logs private. See [USB recovery](USB-RECOVERY.md). |

现场检查 / Read-only checks

```sh
systemctl --user show flow8-audio -p ActiveState -p Restart -p LimitRTPRIO -p LimitMEMLOCK
cat /proc/asound/F8/pcm0p/sub0/hw_params /proc/asound/F8/pcm0p/sub0/sw_params
cat /sys/devices/system/cpu/cpufreq/policy*/scaling_governor
cat /sys/bus/pci/devices/0000:00:02.0/power/control
```

回退时先停止健康监控，再停止音频服务，恢复原文件和电源策略，重新加载 systemd 与 udev 配置。停止性能服务会释放 CPU 延迟请求，但不会自动恢复 governor 或抢占模式。重启后复查。Rollback during downtime. Stop health monitoring before audio, restore backed-up units and rules, reload managers and udev, and restore the previous governor, preemption mode and GPU power policy explicitly. Reboot if needed and recheck.
