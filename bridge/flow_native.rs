//! Experimental FLOW 8 native duplex transport. Started only by the supervisor.
use inferno_aoip::device_server::{
    AtomicSample, DeviceServer, ExternalBufferParameters, MediaClock, PositionReportDestination,
    Sample, Settings,
};
use std::{
    collections::BTreeMap,
    net::Ipv4Addr,
    sync::{
        atomic::{AtomicUsize, Ordering},
        Arc, RwLock,
    },
    thread,
    time::Duration,
};
const RATE: usize = 48000;
const SIZE: usize = 8192;
type Bank = Vec<&'static [AtomicSample]>;

fn bank(n: usize) -> Bank {
    (0..n)
        .map(|_| {
            // Process-lifetime fixed storage. No resizing or non-atomic sample access.
            let v: &'static [AtomicSample] = Box::leak(
                (0..SIZE)
                    .map(|_| AtomicSample::new(0))
                    .collect::<Vec<_>>()
                    .into_boxed_slice(),
            );
            v
        })
        .collect()
}
type Positions = Arc<Vec<AtomicUsize>>;
fn buffers(b: &Bank, positions: Option<&Positions>) -> Vec<ExternalBufferParameters<Sample>> {
    b.iter()
        .enumerate()
        .map(|(k, v)| unsafe {
            // SAFETY: pointers refer to fixed, process-lifetime atomic arrays above.
            ExternalBufferParameters::new(
                v.as_ptr(),
                SIZE,
                1,
                Arc::new(RwLock::new(true)),
                positions.map(|p| PositionReportDestination::new(p.clone(), k)),
            )
        })
        .collect()
}
async fn link(
    server: &mut DeviceServer,
    tx: &Bank,
    rx: &Bank,
    epoch: usize,
    lead: usize,
    tx_next: Arc<AtomicUsize>,
) -> Positions {
    let positions = Arc::new((0..rx.len()).map(|_| AtomicUsize::new(0)).collect());
    let (a, b) = tokio::sync::oneshot::channel();
    server
        .transmit_from_external_buffer(buffers(tx, None), b, tx_next, None)
        .await;
    a.send(epoch + lead).unwrap();
    let (a, b) = tokio::sync::oneshot::channel();
    server
        .receive_to_external_buffer(
            buffers(rx, Some(&positions)),
            b,
            Arc::new(AtomicUsize::new(0)),
            None,
        )
        .await;
    a.send(epoch).unwrap();
    positions
}

mod flow_dsp;
use flow_dsp::{patch, route, Kernel, Servo, N};
use std::{
    ffi::{c_void, CString},
    io::{self, BufRead},
    sync::atomic::{AtomicU32, AtomicU64},
    time::Instant,
};

extern "C" {
    fn flow_background() -> i32;
    fn flow_lock() -> i32;
    fn flow_major_faults() -> std::ffi::c_long;
    fn flow_can_wait(p: *mut c_void, frames: u32) -> i32;
    fn flow_open(p: *mut *mut c_void, name: *const i8, playback: i32, frames: u32) -> i32;
    fn flow_read(p: *mut c_void, out: *mut c_void, samples: *mut i32, frames: u32, recovered: *mut i32) -> i32;
    fn flow_log_events();
    fn flow_write(p: *mut c_void, samples: *const i32, frames: u32) -> i32;
    fn flow_close(p: *mut c_void);
}
struct Pcm(*mut c_void);
impl Pcm {
    fn open(play: bool) -> Self {
        let name = CString::new("hw:F8,0").unwrap();
        let mut ptr = std::ptr::null_mut();
        let err = unsafe { flow_open(&mut ptr, name.as_ptr(), play as i32, N as u32) };
        assert_eq!(err, 0, "ALSA open: {}", io::Error::from_raw_os_error(-err));
        Self(ptr)
    }
    fn read(&self, playback: Option<&Pcm>, buf: &mut [i32; N * 10]) -> (usize, i32) {
        let mut recovered = 0;
        let out = playback.map_or(std::ptr::null_mut(), |p| p.0);
        let r = unsafe { flow_read(self.0, out, buf.as_mut_ptr(), N as u32, &mut recovered) };
        assert!(r >= 0, "ALSA capture: {}", io::Error::from_raw_os_error(-r));
        (r as usize, recovered)
    }
    fn write(&self, buf: &[i32; N * 4]) -> bool {
        let r = unsafe { flow_write(self.0, buf.as_ptr(), N as u32) };
        if r > 0 {
            XRUNS.fetch_add(1, Ordering::Relaxed);
        } else {
            assert_eq!(r, 0, "ALSA playback: {}", io::Error::from_raw_os_error(-r));
        }
        r > 0
    }
}
impl Drop for Pcm {
    fn drop(&mut self) {
        unsafe { flow_close(self.0) }
    }
}

