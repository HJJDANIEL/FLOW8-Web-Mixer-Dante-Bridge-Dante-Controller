"""Isolated, synthetic 10+4 TX/RX test. Requires a private network namespace with only lo."""
from array import array
from contextlib import ExitStack
import math
import os
from pathlib import Path
import socket
import struct
import sys
import statistics
import subprocess
import tempfile
import threading
import time
import inferno as inf

A,B = "02f8000000000101","02f8000000000202"
TEST_ADDR="127.0.0.1"


def virtual_clock(path, done):
    peers=set()
    with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as sock:
        sock.bind(str(path))
        sock.setblocking(False)
        while not done.is_set():
            try:
                while True:
                    _,addr=sock.recvfrom(128)
                    peers.add(addr)
            except BlockingIOError:
                pass
            for addr in peers.copy():
                try:
                    sock.sendto(struct.pack("=2sHHHqqqd",b"VC",1,0,1,1,0,0,0.),addr)
                except OSError:
                    peers.remove(addr)
            done.wait(.05)


def subscribe(root,ident,peer,n):
    folder=root/"inferno_aoip"/ident
    folder.mkdir(parents=True,exist_ok=True)
    (folder/"rx_subscriptions.toml").write_text("".join(
        f'[[channels]]\nlocal_channel_id={i}\nlocal_channel_name="RX {i}"\ntx_channel_name="TX {i}"\ntx_hostname="{peer}"\n'
        for i in range(1,n+1)))


def tones(n,offset):
    # Distinct frequencies per channel. 4800 frames = 100 ms exactly.
    return array("i",(round(2**26*math.sin(math.tau*(31+3*(offset+j))*i/4800))
                      for i in range(4800) for j in range(n))).tobytes()


def feed(proc,block):
    try:
        while proc.poll() is None:
            proc.stdin.write(block)
    except (ValueError,OSError):
        pass


def drain(proc,count,output):
    while proc.poll() is None:
        buf=proc.stdout.read(count*4800*4)
        if len(buf)!=count*4800*4:
            break
        output.append(buf)
        if len(output)>20:
            output.pop(0)


def identify(block,count):
    values=array("i",block)
    result=[]
    for i in range(count):
        samples=values[i::count]
        if max(samples)<2**22:
            result.append(None)
            continue
        result.append(sum(1 for x,y in zip(samples,samples[1:]) if x<=0<y)*10)
    return result


def pulses(n):
    buf=array("i",[0])*(24000*n)
    for i in range(48):
        buf[i*n]=2**27
    return buf.tobytes()


def measure(stack,server):
    # Capture local references and remote copies in the same PipeWire timebase.
    proc=inf.audio.process(stack,inf.client_cmd("latency.probe",4),stdout=subprocess.PIPE)
    def ports(g):
        ins=inf.pw.ports(g,"latency.probe","in",4)
        sources=[(inf.pw.INPUT,10),("peer.rx",10),("peer.input",4),(inf.RX,4)]
        return [(inf.pw.ports(g,name,"out",size)[0],dst) for (name,size),dst in zip(sources,ins)]
    for a,b in inf.audio.wait_for(server,ports):
        inf.audio.read("pw-link",str(a),str(b))
    events=[[] for _ in range(4)]
    for j in range(180):
        buf=array("i",proc.stdout.read(4800*4*4))
        if len(buf)!=4800*4:
            raise RuntimeError("probe stopped")
        if j<30:
            continue
        for k,track in enumerate(events):
            for i,x in enumerate(buf[k::4]):
                pos=j*4800+i
                if x>2**25 and (not track or pos-track[-1]>12000):
                    track.append(pos)
    for k,label in [(0,"TX"),(2,"RX")]:
        delays=[(b-a)/48 for a in events[k] for b in events[k+1] if 0<=b-a<12000]
        print(label,"reference",len(events[k]),"received",len(events[k+1]),"matched",len(delays))
        if len(delays)<20:
            raise RuntimeError("Insufficient pulse pairs")
        print(label,"ms min/median/max",*[round(fn(delays),3) for fn in (min,statistics.median,max)])


