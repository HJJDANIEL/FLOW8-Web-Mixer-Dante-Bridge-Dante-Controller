import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from server.desk import Desk, atomic
from server.demo import demo_state
from server.protocol import encode, linked_writes


class DeskTest(unittest.IsolatedAsyncioTestCase):
    async def test_persistence_and_conflict(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = demo_state()
            data = dict(rev=0,pref=dict(fine=True,hidden=[2]),library=[
                dict(ts=1234,name="乐队",mask=dict(MON=True),data=state)])
            desk = Desk({},root)
            app = web.Application()
            app.router.add_post('/desk',desk.handle)
            async with TestClient(TestServer(app)) as client:
                r = await client.post('/desk',json=data)
                self.assertEqual(r.status,200)
                self.assertEqual((await client.post('/desk',json=data)).status,409)
                data["rev"]=1
                bad=dict(data,pref=dict(hidden=list(range(7))))
                self.assertEqual((await client.post('/desk',json=bad)).status,400)
            atomic(root/"mixer.json",json.dumps(state))
            restarted = Desk({},root)
            self.assertEqual(restarted.data,data)
            self.assertEqual(restarted.recovery,state)
            self.assertEqual((root/"desk.json").stat().st_mode & 0o777,0o600)

    def test_pair_commands(self):
        s=demo_state()
        for d,other in [
          (dict(cmd='cc',ch=7,cc=14,v=60),dict(cc=15)),
          (dict(cmd='cc',ch=1,cc=15,v=0),dict(cc=14)),
          (dict(cmd='cc',ch=10,cc=7,v=111),dict(ch=9)),
          (dict(cmd='cc',ch=9,cc=21,v=44),dict(ch=10)),
          (dict(cmd='ble',op='send',id=11,src=11,db=0),dict(id=10,src=10)),
          (dict(cmd='ble',op='send',id=10,src=12,db=-6),dict(id=11)),
          (dict(cmd='ble',op='send',id=11,src=2,db=0),dict(id=10)),
          (dict(cmd='ble',op='mute',id=10,v=1),dict(id=11)),
          (dict(cmd='ble',op='delay',id=11,samples=48),dict(id=10))]:
            w=encode(d,s)
            s["settings"]["mon_link"]=0
            self.assertEqual(linked_writes(d,w,s),(w,))
            s["settings"]["mon_link"]=1
            self.assertEqual(linked_writes(d,w,s),(w,encode(dict(d,**other),s)))
        for d in [dict(cmd='cc',ch=8,cc=14,v=1),dict(cmd='cc',ch=1,cc=16,v=1),
                  dict(cmd='ble',op='output',id=10)]:
            w=encode(d,s)
            self.assertEqual(linked_writes(d,w,s),(w,))