// A DVS receiver can request 60 frames even when discovery advertises 32.
// The two lab transmitters share the same epoch and publication boundary.
// Cumulative packet ages in samples. The last bin includes ages >=100 ms.
static XRUNS: AtomicUsize = AtomicUsize::new(0);
static CAPTURE_RECOVERIES: AtomicUsize = AtomicUsize::new(0);
static BINS: [AtomicUsize; 4801] = [const { AtomicUsize::new(0) }; 4801];
static LATE: AtomicUsize = AtomicUsize::new(0);
static PEAK: AtomicUsize = AtomicUsize::new(0);
static SUM: AtomicU64 = AtomicU64::new(0);
fn rx_packet(age: usize, limit: usize) {
    BINS[age.min(4800)].fetch_add(1, Ordering::Relaxed);
    PEAK.fetch_max(age, Ordering::Relaxed);
    SUM.fetch_add(age as u64, Ordering::Relaxed);
    if age > limit { LATE.fetch_add(1, Ordering::Relaxed); }
}
fn usb_delay(dir: char) -> i32 {
    std::fs::read_to_string(format!("/proc/asound/F8/pcm0{dir}/sub0/status"))
        .ok().and_then(|s| s.lines().find(|l| l.starts_with("delay"))
        .and_then(|l| l.split_once(':')?.1.trim().parse().ok())).unwrap_or(-1)
}
static TX_END: AtomicUsize = AtomicUsize::new(0);
static TX_FPP: AtomicUsize = AtomicUsize::new(0);
static TX_SHORT: AtomicUsize = AtomicUsize::new(0);
static TX_MIN: AtomicUsize = AtomicUsize::new(usize::MAX);
static TX_COUNT: AtomicUsize = AtomicUsize::new(0);
static TX_TRACK: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

// Only the non-RT telemetry thread maintains the display window. Never clear
// packet counters used by the overnight recorder or touch the audio queues.
fn percentile(bins: &[usize]) -> (usize, usize) {
    let count: usize = bins.iter().sum();
    let mut total = 0;
    let p99 = bins.iter().position(|b| {
        total += *b;
        total >= (count * 99 + 99) / 100
    }).unwrap_or(4800);
    (count, p99)
}

fn committed(start: usize, fpp: usize) -> usize {
    let end = TX_END.load(Ordering::Acquire);
    let n = flow_dsp::committed_prefix(end, start, fpp, SIZE);
    if TX_TRACK.load(Ordering::Acquire) {
        TX_FPP.fetch_max(fpp, Ordering::Relaxed);
        TX_COUNT.fetch_add(1, Ordering::Relaxed);
        if n < fpp {
            TX_SHORT.fetch_add(1, Ordering::Relaxed);
        }
        TX_MIN.fetch_min(if n < fpp { 0 } else { end - start - fpp }, Ordering::Relaxed);
    }
    n
}

