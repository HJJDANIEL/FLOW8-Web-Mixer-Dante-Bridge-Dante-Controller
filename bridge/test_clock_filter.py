import math
import unittest

if __package__:
    from .clock_filter import Discipline, offset, decode, WIRE, RAW, HOLD_NS
else:
    from clock_filter import Discipline, offset, decode, WIRE, RAW, HOLD_NS


class ClockTest(unittest.TestCase):
    def test_replay_overnight_shifts(self):
        for jump in (-1_611_384, 1_165_203, -1_060_760):
            clock = Discipline()
            step = 200_000_000
            epoch = 45_000_000_000_000
            clock.advance(0,(0,epoch,0.),True)
            for i in range(1,181):
                now = step*i
                old = offset(clock.out,now)
                source = (now,epoch+jump,0.) if i>=29 else None
                packet = clock.advance(now,source,i>=29)
                new = decode(packet)
                self.assertEqual(old,offset(new,now))
                self.assertLessEqual(abs(new[2]),120e-6)
                if i==27:
                    self.assertEqual(clock.mode,"holdover")
                    self.assertEqual(old,epoch)
            self.assertLess(abs(clock.error),1000)
            self.assertEqual((clock.mode,clock.holds,clock.corrections),("locked",1,1))

    def test_no_lock_from_invalid_or_replayed_samples(self):
        c = Discipline()
        self.assertIsNone(c.advance(0,(0,5,0.),False))
        c.advance(1,(1,5,0.),True)
        for bad in ((1,5,0.), (HOLD_NS+1,5,0.), (HOLD_NS,8_000_000,0.)):
            self.assertIsNotNone(c.advance(HOLD_NS,bad,True))
            self.assertEqual(c.mode,"holdover")
        self.assertIsNone(c.advance(HOLD_NS+1,None,True))
        self.assertEqual(c.mode,"expired")
        self.assertIsNone(decode(b"VC"))
        for base,rate in [(1,0.),(RAW,math.nan),(RAW,math.inf)]:
            self.assertIsNone(decode(WIRE.pack(b"VC",1,0,1,base,0,0,rate)))

    def test_discard_unlocked_overlays_and_do_not_hold_a_slew(self):
        c=Discipline()
        c.advance(0,(0,0,0.),True)
        for i in range(1,7):
            now=i*200_000_000
            c.advance(now,(now,1_500_000,0.),True)
        self.assertEqual(c.mode,"slewing")
        for i in range(7,18):
            now=i*200_000_000
            c.advance(now,(now,0,0.),False)
        self.assertEqual(c.last,1_200_000_000)
        self.assertEqual(c.mode,"holdover")
        self.assertEqual(c.out[2],0.)
