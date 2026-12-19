# FLOW8 Studio — Web Mixing & Dante Integration

[English](#english) · [中文](#中文) · [Ubuntu](docs/UBUNTU.md) · [Third-party notices](THIRD_PARTY.md)

## 中文

用浏览器控制 Behringer FLOW 8，并在同一个控制台管理 USB 音频和 Dante 网络订阅。浏览器只传递控制和状态数据，音频由 Linux 服务器和网络端点处理。界面目前为中文。这是社区项目，与设备厂商无隶属关系。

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

FLOW8 Studio is an independent browser console for the Behringer FLOW 8. Linux handles USB MIDI, Bluetooth LE readback and audio. The browser displays meters and controls the mixer. The UI is currently in Chinese. No manufacturer endorsement is implied.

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