// The pinned Inferno transmitter backdates its wire timestamp by 24 frames.
const LEAD: usize = 96;
const NET_US: usize = 1188;
const SHIFT: usize = LEAD + NET_US * RATE / 1_000_000 - 24;
const HIST: usize = 256;
struct Control {
    cmd: AtomicU64,
    reset: AtomicU64,
    applied: AtomicU64,
    peaks: [AtomicU32; 14],
    frames: AtomicUsize,
    late: AtomicUsize,
    rx_wait: AtomicUsize,
    rx_gap: AtomicUsize,
    ppm: std::sync::atomic::AtomicI32,
}
fn control(lab: bool) -> Arc<Control> {
    let init = if lab {
        patch("1 2 3 4 5 6 7 8 9 10 1 2 3 4").unwrap()
    } else {
        0
    };
    let ctl = Arc::new(Control {
        cmd: AtomicU64::new(init),
        reset: AtomicU64::new(0),
        applied: AtomicU64::new(0),
        peaks: std::array::from_fn(|_| AtomicU32::new(0)),
        frames: AtomicUsize::new(0),
        late: AtomicUsize::new(0),
        rx_wait: AtomicUsize::new(0),
        rx_gap: AtomicUsize::new(0),
        ppm: std::sync::atomic::AtomicI32::new(0),
    });
    if !lab {
        let cfg = ctl.clone();
        thread::spawn(move || {
            background();
            for l in io::stdin().lock().lines() {
                let Ok(line) = l else { break };
                if let Some(value) = line.strip_prefix("stats ") {
                    if let Ok(token) = value.parse::<u64>() {
                        cfg.reset.store(token, Ordering::Release);
                    }
                    continue;
                }
                let Some(word) = patch(&line) else {
                    break;
                };
                cfg.cmd.store(word, Ordering::Release);
            }
            std::process::exit(2)
        });
        let status = ctl.clone();
        thread::spawn(move || {
            background();
            let mut report = String::new();
            let mut window = String::new();
            let mut interval = String::new();
            let mut previous = [0usize; 4801];
            let mut sequence = 0u64;
            let mut token = 0;
            let mut base = [0usize; 4801];
            let (mut base_sum, mut base_late) = (0, 0);
            let (mut base_gap, mut base_short, mut base_recover) = (0, 0, 0);
            let (mut old_peak, mut old_min) = (0, usize::MAX);
            let mut cycle = 0;
            loop {
                thread::sleep(Duration::from_millis(50));
                unsafe { flow_log_events() };
                let request = status.reset.load(Ordering::Acquire);
                let gap = status.rx_gap.load(Ordering::Relaxed);
                let short = TX_SHORT.load(Ordering::Relaxed);
                let recover = XRUNS.load(Ordering::Relaxed);
                if cycle % 20 == 0 || request != token {
                    let mut bins = [0usize; 4801];
                    let mut sum = SUM.load(Ordering::Relaxed);
                    // Retry a snapshot crossed by an incoming packet, without
                    // blocking or changing the priority of any media thread.
                    for _ in 0..3 {
                        for (v,b) in bins.iter_mut().zip(&BINS) {
                            *v = b.load(Ordering::Relaxed);
                        }
                        let next = SUM.load(Ordering::Relaxed);
                        if sum == next { break; }
                        sum = next;
                    }
                    let late = LATE.load(Ordering::Relaxed);
                    // Difference consecutive snapshots before applying the UI
                    // reset baseline. Use bin counts for a consistent mean.
                    let mut delta = [0usize; 4801];
                    let mut age_sum = 0usize;
                    let mut max_age = 0;
                    for (i, &value) in bins.iter().enumerate() {
                        delta[i] = value - previous[i];
                        if delta[i] > 0 {
                            age_sum += delta[i] * i;
                            max_age = i;
                        }
                    }
                    previous = bins;
                    let (packets, tail) = percentile(&delta);
                    sequence += 1;
                    interval = format!("{sequence} {packets} {age_sum} {max_age} {tail}");
                    let (n, p99) = percentile(&bins);
                    let peak = PEAK.load(Ordering::Relaxed);
                    report = format!("{n} {sum} {} {p99} {late}", old_peak.max(peak));
                    if request != token {
                        token = request;
                        base = bins;
                        base_sum = sum;
                        base_late = late;
                        base_gap = gap;
                        base_short = short;
                        base_recover = recover;
                        old_peak = old_peak.max(PEAK.swap(0, Ordering::Relaxed));
                        old_min = old_min.min(TX_MIN.swap(usize::MAX, Ordering::Relaxed));
                        window = String::from("0 0 0 0 0");
                        cycle = 0;
                    } else if token != 0 {
                        for (v,b) in bins.iter_mut().zip(&base) { *v -= b; }
                        let (count, pct) = percentile(&bins);
                        window = format!("{count} {} {peak} {pct} {}", sum-base_sum, late-base_late);
                    } else {
                        window.clone_from(&report);
                    }
                }
                cycle += 1;
                let ready = TX_MIN.load(Ordering::Relaxed);
                let peak = status
                    .peaks
                    .each_ref()
                    .map(|v| v.swap(0, Ordering::Relaxed));
                println!(
                    "{} {} {} {} {} {} {} {} {} {} {} {} {} {} {} {} {} {} {} {} {} {:?}",
                    status.applied.load(Ordering::Acquire),
                    status.frames.load(Ordering::Relaxed),
                    status.late.load(Ordering::Relaxed),
                    status.ppm.load(Ordering::Relaxed),
                    status.rx_wait.load(Ordering::Relaxed),
                    gap,
                    TX_FPP.load(Ordering::Relaxed),
                    short, old_min.min(ready) as isize,
                    report, recover, usb_delay('c'), usb_delay('p'),
                    token, window, gap-base_gap, short-base_short, ready as isize, recover-base_recover,
                    interval, CAPTURE_RECOVERIES.load(Ordering::Relaxed), peak
                );
            }
        });
    }
    ctl
}

