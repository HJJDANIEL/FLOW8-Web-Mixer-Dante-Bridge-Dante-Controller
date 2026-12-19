"""Run only with the isolated lab build and a private /tmp in a loopback netns."""
from contextlib import ExitStack
import os
from pathlib import Path
import subprocess
import sys
import time

import clock_filter
import native


def main(exe):
    if (os.readlink("/proc/self/ns/net")==os.environ["FLOW8_HOST_NETNS"]
            or {l.split(":")[0].strip() for l in Path("/proc/net/dev").read_text().splitlines()[2:]}!={"lo"}):
        raise SystemExit("private loopback network required")
    with ExitStack() as stack:
        relay=clock_filter.Relay(Path("/tmp"),stack)
        p=subprocess.Popen(["taskset","-c","1,3","chrt","-r","6",exe,"--lab"],
            env=dict(os.environ,LAB_EXTERNAL="1",LAB_PASSES="4",LAB_DVS="1",HOME="/tmp",MALLOC_ARENA_MAX="2",
                     XDG_STATE_HOME="/tmp/state",XDG_RUNTIME_DIR="/tmp",RUST_LOG="warn"))
        stack.callback(p.wait)
        stack.callback(p.kill)
        start=time.monotonic()
        moved=False
        while p.poll() is None:
            elapsed=time.monotonic()-start
            if elapsed>80:
                raise RuntimeError("lab timeout")
            if elapsed>2 and not moved:
                os.environ["FLOW8_RT_CPUS"]="1,3"
                native.separate_workers(p.pid)
                moved=True
            stamp=time.clock_gettime_ns(clock_filter.RAW)
            # Match the observed 5 s guard plus scheduling margin. Both lab
            # peers use one timeline so packet and sample checks remain exact.
            shift=0 if elapsed<6 or elapsed>=22 else -1_611_384
            source=None if 6<=elapsed<11.6 else (stamp,shift,0.)
            stats=relay.update(p.pid,source,"Listening" if 7<=elapsed<10 else "Slave")
            if not stats:
                raise RuntimeError("lost virtual clock")
            for addr in Path("/tmp").glob(f"usrvclock-client.{p.pid}.*"):
                if str(addr)!=relay.client:
                    data=clock_filter.WIRE.pack(b"VC",1,0,1,clock_filter.RAW,*relay.filter.out)
                    relay.sock.sendto(data,str(addr))
            time.sleep(.2)
        if (p.returncode or relay.filter.holds!=1 or relay.filter.corrections<1
                or relay.filter.mode!="locked" or abs(relay.filter.error)>1_000):
            raise SystemExit(f"clock test failed {p.returncode}, {stats}")
        print("PASS clock lab",stats)


if __name__=="__main__":
    main(sys.argv[1])
