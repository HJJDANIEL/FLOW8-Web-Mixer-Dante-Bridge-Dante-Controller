"""Shared desk preferences and snapshots. No saved data is sent to hardware at boot."""
import asyncio
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from aiohttp import web

FLAGS = {"fine","hideDb","simple","follow","awake","alpha"}
MASK = {"CH","FX","MAIN","MON","ROUT"}


def atomic(path, text):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf8", delete=False) as f:
        try:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, path)
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            Path(f.name).unlink(missing_ok=True)


def validate(data):
    pref, lib = data["pref"], data["library"]
    if not isinstance(pref,dict) or not isinstance(lib,list):
        raise ValueError
    for k,v in pref.items():
        if k in FLAGS and type(v) is bool:
            continue
        if k=="hidden" and isinstance(v,list) and all(type(i) is int and 0<=i<7 for i in v) and len(set(v))<7:
            continue
        if k=="mask" and isinstance(v,dict) and set(v)==MASK and all(type(x) is bool for x in v.values()):
            continue
        if k=="lib" and v in ("local","mixer"):
            continue
        raise ValueError
    for item in lib:
        name,mask,state=item["name"],item["mask"],item["data"]
        if not (isinstance(name,str) and 0<len(name.strip())<=48 and type(item["ts"]) is int
                and isinstance(mask,dict) and set(mask)<=MASK and all(type(x) is bool for x in mask.values())
                and all(isinstance(state[k],dict) for k in ("ch","bus","settings","fx"))):
            raise ValueError


class Desk:
    def __init__(self, status, root):
        self.root = root
        self.status = status
        self.lock = asyncio.Lock()
        self.data = dict(rev=0,pref={},library=[])
        self.recovery = None
        if root and (root/"mixer.json").exists():
            try:
                self.recovery = json.loads((root/"mixer.json").read_text())
                atomic(root/"previous-mixer.json",json.dumps(self.recovery,ensure_ascii=False))
            except (OSError,ValueError):
                self.recovery = None
                status["backup_error"]="无法保留上次运行备份"
        self.error = False
        if root and (root/"desk.json").exists():
            try:
                data = json.loads((root/"desk.json").read_text())
                validate(data)
                if type(data["rev"]) is not int:
                    raise ValueError
                self.data = data
            except (OSError,ValueError,KeyError,TypeError):
                self.error = True
        status["desk_rev"] = self.data["rev"]

    async def handle(self, request):
        if self.error:
            raise web.HTTPServiceUnavailable(text="配置文件异常，已保留原文件")
        if request.method=="POST":
            if request.content_type!="application/json":
                raise web.HTTPUnsupportedMediaType()
            async with self.lock:
                try:
                    d = await request.json()
                    if d["rev"] != self.data["rev"]:
                        raise web.HTTPConflict(text="其他页面已更新配置，请重新操作")
                    data = dict(rev=d["rev"]+1,pref=d["pref"],library=d["library"])
                    validate(data)
                    text = json.dumps(data,allow_nan=False,ensure_ascii=False,separators=(",",":"))
                    if self.root:
                        await asyncio.to_thread(atomic,self.root/"desk.json",text)
                except (TypeError,KeyError,ValueError,RecursionError):
                    raise web.HTTPBadRequest(text="配置或快照格式错误")
                except OSError:
                    raise web.HTTPServiceUnavailable(text="服务器保存失败")
                self.data = data
                self.status["desk_rev"] = data["rev"]
        return web.json_response(dict(self.data,recovery=self.recovery),headers={"Cache-Control":"no-store"})

    async def backup(self, mixer):
        # Keep confirmed mixer values only. Timestamps change on every BLE poll.
        if self.status.get("backup_error"):
            return
        previous = None
        while True:
            await asyncio.sleep(2)
            if mixer.state.get("src") not in ("ble","dump"):
                continue
            values = {k:mixer.state[k] for k in ("ch","bus","fx","settings","phones_db")}
            content = json.dumps(values,ensure_ascii=False,allow_nan=False,separators=(",",":"))
            if content!=previous:
                try:
                    await asyncio.to_thread(atomic,self.root/"mixer.json",content)
                    previous = content
                    self.status.pop("backup_error",None)
                except OSError:
                    self.status["backup_error"]="混音参数备份失败"