async fn start(
    name: &str,
    ip: Ipv4Addr,
    id: &str,
    path: &str,
    port: u16,
    tx: usize,
    rx: usize,
) -> DeviceServer {
    let mut cfg = BTreeMap::new();
    for (k, v) in [
        ("NAME", name.into()),
        ("DEVICE_ID", id.into()),
        ("TX_CHANNELS", tx.to_string()),
        ("RX_CHANNELS", rx.to_string()),
        ("BIND_IP", ip.to_string()),
        ("SAMPLE_RATE", RATE.to_string()),
        ("CLOCK_PATH", path.into()),
        ("TX_LATENCY_NS", (NET_US * 1000).to_string()),
        ("RX_LATENCY_NS", (NET_US * 1000).to_string()),
    ] {
        cfg.insert(k.to_string(), v);
    }
    if port != 0 {
        cfg.insert("ALT_PORT".into(), port.to_string());
        cfg.insert("PROCESS_ID".into(), port.to_string());
    }
    let mut s = Settings::new(name, name, Some(ip), &cfg);
    s.make_rx_channels(rx);
    s.make_tx_channels(tx);
    DeviceServer::start(s).await
}
fn lab_clock() {
    let iface = std::fs::read_to_string("/proc/net/dev").unwrap();
    assert_eq!(
        iface
            .lines()
            .skip(2)
            .map(|s| s.split(':').next().unwrap().trim())
            .collect::<Vec<_>>(),
        vec!["lo"]
    );
    assert_ne!(
        std::fs::read_link("/proc/self/ns/net").unwrap(),
        std::path::PathBuf::from(std::env::var("FLOW8_HOST_NETNS").unwrap())
    );
    let mut srv = usrvclock::Server::new("/tmp/native-clock".into()).unwrap();
    thread::spawn(move || loop {
        srv.send(usrvclock::ClockOverlay {
            clock_id: 1,
            last_sync: 0,
            shift: 0,
            freq_scale: 0.,
        });
        thread::sleep(Duration::from_millis(50));
    });
}
fn now(c: &MediaClock, epoch: usize) -> usize {
    c.wrapping_now_in_timebase(RATE as u64)
        .unwrap()
        .checked_sub(epoch)
        .expect("clock moved backwards")
}
fn sine(i: usize, ch: usize) -> i32 {
    let hz = (ch + 5) * 100;
    ((i % 48000) as f64 * std::f64::consts::TAU * hz as f64 / 48000.)
        .sin()
        .mul_add(100_000_000., 0.) as i32
}
fn background() {
    let err = unsafe { flow_background() };
    assert_eq!(
        err,
        0,
        "background scheduling: {}",
        io::Error::from_raw_os_error(-err)
    );
}

