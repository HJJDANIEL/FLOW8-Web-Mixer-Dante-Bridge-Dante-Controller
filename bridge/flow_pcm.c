// Native FLOW 8 ALSA boundary. No plug conversion, mixer controls or device fallback.
#include <alsa/asoundlib.h>
#include <errno.h>
#include <stdint.h>
#include <sched.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <string.h>

// Drop the priority inherited from the RR audio thread. Linux applies pid=0
// to the caller only. No process-wide or persistent scheduling changes.
int flow_background(void) {
    const struct sched_param p = { .sched_priority = 0 };
    return sched_setscheduler(0, SCHED_OTHER, &p) == 0 ? 0 : -errno;
}

// Prefault the existing mappings once. No MCL_FUTURE: new allocations must
// still work even when nearing the caller's memlock limit.
int flow_lock(void) {
    return mlockall(MCL_CURRENT) == 0 ? 0 : -errno;
}

long flow_major_faults(void) {
    struct rusage ru;
    return getrusage(RUSAGE_SELF, &ru) == 0 ? ru.ru_majflt : -1;
}

// Playback has a separate physical deadline. Only called on the slow path.
// Keep two periods for resampling, scheduling jitter and the next write.
int flow_can_wait(snd_pcm_t *p, unsigned frames) {
    if (snd_pcm_state(p) == SND_PCM_STATE_PREPARED) return 1;
    snd_pcm_sframes_t free_frames = snd_pcm_avail(p);
    return free_frames >= 0 && free_frames < (snd_pcm_sframes_t)(frames * 6);
}

int flow_open(snd_pcm_t **pcm, const char *name, int playback, unsigned frames) {
    unsigned channels = playback ? 4 : 10;
    snd_pcm_hw_params_t *hw;
    snd_pcm_sw_params_t *sw;
    snd_pcm_hw_params_alloca(&hw);
    snd_pcm_sw_params_alloca(&sw);
    int err = snd_pcm_open(pcm, name, playback ? SND_PCM_STREAM_PLAYBACK : SND_PCM_STREAM_CAPTURE,
                           SND_PCM_NONBLOCK | SND_PCM_NO_AUTO_RESAMPLE | SND_PCM_NO_AUTO_CHANNELS |
                           SND_PCM_NO_AUTO_FORMAT);
    if (err < 0) return err;
    snd_pcm_t *p = *pcm;
#define CHECK(x) do { err=(x); if (err<0) goto fail; } while(0)
    CHECK(snd_pcm_hw_params_any(p, hw));
    CHECK(snd_pcm_hw_params_set_access(p,hw,SND_PCM_ACCESS_RW_INTERLEAVED));
    CHECK(snd_pcm_hw_params_set_format(p,hw,SND_PCM_FORMAT_S32_LE));
    CHECK(snd_pcm_hw_params_set_channels(p,hw,channels));
    CHECK(snd_pcm_hw_params_set_rate(p,hw,48000,0));
    CHECK(snd_pcm_hw_params_set_period_size(p,hw,frames,0));
    CHECK(snd_pcm_hw_params_set_buffer_size(p,hw,frames*8));
    CHECK(snd_pcm_hw_params(p,hw));
    CHECK(snd_pcm_sw_params_current(p,sw));
    CHECK(snd_pcm_sw_params_set_avail_min(p,sw,frames));
    CHECK(snd_pcm_sw_params_set_start_threshold(p,sw,playback ? 3*frames : 1));
    CHECK(snd_pcm_sw_params(p,sw));
    CHECK(snd_pcm_prepare(p));
    return 0;
fail:
    snd_pcm_close(p);
    *pcm=NULL;
    return err;
}

// Only the PCM thread produces these records. The existing background status
// thread formats them; stderr is synchronous only on terminal failure.
#include <stdatomic.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>
#include <inttypes.h>

struct fault {
    const char *direction, *stage[4];
    int error[4], before, after, paired, result;
    uint64_t at, elapsed;
};
#define LOG_SLOTS 64
static struct fault queue[LOG_SLOTS];
static atomic_uint head, tail, lost;

static uint64_t mono_us(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec*1000000 + t.tv_nsec/1000;
}
static void report(const struct fault *f) {
    fprintf(stderr, "USB_PCM pid=%d mono_us=%" PRIu64 " dir=%s state=%s->%s "
        "first=%s:%d try1=%s:%d try2=%s:%d try3=%s:%d paired=%d result=%s rc=%d elapsed_us=%" PRIu64 "\n",
        getpid(),f->at,f->direction,snd_pcm_state_name(f->before),snd_pcm_state_name(f->after),
        f->stage[0],f->error[0],f->stage[1] ?: "-",f->error[1],
        f->stage[2] ?: "-",f->error[2],f->stage[3] ?: "-",f->error[3],f->paired,
        f->result<0 ? "supervisor" : f->direction[0]=='p' && f->result==2 ? "reprime" : "local",
        f->result,f->elapsed);
}
void flow_log_events(void) {
    unsigned r=atomic_load_explicit(&tail,memory_order_relaxed);
    unsigned w=atomic_load_explicit(&head,memory_order_acquire);
    while(r!=w) {
        report(&queue[r++ % LOG_SLOTS]);
        atomic_store_explicit(&tail,r,memory_order_release);
    }
    if(atomic_load_explicit(&lost,memory_order_relaxed))
        fprintf(stderr,"USB_PCM log_overflow=%u\n",atomic_exchange(&lost,0));
}
static int finish(struct fault *f,snd_pcm_t *p,int result) {
    f->after=snd_pcm_state(p);
    f->elapsed=mono_us()-f->at;
    f->result=result;
    if(result<0) {
        report(f);
        return result;
    }
    unsigned w=atomic_load_explicit(&head,memory_order_relaxed);
    if(w-atomic_load_explicit(&tail,memory_order_acquire)<LOG_SLOTS) {
        queue[w % LOG_SLOTS]=*f;
        atomic_store_explicit(&head,w+1,memory_order_release);
    } else {
        atomic_fetch_add_explicit(&lost,1,memory_order_relaxed);
    }
    return result;
}
static int retryable(int e) { return e==-EPIPE || e==-EBUSY; }
static int stop_pcm(snd_pcm_t *p) {
    snd_pcm_state_t s=snd_pcm_state(p);
    if(s==SND_PCM_STATE_DISCONNECTED) return -ENODEV;
    return s==SND_PCM_STATE_SETUP ? 0 : snd_pcm_drop(p);
}

