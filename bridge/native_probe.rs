//! Isolated benchmark of Inferno external buffers, without USB or PipeWire.
use inferno_aoip::device_server::{
    AtomicSample, DeviceServer, ExternalBufferParameters, MediaClock, Sample, Settings,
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
const SIZE: usize = 32768;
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
fn buffers(b: &Bank) -> Vec<ExternalBufferParameters<Sample>> {
    b.iter()
        .map(|v| unsafe {
            // SAFETY: pointers refer to fixed, process-lifetime atomic arrays above.
            ExternalBufferParameters::new(v.as_ptr(), SIZE, 1, Arc::new(RwLock::new(true)), None)
        })
        .collect()
}
async fn device(name: &str, port: u16, tx: usize, rx: usize, lat: usize) -> DeviceServer {
    let mut cfg = BTreeMap::new();
    for (k, v) in [
        ("NAME", name.to_string()),
        ("PROCESS_ID", port.to_string()),
        ("ALT_PORT", port.to_string()),
        ("TX_CHANNELS", tx.to_string()),
        ("RX_CHANNELS", rx.to_string()),
        ("BIND_IP", "127.0.0.1".into()),
        ("SAMPLE_RATE", RATE.to_string()),
        ("CLOCK_PATH", "/tmp/probe-clock".into()),
        ("TX_LATENCY_NS", lat.to_string()),
        ("RX_LATENCY_NS", lat.to_string()),
    ] {
        cfg.insert(k.to_string(), v);
    }
    let mut s = Settings::new(name, name, Some(Ipv4Addr::LOCALHOST), &cfg);
    s.make_rx_channels(rx);
    s.make_tx_channels(tx);
    DeviceServer::start(s).await
}
async fn link(server: &mut DeviceServer, tx: &Bank, rx: &Bank, epoch: usize, lead: usize) {
    let (a, b) = tokio::sync::oneshot::channel();
    server
        .transmit_from_external_buffer(buffers(tx), b, Arc::new(AtomicUsize::new(0)), None)
        .await;
    a.send(epoch + lead).unwrap();
    let (a, b) = tokio::sync::oneshot::channel();
    server
        .receive_to_external_buffer(buffers(rx), b, Arc::new(AtomicUsize::new(0)), None)
        .await;
    a.send(epoch).unwrap();
}
fn signal(i: usize, ch: usize) -> i32 {
    (((i % 65536 + 1) * 16 + ch) as i32) * 1024
}
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn native_duplex() {
    assert_ne!(
        std::fs::read_link("/proc/self/ns/net").unwrap(),
        std::path::PathBuf::from(std::env::var("FLOW8_HOST_NETNS").unwrap())
    );
    assert!(std::fs::read_dir("/sys/class/net").unwrap().count() > 0);
    let iface = std::fs::read_to_string("/proc/net/dev").unwrap();
    assert_eq!(
        iface
            .lines()
            .skip(2)
            .map(|s| s.split(':').next().unwrap().trim())
            .collect::<Vec<_>>(),
        vec!["lo"]
    );
    let arg = |k: &str, d: usize| {
        std::env::var(k)
            .map(|s| s.parse::<usize>().unwrap())
            .unwrap_or(d)
    };
    let us = arg("PROBE_US", 2000);
    let block = arg("BLOCK", 24);
    let lead = arg("LEAD", 96);
    assert!((32..=960).contains(&lead));
    let secs = arg("SECONDS_TEST", 10);
    assert!(
        (500..=10000).contains(&us)
            && us % 125 == 0
            && (1..=96).contains(&block)
            && (1..=600).contains(&secs)
    );
    let _ = env_logger::try_init();
    let mut clock_server = usrvclock::Server::new("/tmp/probe-clock".into()).unwrap();
    thread::spawn(move || loop {
        clock_server.send(usrvclock::ClockOverlay {
            clock_id: 1,
            last_sync: 0,
            shift: 0,
            freq_scale: 0.0,
        });
        thread::sleep(Duration::from_millis(30));
    });
    let mut a = device("NativeA", 9000, 10, 4, us * 1000).await;
    let mut b = device("NativeB", 9100, 4, 10, us * 1000).await;
    let mut c = MediaClock::new(false);
    for server in [&a, &b] {
        let mut recv = server.get_realtime_clock_receiver();
        loop {
            recv.update();
            if let Some(v) = recv.get() {
                c.update_overlay(*v);
                break;
            }
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    }
    let now = || c.wrapping_now_in_timebase(RATE as u64).unwrap() as usize;
    let epoch = now();
    let (at, ar, bt, br) = (bank(10), bank(4), bank(4), bank(10));
    link(&mut a, &at, &ar, epoch, lead).await;
    link(&mut b, &bt, &br, epoch, lead).await;
    for i in 0..10 {
        b.subscribe(i, &format!("TX {}", i + 1), &a.self_info.friendly_hostname)
            .await;
    }
    for i in 0..4 {
        a.subscribe(i, &format!("TX {}", i + 1), &b.self_info.friendly_hostname)
            .await;
    }
    let src: Vec<_> = at.iter().chain(bt.iter()).collect();
    let dst: Vec<_> = br.iter().chain(ar.iter()).collect();
    // Pinned Inferno reads the TX ring at packet time. Publish live frames
    // 'lead' frames ahead so the complete packet is available before send.
    let expected = lead + us * RATE / 1_000_000 - 24;
    let mut shift = expected;
    let mut offsets = [0usize; 2048];
    let mut cursor = now() - epoch;
    let begin = cursor + RATE * 4;
    let end = begin + secs * RATE;
    let mut miss = [0usize; 14];
    let mut gaps = 0;
    let mut worst = 0;
    let mut consecutive = 0;
    let mut lags = Vec::with_capacity(secs * RATE / block + 2);
    while cursor + block <= end {
        let tick = now() - epoch;
        if tick < cursor + block {
            let wait = (cursor + block - tick) * 1_000_000 / RATE;
            if wait > 75 {
                thread::sleep(Duration::from_micros((wait - 65) as u64));
            } else {
                std::hint::spin_loop();
            }
            continue;
        }
        for i in cursor..cursor + block {
            for (ch, v) in src.iter().enumerate() {
                v[i % SIZE].store(signal(i, ch), Ordering::Relaxed);
            }
        }
        if cursor < begin && cursor + RATE >= begin {
            for i in cursor..cursor + block {
                let y = dst[0][i % SIZE].load(Ordering::Relaxed);
                if y > 512 {
                    let frame = (((y + 512) / 1024) as usize / 16).wrapping_sub(1);
                    let offset = i.wrapping_sub(frame) % 65536;
                    if offset < offsets.len() {
                        offsets[offset] += 1;
                    }
                }
            }
            if cursor + block >= begin {
                shift = offsets
                    .iter()
                    .enumerate()
                    .max_by_key(|(_, count)| **count)
                    .unwrap()
                    .0;
                println!(
                    "SYNC expected={expected} actual={shift} hits={} sample={} cursor={cursor}",
                    offsets[shift],
                    dst[0][cursor % SIZE].load(Ordering::Relaxed)
                );
                assert!(offsets[shift] > RATE / 2, "no reliable sync");
                assert_eq!(shift, expected);
            }
        }
        if cursor >= begin {
            for i in cursor..cursor + block {
                let mut bad = false;
                for (ch, v) in dst.iter().enumerate() {
                    let y = v[i % SIZE].load(Ordering::Relaxed);
                    if y.abs_diff(signal(i - shift, ch)) > 384 {
                        miss[ch] += 1;
                        bad = true;
                    }
                }
                if bad {
                    gaps += 1;
                    consecutive += 1;
                    worst = worst.max(consecutive);
                } else {
                    consecutive = 0;
                }
            }
            lags.push(now() - epoch - cursor + shift);
        }
        cursor += block;
    }
    lags.sort_unstable();
    let ms = |v: usize| v as f64 / 48.0;
    println!("RESULT lead={lead} us={us} block={block} duration={secs}s frames={} bad_frames={gaps} longest={worst} by_channel={miss:?} oldest_ms p50={:.3} p99={:.3} max={:.3} over5={}",lags.len()*block,ms(lags[lags.len()/2]),ms(lags[lags.len()*99/100]),ms(*lags.last().unwrap()),lags.iter().filter(|x|**x>=240).count());
    b.shutdown().await;
    a.shutdown().await;
    assert_eq!(gaps, 0);
    assert!(*lags.last().unwrap() < 240);
}
