# Credits and licensing / 引用与许可

FLOW8 Controller – Dante is distributed as source under [GNU GPL v3](LICENSE) (SPDX GPL-3.0-only). Original notices and terms for upstream materials remain applicable. Changes in this source release are dated 2026-12-19.

## Included source material / 随附内容

* [LetsKetchup / FLOW 8 Web Remote](https://github.com/LetsKetchup/flow8-web-remote/tree/a675f949f7f80b945e86fdd1c0d9dc3c6b35b0d9) — GPL v3. Credit to LetsKetchup and contributors. The two files `docs/flow8-fader-tabelle.csv` and `docs/flow8-lowcut-mapping.csv` match that revision byte for byte. Its manual and MIDI/BLE documentation informed this project. The full [license](LICENSE) accompanies the tables. This implementation adds a Python service, browser console, BLE readback, network routing and audio bridge. Upstream screenshots, standalone app and manuals are excluded.
* [Inferno](https://github.com/teodly/inferno/tree/9767558e0905c9e9c960f5a60e050fbdc38300b7) — teodly and Inferno contributors. The upstream offers GPL-3.0-or-later or AGPL-3.0-or-later. We use the GPL v3 option. No upstream binary is bundled. The patch includes upstream context. Changes dated 2026-12-19 in `bridge/inferno-tx.patch` and `bridge/build-native.sh` add packet timing and committed-sample hooks, adjust TX packet sizing and reorder device information fields in a temporary build tree. Source revisions are pinned in `bridge/build-inferno.sh`. Keep upstream notices when building or redistributing the resulting work.

## External software / 外部依赖

These are installed separately. The build scripts and requirements describe the selected versions. Retain the exact notices for the versions and transitive dependencies you redistribute. A binary distribution requires a separate review of corresponding source and notice obligations.

| Project | Use | Upstream terms |
| --- | --- | --- |
| [Statime PTPv1 branch](https://github.com/teodly/statime/tree/244f20a56c173b1881f2e5e83652bb8b8209b2ab) | Clock synchronization | MIT or Apache-2.0, © 2022–2023 Tweede Golf and Contributors |
| [aiohttp](https://github.com/aio-libs/aiohttp) | HTTP and WebSocket | Apache-2.0 and MIT components, see installed release |
| [Bleak](https://github.com/hbldh/bleak) | BLE | MIT |
| [ALSA](https://www.alsa-project.org/) | PCM and MIDI | alsa-lib LGPL, alsa-utils GPL |
| [PipeWire](https://gitlab.freedesktop.org/pipewire/pipewire) | Optional private audio graph | MIT and component-specific notices |
| [linuxptp](https://www.linuxptp.org/) | Optional AES67 PTP tools | GPL v2 |
| [Avahi](https://github.com/avahi/avahi), [BlueZ](https://github.com/bluez/bluez), [systemd](https://github.com/systemd/systemd), [iproute2](https://git.kernel.org/pub/scm/network/iproute2/iproute2.git/) | Linux discovery, Bluetooth, service management and networking | External system packages, see each package's COPYING and component licenses |
| [Playwright](https://github.com/microsoft/playwright-python), [NumPy](https://github.com/numpy/numpy) | Optional testing | Apache-2.0 and BSD-3-Clause respectively |

## Protocol research / 协议参考

Thanks to [abelroes/flow-8-midi](https://github.com/abelroes/flow-8-midi), [NanamiKite/FLOW-8-PC-Controller](https://github.com/NanamiKite/FLOW-8-PC-Controller), [levzzz5154/flow8-rs](https://github.com/levzzz5154/flow8-rs), [lachyn/flow8-remote](https://github.com/lachyn/flow8-remote) and [NetAudio](https://pypi.org/project/netaudio/0.2.4/) for protocol research and interoperability examples. These projects are referenced, not vendored. Product names and trademarks belong to their respective owners. This project is unaffiliated with Behringer, Music Tribe, Yamaha or Audinate.

本项目按 GPL 第三版发布源码。上游映射表按原样保留，Inferno 修改以补丁和构建脚本提供。外部工具由使用者另行安装。重新发布包含第三方组件的二进制版本时，请按实际构建版本核对许可、版权声明及对应源码要求。