// Only access the existing FLOW 8 handles. Do not renegotiate clocks or
// open a different card. Bound the wait after a reset to 12 ms per attempt.
static int read_block(snd_pcm_t *p,int32_t *samples,unsigned frames,int timeout,
                      const char **stage) {
    if(snd_pcm_state(p)==SND_PCM_STATE_PREPARED) {
        int e=snd_pcm_start(p);
        if(e<0) { *stage="start"; return e; }
    }
    int e=snd_pcm_wait(p,timeout);
    if(e<=0) { *stage="wait"; return e<0 ? e : -ETIMEDOUT; }
    snd_pcm_sframes_t n=snd_pcm_readi(p,samples,frames);
    if(n!=frames) { *stage="read"; return n<0 ? (int)n : -EIO; }
    snd_pcm_sframes_t left;
    e=snd_pcm_delay(p,&left);
    if(e<0) { *stage="delay"; return e; }
    if(left<0 || left>=(snd_pcm_sframes_t)frames*8) { *stage="backlog"; return -EPIPE; }
    return (int)left;
}

static int reset_input(snd_pcm_t *p,snd_pcm_t *out,int32_t *buf,unsigned frames,
                       int paired,const char **stage) {
    int e;
    if(paired) {
        // Playback uses the capture endpoint for implicit feedback.
        if(out) {
            *stage="drop-out";
            if((e=stop_pcm(out))<0) return e;
        }
        *stage="drop-in";
        if((e=stop_pcm(p))<0) return e;
    }
    *stage="prepare-in";
    if((e=snd_pcm_prepare(p))<0) return e;
    if(paired && out) {
        *stage="prepare-out";
        if((e=snd_pcm_prepare(out))<0) return e;
    }
    *stage="fresh";
    return read_block(p,buf,frames,12,stage);
}

int flow_read(snd_pcm_t *p,snd_pcm_t *out,int32_t *samples,unsigned frames,int *recovered) {
    *recovered=0;
    const char *stage=NULL;
    int n=read_block(p,samples,frames,100,&stage);
    if(n>=0) return n;
    struct fault f={.at=mono_us(),.direction="capture",.before=snd_pcm_state(p),
                    .stage={stage},.error={n}};
    for(int i=1;i<=3 && retryable(n);i++) {
        if(i>1) {
            if(mono_us()-f.at>=30000) break;
            f.paired=out!=NULL;
            usleep(500u*(i-1));
        }
        n=reset_input(p,out,samples,frames,i>1,&f.stage[i]);
        f.error[i]=n<0?n:0;
        if(n>=0) {
            *recovered=f.paired ? 2 : 1;
            break;
        }
    }
    return finish(&f,p,n);
}

int flow_write(snd_pcm_t *p,const int32_t *samples,unsigned frames) {
    // The worker owns exactly one playback stream. A successful prepare
    // without a subsequent successful write must not mask a stuck device.
    static unsigned deferred;
    snd_pcm_sframes_t n=snd_pcm_writei(p,samples,frames);
    if(n==frames) { deferred=0; return 0; }
    int e=n<0 ? (int)n : -EIO;
    struct fault f={.at=mono_us(),.direction="playback",.before=snd_pcm_state(p),
                    .stage={"write"},.error={e}};
    if(deferred>=2) return finish(&f,p,e);
    for(int i=1;i<=3 && retryable(e);i++) {
        if(i>1 || e==-EBUSY) {
            if(mono_us()-f.at>=30000) break;
            usleep(500u*i);
            f.stage[i]="drop-out";
            e=stop_pcm(p);
            if(e<0) { f.error[i]=e; continue; }
        }
        f.stage[i]="prepare-out";
        e=snd_pcm_prepare(p);
        if(e<0) { f.error[i]=e; continue; }
        // After a busy/backoff discard this block. Resume at the live edge.
        if(i>1 || f.error[0]==-EBUSY) {
            deferred++;
            return finish(&f,p,2);
        }
        f.stage[i]="rewrite";
        n=snd_pcm_writei(p,samples,frames);
        if(n==frames) { deferred=0; return finish(&f,p,1); }
        f.error[i]=e=n<0 ? (int)n : -EIO;
    }
    return finish(&f,p,e);
}
void flow_close(snd_pcm_t *p) {
    snd_pcm_drop(p);
    snd_pcm_close(p);
}