fn main() {
    // block_on stays on the launching audio thread. Inferno's independent
    // flows TX/RX threads are created from it, not from the control workers.
    let mut runtime = tokio::runtime::Builder::new_multi_thread();
    runtime.worker_threads(2).enable_all();
    if !(std::env::args().nth(1).as_deref() == Some("--lab")
        && std::env::var("LAB_SHARED_RR").as_deref() == Ok("1"))
    {
        runtime.on_thread_start(background);
    }
    runtime.build().unwrap().block_on(run());
}
async fn run() {
    let args: Vec<String> = std::env::args().collect();
    let lab = args.get(1).map(String::as_str) == Some("--lab");
    inferno_aoip::device_server::RX_PACKET.set(rx_packet).unwrap();
    inferno_aoip::device_server::TX_COMMITTED.set(committed).unwrap();
    TX_TRACK.store(!lab, Ordering::Release);
    if lab {
        lab_clock();
    }
    let _ = env_logger::try_init();
    let mut a = if lab {
        start(
            "TestA",
            Ipv4Addr::LOCALHOST,
            "02f8000000000101",
            "/tmp/native-clock",
            9000,
            10,
            4,
        )
        .await
    } else {
        assert_eq!(args.len(), 5);
        assert!(matches!(args[1].as_str(), "--monitor" | "--return"));
        let ip: Ipv4Addr = args[2].parse().unwrap();
        assert!(!ip.is_loopback() && !ip.is_unspecified() && !ip.is_multicast());
        let addr = std::process::Command::new("ip")
            // Auto-IP on a direct Dante cable is scope link. Match only
            // the local inet field, never the broadcast or peer address.
            .args(["-4", "-o", "addr", "show", "dev", "eno1"])
            .output()
            .unwrap();
        assert!(
            addr.status.success()
                && String::from_utf8_lossy(&addr.stdout)
                    .lines()
                    .filter_map(|line| line.split_once(" inet ")?.1.split_whitespace().next())
                    .any(|s| s.split('/').next() == Some(args[2].as_str()))
        );
        start("FLOW8-Inferno", ip, &args[3], &args[4], 0, 10, 4).await
    };
    let mut b = if lab {
        Some(
            start(
                "TestB",
                Ipv4Addr::LOCALHOST,
                "02f8000000000202",
                "/tmp/native-clock",
                9100,
                4,
                10,
            )
            .await,
        )
    } else {
        None
    };
    if let Some(peer) = &b {
        let mut other = peer.get_realtime_clock_receiver();
        loop {
            other.update();
            if other.get().is_some() {
                break;
            }
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    }
    let mut recv = a.get_realtime_clock_receiver();
    let mut clock = MediaClock::new(false);
    loop {
        recv.update();
        if let Some(v) = recv.get() {
            clock.update_overlay(*v);
            break;
        }
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
    let epoch = clock.wrapping_now_in_timebase(RATE as u64).unwrap();
    let (tx, rx) = (bank(10), bank(4));
    let (bt, br) = if lab {
        (bank(4), bank(10))
    } else {
        (vec![], vec![])
    };
    let next_a = Arc::new(AtomicUsize::new(0));
    let next_b = Arc::new(AtomicUsize::new(0));
    let rx_pos = link(&mut a, &tx, &rx, epoch, LEAD, next_a.clone()).await;
    let mut br_pos = Arc::new(Vec::new());
    if let Some(peer) = &mut b {
        br_pos = link(peer, &bt, &br, epoch, LEAD, next_b.clone()).await;
        for i in 0..10 {
            peer.subscribe(i, &format!("TX {}", i + 1), &a.self_info.friendly_hostname)
                .await;
        }
        for i in 0..4 {
            a.subscribe(
                i,
                &format!("TX {}", i + 1),
                &peer.self_info.friendly_hostname,
            )
            .await;
        }
    }
    let ctl = control(lab);
    let kernel = Kernel::new();
    let capture = (!lab).then(|| Pcm::open(false));
    let playback = (args[1] == "--return").then(|| Pcm::open(true));
    let mut raw = [0i32; N * 10];
    let mut out = [0i32; N * 4];
    let mut reprime = false;
    let mut input = [[0i32; HIST]; 10];
    let mut usb = HIST;
    let mut server_pos = 0usize;
    let mut servo = None;
    let mut peaks = [0u32; 14];
    let mut bad = [0usize; 14];
    let mut loops = 0;
    let mut last_sync = Instant::now();

    let mut errs = 0usize;
    let direct = patch("1 2 3 4 5 6 7 8 9 10 1 2 3 4").unwrap();
    let cross = patch("10 10 0 4 5 6 7 8 3 1 4 0 1 1").unwrap();
    let lab_route = |index: usize| match (index / 12000) % 5 {
        2 => cross,
        3 => 0,
        _ => direct,
    };
    let passes = if lab {
        std::env::var("LAB_PASSES")
            .map(|s| s.parse::<usize>().unwrap())
            .unwrap_or(1)
    } else {
        1
    };
    assert!((1..=32).contains(&passes));
    let mut checked = 0;
    let mut max_late = 0;
    let mut misses = [0usize; 5];
    let mut max_frames = 0;
    let mut hist = [0usize; 241];
    let mut overdue = 0;
    let observe = lab && std::env::var("LAB_OBSERVE").as_deref() == Ok("1");
    let mut waiting = 0usize;
    let mut gaps = 0usize;
    let mut max_gap = 0usize;
    // Bounded, in-memory observations. Never format/print in the timed loop.
    let mut faults = Vec::with_capacity(if lab { 24 } else { 0 });
    let mut last_observed = [0usize; 14];
    let mut stalled = [false; 14];
    let mut behind = 0usize;
    let mut rechecked = 0usize;
    let mut recovered = 0usize;
    let mut corrupt = 0usize;
    let mut pending = [[(0usize, 0usize, 0i32); 14 * N]; 16];
    let mut counts = [0usize; 16];
    let mut trace = [(0usize, 0i32, 0i32); 5];
    let lock_error = unsafe { flow_lock() };
    if lock_error != 0 {
        eprintln!(
            "native: current mappings not locked: {}",
            io::Error::from_raw_os_error(-lock_error)
        );
    }
    let mut major_start = 0;
    let mut target = now(&clock, epoch) + 240;
    loop {
        if lab && loops == 16000 {
            major_start = unsafe { flow_major_faults() };
            TX_TRACK.store(true, Ordering::Release);
        }
        let mut avail = 0;
        let mut capture_reset = 0;
        if let Some(c) = &capture {
            (avail, capture_reset) = c.read(playback.as_ref(), &mut raw);
            if capture_reset == 2 {
                reprime = true;
            }
        } else {
            for j in 0..N {
                for k in 0..10 {
                    raw[j * 10 + k] = sine(target + j, k);
                }
            }
            let until = target + N;
            while now(&clock, epoch) < until {
                let us = until.saturating_sub(now(&clock, epoch)) * 1_000_000 / RATE;
                if us > 25 {
                    thread::sleep(Duration::from_micros((us - 15) as u64));
                } else {
                    std::hint::spin_loop();
                }
            }
        }
        if recv.update() {
            if let Some(v) = recv.get() {
                clock.update_overlay(*v);
                last_sync = Instant::now();
            }
        }
        assert!(
            last_sync.elapsed() < Duration::from_secs(3),
            "clock updates stopped"
        );
        let tick = now(&clock, epoch);
        let measured = if lab {
            target
        } else {
            tick.checked_sub(N + avail).expect("capture clock")
        };
        assert!(measured >= TAPS_GUARD);
        if capture_reset != 0 {
            // Discard lost time, without stretching or replaying old samples.
            // Long discontinuities still go through the supervisor.
            if servo.is_some() {
                assert!(measured >= server_pos && measured-server_pos < SIZE/2,
                        "USB_PCM capture discontinuity too large: next={server_pos} measured={measured}");
                for t in server_pos..measured {
                    for lane in &tx {
                        lane[t % SIZE].store(0, Ordering::Relaxed);
                        lane[(t + SIZE/2) % SIZE].store(0, Ordering::Relaxed);
                    }
                    for lane in &rx {
                        lane[(t + SIZE/2) % SIZE].store(0, Ordering::Relaxed);
                    }
                }
            }
            input.fill([0; HIST]);
            servo = None;
            CAPTURE_RECOVERIES.fetch_add(1, Ordering::Relaxed);
        }
        let pll = servo.get_or_insert_with(|| {
            server_pos = measured;
            Servo::new(measured)
        });
        pll.follow(measured).unwrap();
        let start = pll.media;
        let end = start + pll.step * N as f64;
        let mut cfg = ctl.cmd.load(Ordering::Acquire);
        if lab {
            cfg = lab_route(loops);
        }
        let mut returned = [0i32; N * 4];
        for j in 0..N {
            for k in 0..10 {
                let x = raw[j * 10 + k];
                input[k][(usb + j) % HIST] = x;
                peaks[k] = peaks[k].max(x.unsigned_abs());
            }
        }
        let first = server_pos;
        while (server_pos as f64) < end {
            let pos = usb as f64 + (server_pos as f64 - start) / pll.step;
            let phase = kernel.phase(pos);
            for k in 0..10 {
                let x = route(cfg, k)
                    .map(|src| phase.sample(|i| input[src][i % HIST]))
                    .unwrap_or(0);
                tx[k][server_pos % SIZE].store(x, Ordering::Relaxed);
                // A failed producer must not leave a loop of old audio behind.
                tx[k][(server_pos + SIZE / 2) % SIZE].store(0, Ordering::Relaxed);
            }
            for k in 0..4 {
                rx[k][(server_pos + SIZE / 2) % SIZE].store(0, Ordering::Relaxed);
                if lab {
                    bt[k][(server_pos + SIZE / 2) % SIZE].store(0, Ordering::Relaxed);
                    bt[k][server_pos % SIZE].store(sine(server_pos, k + 10), Ordering::Relaxed);
                }
            }
            if lab {
                for lane in &br {
                    lane[(server_pos + SIZE / 2) % SIZE].store(0, Ordering::Relaxed);
                }
            }
            server_pos += 1;
        }
        TX_END.store(server_pos, Ordering::Release);
        let age = now(&clock, epoch).saturating_sub(first);
        if age + TX_FPP.load(Ordering::Relaxed).max(32) >= LEAD {
            ctl.late.fetch_add(1, Ordering::Relaxed);
        }
        // Publish TX before waiting for RX. Inferno reports a one-past-end
        // position with release ordering for each channel, including silence.
        let needed = (start + pll.step * (N - 1) as f64).floor() as usize + 1;
        let mut ready = [0usize; 14];
        let mut waited = false;
        let mut wait_start = None;
        let mut delayed = false;
        loop {
            let mut recent = false;
            for (k, pos) in br_pos.iter().chain(rx_pos.iter()).enumerate() {
                let n = pos.load(Ordering::Acquire);
                ready[k] = n;
                if n != last_observed[k] {
                    last_observed[k] = n;
                    stalled[k] = false;
                }
                recent |= !stalled[k] && n != 0 && n < needed && needed - n <= 64;
            }
            if !recent || observe {
                break;
            }
            delayed = true;
            let start_wait = wait_start.get_or_insert_with(Instant::now);
            // Drain queued capture before another wait.
            if avail >= N || now(&clock, epoch).saturating_sub(first) >= 62
                || start_wait.elapsed() >= Duration::from_micros(1030)
                || playback
                    .as_ref()
                    .is_some_and(|p| unsafe { flow_can_wait(p.0, N as u32) } == 0)
            {
                break;
            }
            waited = true;
            thread::sleep(Duration::from_micros(18));
        }
        if waited {
            waiting += 1;
            ctl.rx_wait.fetch_add(1, Ordering::Relaxed);
        }
        if delayed {
            // Do not repeatedly wait on disconnected channels. Re-arm only
            // when the writer reports a new position.
            let mut timed_out = false;
            for (k, &n) in ready.iter().enumerate() {
                if n > 0 && n < needed && !stalled[k] && needed - n <= 64 {
                    timed_out = true;
                    stalled[k] = true;
                }
            }
            if timed_out {
                ctl.rx_gap.fetch_add(1, Ordering::Relaxed);
            }
        }
        let off = br_pos.len();
        for j in 0..N {
            let t = start + pll.step * j as f64;
            let phase = kernel.phase(t);
            for k in 0..4 {
                let x = phase.sample(|i| {
                    if i < ready[off + k] {
                        rx[k][i % SIZE].load(Ordering::Relaxed)
                    } else {
                        0
                    }
                });
                returned[j * 4 + k] = x;
                peaks[10 + k] = peaks[10 + k].max(x.unsigned_abs());
            }
            for k in 0..4 {
                out[j * 4 + k] = route(cfg, k + 10)
                    .map(|src| returned[j * 4 + src])
                    .unwrap_or(0);
            }
        }
        if let Some(p) = &playback {
            // After an underrun the old capture backlog must not become a
            // permanent extra playback queue. Prime only at the live edge.
            if !reprime || avail < N {
                reprime = p.write(&out);
            }
        }
        ctl.applied.store(cfg, Ordering::Release);
        if lab && loops >= 16000 {
            checked += N;
            max_late = max_late.max(age);
            let gap = needed.saturating_sub(*ready.iter().min().unwrap());
            gaps += usize::from(gap > 0);
            max_gap = max_gap.max(gap);
            if gap > 0 && faults.len() < 24 {
                // Inferno publishes the earliest timestamp of the next unsent
                // packet across all flows. Convert into the receiver's timebase.
                let ahead = |next: &AtomicUsize| {
                    next.load(Ordering::Acquire)
                        .wrapping_sub(epoch)
                        .wrapping_add(SHIFT - LEAD)
                        .wrapping_sub(needed) as isize
                };
                let deficit = |v: &[usize]| needed.saturating_sub(*v.iter().min().unwrap());
                faults.push((
                    loops,
                    age,
                    now(&clock, epoch).saturating_sub(first),
                    deficit(&ready[..10]),
                    ahead(&next_a),
                    deficit(&ready[10..]),
                    ahead(&next_b),
                ));
            }
            let slot = loops % 16;
            // Re-read the same unmodified slot 4 ms later for diagnosis only.
            // The first read alone determines pass/fail.
            for &(lane, index, expected) in &pending[slot][..counts[slot]] {
                let bank = if lane < 10 { br[lane] } else { rx[lane - 10] };
                rechecked += 1;
                if bank[index % SIZE]
                    .load(Ordering::Relaxed)
                    .abs_diff(expected)
                    <= 384
                {
                    recovered += 1;
                }
            }
            counts[slot] = 0;
            for j in 0..N {
                let i = target + j;
                let mut mismatch = false;
                for k in 0..14 {
                    // TX patch took effect when the source block was published.
                    // USB return is patched locally on the current block.
                    let routes = if k < 10 {
                        lab_route((loops * N + j - SHIFT) / N)
                    } else {
                        cfg
                    };
                    let expected = route(routes, k)
                        .map(|src| sine(i - SHIFT - 8, src + if k < 10 { 0 } else { 10 }))
                        .unwrap_or(0);
                    let got = if k < 10 {
                        if i < ready[k] {
                            br[k][i % SIZE].load(Ordering::Relaxed)
                        } else {
                            0
                        }
                    } else {
                        out[j * 4 + k - 10]
                    };
                    if got.abs_diff(expected) > 384 {
                        if trace[(loops / 12000) % 5].0 == 0 {
                            trace[(loops / 12000) % 5] = (k + 1, expected, got);
                        }
                        let index = if k < 10 { i } else { i - 8 };
                        let lane = if k < 10 {
                            k
                        } else {
                            10 + route(routes, k).unwrap()
                        };
                        if ready[lane] <= index {
                            behind += 1;
                        } else {
                            corrupt += 1;
                        }
                        pending[slot][counts[slot]] = (lane, index, expected);
                        counts[slot] += 1;
                        bad[k] += 1;
                        mismatch = true;
                    }
                }
                misses[(loops / 12000) % 5] += mismatch as usize;
                errs += mismatch as usize;
            }
            let measured_frames = now(&clock, epoch).saturating_sub(first) + SHIFT + 8;
            hist[measured_frames.min(240)] += 1;
            max_frames = max_frames.max(measured_frames);
            overdue += (measured_frames >= 240) as usize;
        }
        loops += 1;
        usb += N;
        target += N;
        pll.media = end;
        if loops % 40 == 0 {
            for (dst, x) in ctl.peaks.iter().zip(peaks) {
                dst.fetch_max(x, Ordering::Relaxed);
            }
            peaks.fill(0);
            ctl.ppm
                .store(((pll.step - 1.) * 1e6) as i32, Ordering::Relaxed);
            ctl.frames.fetch_add(40 * N, Ordering::Relaxed);
        }
        if lab && loops >= 60000 * passes {
            break;
        }
    }
    let major_end = unsafe { flow_major_faults() };
    TX_TRACK.store(false, Ordering::Release);
    let fpp = TX_FPP.load(Ordering::Relaxed);
    let short = TX_SHORT.load(Ordering::Relaxed);
    let packets = TX_COUNT.load(Ordering::Relaxed);
    let slack = TX_MIN.load(Ordering::Relaxed);
    println!("TX packets={packets} fpp_max={fpp} short_packets={short} min_ready_frames={slack}");
    println!(
        "MEMORY locked={} major_start={major_start} major_end={major_end}",
        lock_error == 0
    );
    for (block, publish, read, forward, next_a, back, next_b) in faults {
        println!("DEFICIT block={block} publish={publish} read={read} forward={forward} next_a={next_a} back={back} next_b={next_b}");
    }
    let percentile = |q: usize| {
        let mut n = 0;
        hist.iter()
            .position(|&v| {
                n += v;
                n * 1000 >= q * (checked / N)
            })
            .unwrap() as f64
            / 48.
    };
    println!(
        "TIMING lead={LEAD} net_us={NET_US} p50={:.3} p99={:.3} p999={:.3}",
        percentile(500),
        percentile(990),
        percentile(999)
    );
    println!("RX observe={observe} waited={waiting} incomplete={gaps} max_gap={max_gap} behind={behind} committed_bad={corrupt} rechecked={rechecked} recovered={recovered}");
    println!(
        "STAGES errors={misses:?} trace={trace:?} over5={overdue} max_ms={:.3}",
        max_frames as f64 / 48.
    );
    println!("NATIVE frames={checked} bad={errs} channels={bad:?} max_producer_age={max_late} late_blocks={}",ctl.late.load(Ordering::Relaxed));
    if let Some(peer) = b {
        peer.shutdown().await;
    }
    a.shutdown().await;
    assert!(packets > 0);
    assert_eq!(short, 0);
    if std::env::var("LAB_DVS").as_deref() == Ok("1") {
        assert_eq!(fpp, 60);
    }
    assert_eq!(errs, 0);
    assert_eq!(overdue, 0);
    assert_eq!(gaps, 0);
}
const TAPS_GUARD: usize = 32;