def test(root):
    if {n for _,n in socket.if_nameindex()}!={"lo"}:
        raise SystemExit("Refusing synthetic test outside isolated lo-only network")
    if not os.getenv("FLOW8_HOST_NETNS") or os.readlink("/proc/self/ns/net")==os.getenv("FLOW8_HOST_NETNS"):
        raise SystemExit("Start with unshare -Urnm")
    os.environ.update(HOME=str(root),XDG_STATE_HOME=str(root/"state"),XDG_RUNTIME_DIR=str(root))
    latency="--latency" in sys.argv
    inf.pw.QUANTUM=inf.Q
    clock=root/"test-clock"
    conf=inf.alsa_device("inferno","TestA",A,TEST_ADDR,clock,10,4,9000)
    conf+=inf.alsa_device("peer","TestB",B,TEST_ADDR,clock,4,10,9100)
    inf.alsa_env(root,conf)
    subscribe(root/"state",A,"TestB",4)
    subscribe(root/"state",B,"TestA",10)
    with ExitStack() as stack:
        stop=threading.Event()
        thread=threading.Thread(target=virtual_clock,args=(clock,stop),daemon=True)
        thread.start()
        stack.callback(thread.join,1)
        stack.callback(stop.set)
        # No USB devices are opened. Synthetic sources replace the two physical sides.
        config=inf.pw.server_config("unused").split("context.objects =")[0]
        server=inf.audio.start_pw(stack,root,config,"test")
        inf.audio.wait_for(server,lambda g:True)
        for name,dev,n,capture,card in [(inf.TX,"inferno",10,False,999),(inf.RX,"inferno",4,True,999),
                                       ("peer.tx","peer",4,False,998),("peer.rx","peer",10,True,998)]:
            inf.create(inf.adapter(name,dev,n,capture,card))
        signals=[[],[],[]]
        for name,n,receive,idx in [(inf.pw.INPUT,10,False,0),("peer.input",4,False,1),
                                    ("peer.output",10,True,0),(inf.RX_METER,4,True,1),
                                    (inf.RETURN,4,True,2)]:
            proc=inf.audio.process(stack,inf.client_cmd(name,n,receive),
                              **({"stdout":subprocess.PIPE} if receive else {"stdin":subprocess.PIPE}))
            args=(proc,n,signals[idx]) if receive else (proc,pulses(n) if latency else tones(n,idx*10))
            threading.Thread(target=drain if receive else feed,args=args,daemon=True).start()
        extra=[("peer.input",4,"peer.tx",4),("peer.rx",10,"peer.output",10)]
        if latency:
            inf.connect(server,inf.routes(True)+extra)
            measure(stack,server)
            return
        links=[]
        for patch,required in [
            ({"tx":list(range(1,11)), "out":[1,2,3,4]},60),
            ({"tx":[10,9,8,7,6,5,4,3,2,1], "out":[3,4,2,1]},12),
            ({"tx":[9,9,0,1,2,3,10,0,6,7], "out":[0,1,4,4]},12),
            ({"tx":[0]*10, "out":[0]*4},6),
            (inf.dante_patch.defaults(),12)
        ]:
            new=inf.routes(True,patch)+extra
            inf.connect(server,new,links)
            links=new
            expected=([280+30*i if i else None for i in patch["tx"]]+[610,640,670,700]
                      +[580+30*i if i else None for i in patch["out"]])
            print("Testing",patch,flush=True)
            streak=0
            for _ in range(required+40):
                before=[s[-1] if s else None for s in signals]
                time.sleep(.5)
                inf.verify(inf.audio.graph(),links)
                if any(not s or s[-1] is prev for s,prev in zip(signals,before)):
                    streak=0
                    continue
                freqs=identify(signals[0][-1],10)+identify(signals[1][-1],4)+identify(signals[2][-1],4)
                ok=all(v==f or (v and f and abs(v-f)<=10) for v,f in zip(freqs,expected))
                streak=streak+1 if ok else 0
                print("TX",freqs[:10],"RX",freqs[10:14],"OUT",freqs[14:],"streak",streak,flush=True)
                if streak>=required:
                    break
            else:
                raise RuntimeError("Channel validation failed")
        print("PASS isolated Inferno 10+4 with live matrix")


if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="f8-check-",dir="/tmp") as tmp:
        test(Path(tmp))
