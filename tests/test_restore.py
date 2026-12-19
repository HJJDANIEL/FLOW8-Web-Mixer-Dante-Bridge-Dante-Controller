from copy import deepcopy
import unittest
from unittest.mock import AsyncMock, patch

from flow8d import arguments
from server.app import Mixer
from server.desk import MASK
from server.hardware import Devices
from server.restore import plan, recall, mismatches


class Scenes(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.m = Mixer(arguments(["--demo"]))
        self.target = deepcopy(self.m.state)
        mask = {k:True for k in MASK}
        self.m.desk.data['library'] = [dict(mask=mask, data=self.target)]
        self.req = dict(cmd='restore', index=0, rev=0, mask=mask.copy(), confirm=True)

    async def test_noop_and_exclusions(self):
        self.target['ch']['1'].update(phantom=1, solo=1)
        self.target['settings']['usb_mode'] = 1
        self.assertEqual((await recall(self.m,self.req))['sent'],0)

    async def test_one_submission(self):
        self.target['ch']['1'].update(pan=.8, mute=1, level_db=-20)
        self.target['bus']['MAIN']['mute']=1
        self.req['mask']['MAIN']=False
        ws=AsyncMock()
        ws.closed=False
        await self.m.command(ws,dict(self.req,rid=8))
        ws.send_json.assert_awaited_once()
        msg=ws.send_json.await_args.args[0]
        self.assertEqual((msg['sent'],msg['batches'],msg['rid']),(3,1,8))
        self.assertEqual(self.m.state['bus']['MAIN']['mute'],0)
        self.assertEqual((await recall(self.m,self.req))['sent'],0)

    async def test_invalid_before_first_write(self):
        self.target['ch']['1']['mute']=1
        self.target['ch']['2']['peq'] *= 4
        with self.assertRaises(ValueError):
            await recall(self.m,self.req)
        self.assertFalse(self.m.state['ch']['1']['mute'])
        self.assertFalse(self.m.restoring)
        for d in (dict(rev=1),dict(confirm=False),dict(index=-1)):
            with self.assertRaises(ValueError):
                await recall(self.m,dict(self.req,**d))

    async def test_link_and_fx(self):
        self.target["settings"]["mon_link"]=1
        self.target["fx"]["FX2"]["preset"]=4
        await recall(self.m,self.req)
        self.assertEqual(self.m.state['bus']['FX1']['returns'][0],self.m.state['bus']['FX1']['returns'][1])
        self.assertEqual((await recall(self.m,self.req))['sent'],0)

    async def test_hw_batch_and_mismatch(self):
        dev=self.m.devices=Devices(self.m)
        dev.ble=object()
        dev.fresh_mix=AsyncMock()
        self.target['ch']['1'].update(mute=1,pan=.8)
        with patch('server.hardware.run_cmd',new_callable=AsyncMock) as run:
            await recall(self.m,self.req)
            self.assertEqual(run.await_count,1)
            self.assertEqual(len(bytes.fromhex(run.await_args.args[-1])),6)
            self.assertEqual(dev.fresh_mix.await_count,2)
        self.target['ch']['1']['mute']=0
        dev.send_group=AsyncMock()
        with self.assertRaisesRegex(ValueError,'回读.*mute'):
            await recall(self.m,self.req)
        self.assertFalse(self.m.restoring)

    async def test_transport_failure_and_busy(self):
        dev=self.m.devices=Devices(self.m)
        dev.ble=object()
        dev.fresh_mix=AsyncMock()
        dev.available.set()
        with self.assertRaisesRegex(ValueError,'正在写入'):
            await recall(self.m,self.req)
        dev.available.clear()
        self.target['ch']['1'].update(mute=1,pan=.8)
        dev.send_group=AsyncMock(side_effect=OSError('test'))
        with self.assertRaisesRegex(ValueError,'未完成校验'):
            await recall(self.m,self.req)
        self.assertFalse(self.m.restoring)
