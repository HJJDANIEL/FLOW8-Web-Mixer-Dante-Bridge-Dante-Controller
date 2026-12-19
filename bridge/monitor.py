"""Read-only RTP/SAP inspector for FLOW 8, on the sender or a second PC."""
import argparse
import math
import select
import socket
import struct
import time
from ipaddress import IPv4Address
from aes67 import matches_sap


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", required=True, type=IPv4Address, help="Local network card IP")
    parser.add_argument("--source", required=True, type=IPv4Address, help="FLOW 8 sender IP")
    parser.add_argument("--group", type=IPv4Address, default="239.69.8.1")
    parser.add_argument("--channels", type=int, choices=[2, 8], default=8)
    parser.add_argument("--seconds", type=int, default=15)
    a = parser.parse_args()
    stream = dict(address=str(a.group), channels=a.channels, name="FLOW8-1-8" if a.channels==8 else "FLOW8-9-10")
    sockets = []
    for group, port in [(stream["address"], 5004), ("239.255.255.255", 9875)]:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)
        sock.bind(("", port))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                        socket.inet_aton(group) + a.local.packed)
        sockets.append(sock)
    start = time.monotonic()
    count = jumps = gaps = wrong = sap = 0
    last = None
    peaks = [0] * a.channels
    while time.monotonic() - start < a.seconds:
        for sock in select.select(sockets, [], [], .2)[0]:
            packet, addr = sock.recvfrom(8192)
            if addr[0] != str(a.source):
                continue
            if sock is sockets[1]:
                if matches_sap(packet, stream) or matches_sap(packet, stream, False):
                    if not sap:
                        print(packet.split(b"application/sdp\0", 1)[1].decode("ascii", "replace"))
                    sap += 1
                continue
            if len(packet) != 12 + 144*a.channels or packet[0] != 128:
                wrong += 1
                continue
            seq, ts, ssrc = struct.unpack_from("!HII", packet, 2)
            if last:
                gaps += (seq-last[0]) % 65536 != 1 or ssrc != last[2]
                jumps += (ts-last[1]) % 2**32 != 48
            last = seq, ts, ssrc
            count += 1
            # Rotate the sample phase for periodic test tones.
            offset = 12 + 3*a.channels*(count % 48)
            for i in range(a.channels):
                n = offset + 3*i
                peaks[i] = max(peaks[i], abs(int.from_bytes(packet[n:n+3], "big", signed=True)))
    seconds = time.monotonic()-start
    print(f"SAP={sap} RTP={count} packets/s={count/seconds:.2f} seq_gaps={gaps} timestamp_jumps={jumps} wrong_size={wrong}")
    print("Sampled dBFS", [round(20*math.log10(max(1, v)/8388608), 1) for v in peaks])
    return int(not sap or count < 950*seconds or gaps+jumps+wrong > 0)


if __name__ == "__main__":
    raise SystemExit(main())

