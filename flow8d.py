#!/usr/bin/env python3
"""Run 'python flow8d.py --demo' to rehearse without a mixer."""
import argparse
import logging
import os
from pathlib import Path

from aiohttp import web

from server.app import create_app


def arguments(argv=None):
    env = os.getenv
    parser = argparse.ArgumentParser(description="FLOW 8 网页控制和电平服务")
    parser.add_argument("--demo", action="store_true", help="仅使用内存模拟，不访问硬件")
    parser.add_argument("--host", default=env("FLOW8_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=env("FLOW8_HTTP", "8080"))
    parser.add_argument("--card", default=env("FLOW8_CARD", "hw:1,0"))
    parser.add_argument("--midi", default=env("FLOW8_MIDI", "hw:1,0,0"))
    parser.add_argument("--period", type=int, default=env("FLOW8_PERIOD", "48"))
    parser.add_argument("--buffer", type=int, default=env("FLOW8_BUFFER", "96"))
    parser.add_argument("--bridge-status", default=env("FLOW8_BRIDGE_STATUS"),
                        help="读取 AES67 状态文件，禁用 arecord")
    args = parser.parse_args(argv)
    if args.period < 1 or args.buffer < 2 * args.period:
        parser.error("采集缓冲区至少需要两个周期")
    return args


def main():
    logging.basicConfig(level=logging.INFO)
    args = arguments()
    file = os.getenv("FLOW8_PASSWORD_FILE")
    try:
        password = Path(file).read_text(encoding="utf-8-sig").rstrip("\r\n") if file else os.getenv("FLOW8_PASSWORD")
        if file and not password:
            raise ValueError("FLOW8_PASSWORD_FILE 为空")
        app = create_app(args, password)
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    print("FLOW 8 · 模拟模式" if args.demo else "FLOW 8 · 硬件模式")
    web.run_app(app, host=args.host, port=args.port, access_log=None)


if __name__ == "__main__":
    main()
