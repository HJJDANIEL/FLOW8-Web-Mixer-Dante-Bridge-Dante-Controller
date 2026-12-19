//! Streaming sample-rate matching between FLOW 8 USB and the network clock.
//! No allocation, IO, file parsing or locks in the converter.
pub const N: usize = 12;
// A single contiguous prefix is safe for all channels in one packet.
// Reject wrapped pre-roll timestamps and positions cleared half a ring ahead.
pub fn committed_prefix(end: usize, start: usize, fpp: usize, size: usize) -> usize {
    match end.checked_sub(start) {
        Some(n) if n <= size / 2 => n.min(fpp),
        _ => 0,
    }
}
const HALF: isize = 8;
const TAPS: usize = 16;
const PHASES: usize = 1024;

pub struct Kernel(Vec<[f64; TAPS]>);
pub struct Phase<'a>(usize, &'a [f64; TAPS]);
impl Kernel {
    pub fn new() -> Self {
        let mut bank = vec![[0.; TAPS]; PHASES];
        for (p, row) in bank.iter_mut().enumerate() {
            let mut sum = 0.;
            for (j, v) in row.iter_mut().enumerate() {
                let x = (j as isize - HALF + 1) as f64 - p as f64 / PHASES as f64;
                let w = x * std::f64::consts::PI;
                *v = if x == 0. {
                    1.
                } else {
                    w.sin() / w * (w / 8.).sin() / (w / 8.)
                };
                sum += *v;
            }
            for v in row {
                *v /= sum;
            }
        }
        Self(bank)
    }
    pub fn phase(&self, t: f64) -> Phase<'_> {
        let n = t.floor() as usize;
        let p = ((t.fract() * PHASES as f64) as usize).min(PHASES - 1);
        Phase(n, &self.0[p])
    }
}
impl Phase<'_> {
    pub fn sample(&self, mut read: impl FnMut(usize) -> i32) -> i32 {
        let mut sum = 0.;
        for (j, k) in self.1.iter().enumerate() {
            sum += *k * read(self.0 + j + 1 - TAPS) as f64;
        }
        sum.round() as i32
    }
}

pub struct Servo {
    pub media: f64,
    pub step: f64,
    filtered: f64,
    integral: f64,
}
impl Servo {
    pub fn new(start: usize) -> Self {
        Self {
            media: start as f64,
            step: 1.,
            filtered: 0.,
            integral: 0.,
        }
    }
    // Use a smoothed phase error to reject scheduler jitter. A discontinuity
    // forces a restart rather than stretching audio to conceal a clock jump.
    pub fn follow(&mut self, measured: usize) -> Result<(), &'static str> {
        let err = measured as f64 - self.media;
        if err.abs() > 96. {
            return Err("clock discontinuity");
        }
        self.filtered += (err - self.filtered) * 0.0025;
        self.integral = (self.integral + self.filtered * 0.000000004).clamp(-0.0006, 0.0006);
        self.step = 1. + (self.integral + self.filtered * 0.000030).clamp(-0.001, 0.001);
        Ok(())
    }
}

pub fn route(word: u64, ch: usize) -> Option<usize> {
    let n = ((word >> (4 * ch)) & 15) as usize;
    n.checked_sub(1)
}
pub fn patch(line: &str) -> Option<u64> {
    let mut src = line.split_whitespace();
    let mut word = 0u64;
    for ch in 0..14 {
        let n = src.next()?.parse::<u64>().ok()?;
        if n > if ch < 10 { 10 } else { 4 } {
            return None;
        }
        word |= n << (4 * ch);
    }
    if src.next().is_some() {
        return None;
    }
    Some(word)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn check_actual_packet_end() {
        assert_eq!(committed_prefix(148, 100, 32, 8192), 32);
        assert_eq!(committed_prefix(148, 100, 60, 8192), 48);
        assert_eq!(committed_prefix(160, 100, 60, 8192), 60);
        assert_eq!(committed_prefix(160, 161, 60, 8192), 0);
        assert_eq!(committed_prefix(160, usize::MAX, 60, 8192), 0);
        assert_eq!(committed_prefix(5000, 100, 60, 8192), 0);
    }
    #[test]
    fn clock_drift() {
        for ppm in [-300., -90., 0., 100., 300.] {
            let mut s = Servo::new(100000);
            for j in 0..240000 {
                let time = 100000. + j as f64 * N as f64 * (1. + ppm * 1e-6);
                let jitter = (j * 7919 % 7) as f64 - 3.;
                s.follow((time + jitter).round() as usize).unwrap();
                if j > 20000 {
                    assert!((s.media - time).abs() < 2.);
                }
                s.media += N as f64 * s.step;
            }
            assert!(s.follow(1).is_err());
        }
    }
    #[test]
    fn samples() {
        let k = Kernel::new();
        for j in 0..1024 {
            let t = 512. + j as f64 / 1024.;
            assert_eq!(k.phase(t).sample(|_| 1234567), 1234567);
            assert!((k.phase(t).sample(|i| i as i32 * 1000) as f64 - (t - 8.) * 1000.).abs() < 30.);
        }
    }
    #[test]
    fn mappings() {
        let w = patch("10 10 3 4 5 6 7 8 0 0 4 0 1 3").unwrap();
        assert_eq!(route(w, 0), Some(9));
        assert_eq!(route(w, 11), None);
        assert_eq!(route(w, 13), Some(2));
        assert!(patch("1 2 3 4 5 6 7 8 0 0 5 2 3 4").is_none());
    }
}
