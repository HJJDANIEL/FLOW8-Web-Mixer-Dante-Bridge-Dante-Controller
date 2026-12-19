# FLOW8 Studio — Web Mixer, Dante Bridge & Dante Controller

[English](#english) · [中文](#中文) · [Ubuntu](docs/UBUNTU.md) · [Third-party notices](THIRD_PARTY.md)

![FLOW 8 ↔ Dell OptiPlex 3050 MFF ↔ Dante network](docs/images/connections.svg)

**连接方式 · Connections** — 一根 USB 线同时传输双向音频和 MIDI。蓝牙用于控制与回读，服务器通过千兆网口收发 Dante 音频。

One USB cable carries audio both ways and MIDI. Bluetooth LE handles control and readback. The Linux server connects to the Dante network over Gigabit Ethernet.

### 界面截图 · Screenshots

以下为模拟模式下的示例路由。Screenshots use the built-in demo with example routes.

[![Web Mixer · 网页混音台](docs/images/web-mixer.png)](docs/images/web-mixer.png)

| USB Dante · USB 音频映射 | Dante Controller · 网络订阅矩阵 |
| --- | --- |
| [![USB audio mapping](docs/images/usb-dante.png)](docs/images/usb-dante.png) | [![Dante network subscriptions](docs/images/dante-controller.png)](docs/images/dante-controller.png) |

## 中文

**让原本没有 Dante 接口的 Behringer FLOW 8 收发 Dante 音频。** 在 Linux 服务器上部署 FLOW8 Studio，通过 USB 和低功耗蓝牙（BLE）连接混音台，再将服务器的有线网口接入 Dante 网络。服务器负责在 USB 音频与 Dante 网络之间双向转发。

| 方向 | 音频路径 | 通道数 | 实测延迟 |
| --- | --- | ---: | ---: |
| 发送 TX | FLOW 8 → USB → Linux 服务器 → Dante 网络 | 10 | **4 ms** |
| 接收 RX | Dante 网络 → Linux 服务器 → USB → FLOW 8 | 4 | **4.4 ms** |

以上是项目现场实测值，其他硬件、缓冲区和网络配置下的延迟可能不同。参见 [Ubuntu 参考配置](docs/UBUNTU.md)。

USB 还承担 MIDI 控制，蓝牙用于参数控制和状态回读。浏览器可以调音、看电平、管理网络订阅，音频无需经过浏览器。界面目前为中文。本项目由社区独立开发。

### 先在本机体验

需要 Python 3.10 或更高版本。在仓库根目录运行以下命令。

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python flow8d.py --demo
```

打开 [本地控制台](http://127.0.0.1:8080/)。模拟模式在内存中运行，不连接混音台或真实音频网络。按 Ctrl+C 退出。

### 选择操作页面

| 页面 | 用途 |
| --- | --- |
| 混音、效果、路由 | 调节推子、均衡、发送、效果与监听联动。USB MIDI 写入，BLE 回读，MIDI 提供后备回读 |
| 快照 | 管理服务器快照，按差异恢复并回读校验。机内快照写入默认关闭 |
| USB Dante | 将 USB 采集映射到本机 TX，把本机 RX 分配到 USB 回放，查看稳定性统计 |
| Dante Controller | 上方为发送设备，左侧为接收设备。点设备名展开或收起，点交叉格暂存分配、换源或断开，点「应用」确认 |

例如，要把其他设备的 TX 1 送入混音台，先在网络矩阵把它分给本机 RX 1，再在 USB Dante 页面把 RX 1 分给 USB 回放 1，最后检查混音台的输入选择和推子。绿色勾表示接收端报告已连接，静音或无信号时仍可能显示绿色。跨设备批量修改按接收端逐台执行，失败时请刷新核对已经生效的部分。

### 接入硬件

Linux 主机需要 ALSA、USB MIDI 和 BlueZ。用 `arecord -l`、`aplay -l`、`amidi -l` 确认设备，再运行下方英文部分的硬件示例。网页设置中连接 PAIR APP 蓝牙控制端。直接采集与独立音频服务不能同时独占同一块声卡。

[Ubuntu 配置与实机调优](docs/UBUNTU.md) 包括硬件清单、原生引擎构建、服务自启、恢复策略、核显和 CPU 设置、验证及回退。另见[控制协议](docs/CONTROL-TRANSPORTS.md)和 [USB 恢复](docs/USB-RECOVERY.md)。

控制台支持通过文件读取登录密码。请使用独立随机密码，配置文件和运行日志留在仓库外。不要将控制端口直接暴露到互联网。在低音量、隔离环境中验证路由，避免反馈和意外切换。

## English

**FLOW8 Studio adds bidirectional Dante audio to the Behringer FLOW 8, a mixer with no built-in Dante interface.** Run it on a Linux server, connect the mixer over USB and Bluetooth LE, and connect the server to the Dante network over Ethernet. The server bridges USB audio and Dante in both directions.

| Direction | Audio path | Channels | Measured latency |
| --- | --- | ---: | ---: |
| Transmit (TX) | FLOW 8 → USB → Linux server → Dante network | 10 | **4 ms** |
| Receive (RX) | Dante network → Linux server → USB → FLOW 8 | 4 | **4.4 ms** |

These measurements come from the project setup. Latency varies with hardware, buffering and network configuration. See the [Ubuntu reference profile](docs/UBUNTU.md).

USB also carries MIDI commands. Bluetooth LE provides mixer control and state readback. The browser lets you mix, monitor levels and manage subscriptions while audio flows through the server. The UI is currently in Chinese. This independent community project has no manufacturer affiliation.

### Try the demo

Run the four commands in the first code block with Python 3.10+ and open [localhost](http://127.0.0.1:8080/). Demo state stays in memory. No mixer or audio network is required.

### Hardware and login

Install ALSA utilities and BlueZ on Linux. Check the identifiers with `arecord -l`, `aplay -l` and `amidi -l`. Adjust the example below for your device. Generate a private password once. The exclusive create mode protects an existing password from replacement.

```sh
mkdir -p "$HOME/.config/flow8"
chmod 700 "$HOME/.config/flow8"
export FLOW8_PASSWORD_FILE="$HOME/.config/flow8/console-key.txt"
(umask 077 && python -c 'import os,secrets; open(os.environ["FLOW8_PASSWORD_FILE"],"x").write(secrets.token_urlsafe(24))')
python flow8d.py --card hw:F8,0 --midi hw:F8,0,0
```

Sign in as `flow8` using the generated file's contents. Use the settings page to connect the mixer’s PAIR APP control interface. Keep passwords, snapshots and logs outside the checkout. The server defaults to loopback. Use a trusted private management network with a VPN or HTTPS proxy for remote access. Do not expose the HTTP port to the Internet.

### Signal flow

* **Mixing and snapshots** — USB MIDI parameter writes, BLE state updates, fallback MIDI reads and server-side differential snapshot recall.
* **USB Dante** — map ten USB capture channels to local transmitters and four local receivers to USB playback. Check stability counters and trends here.
* **Dante Controller** — expand TX columns and RX rows, stage changes and confirm. The independent network matrix controls subscriptions on the receiving device. A green check indicates a connected subscription, which can still carry silence. Multi-device writes are sequential. Refresh after a partial failure.

Test at low volume on an isolated audio network. Check for feedback before enabling returns. Direct capture and the separate bridge must not compete for one ALSA device. See [Ubuntu setup and tuning](docs/UBUNTU.md) for the optional bridge, discovery scope and hardware profile.

### Tests / 测试

```sh
python -m unittest discover -s tests
python -m unittest discover -s bridge
node tests/edits_check.mjs
node tests/stereo_meters.mjs
node tests/dante_trend.mjs
```

The offline measurement tests need NumPy. For browser checks install Playwright and its Chromium browser, then run `python tests/network_browser.py`, `python tests/dante_browser.py` and `python tests/browser_check.py`. These tests start an isolated demo.

### License / 许可

[GNU GPL version 3](LICENSE) · [Credits, modifications and dependency licenses / 引用、修改与依赖许可](THIRD_PARTY.md). This repository distributes source and build scripts. Obtain third-party tools from their upstream projects.
