// Isolated fault injection. No device is opened by this test.
#include <alsa/asoundlib.h>
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

int flow_write(snd_pcm_t *,const int32_t *,unsigned);
int flow_read(snd_pcm_t *,snd_pcm_t *,int32_t *,unsigned,int *);
void flow_log_events(void);

static char input, output, ops[128];
#define IN ((snd_pcm_t *)&input)
#define OUT ((snd_pcm_t *)&output)
static int steps, waits, writes, prepares, drops, read_count, starts;
static int wait_errors[5],write_errors[5],prepare_errors[7],drop_errors[5];
static int start_err, read_err, delay_err, prepared;
static void mark(char c) {
    assert(steps<sizeof(ops)-1);
    ops[steps++]=c;
    ops[steps]=0;
}
static void reset(void) {
    waits=writes=prepares=drops=read_count=starts=steps=0;
    start_err=read_err=delay_err=prepared=0;
    memset(wait_errors,0,sizeof(wait_errors));
    memset(write_errors,0,sizeof(write_errors));
    memset(prepare_errors,0,sizeof(prepare_errors));
    memset(drop_errors,0,sizeof(drop_errors));
    flow_log_events();
}
int __wrap_snd_pcm_drop(snd_pcm_t *p) {
    mark(p==IN?'d':'D');
    return drop_errors[drops++];
}
int __wrap_snd_pcm_prepare(snd_pcm_t *p) {
    mark(p==IN?'p':'P');
    int e=prepare_errors[prepares++];
    if(!e && p==IN) prepared=1;
    return e;
}
int __wrap_snd_pcm_start(snd_pcm_t *p) {
    assert(p==IN && prepared);
    mark('s');
    if(!starts++ && start_err) return start_err;
    prepared=0;
    return 0;
}
snd_pcm_state_t __wrap_snd_pcm_state(snd_pcm_t *p) {
    return p==IN && prepared ? SND_PCM_STATE_PREPARED : SND_PCM_STATE_RUNNING;
}
int __wrap_snd_pcm_wait(snd_pcm_t *p,int timeout) {
    assert(p==IN && timeout==(waits==0 && prepares==0 ? 100 : 12));
    mark('w');
    int e=wait_errors[waits++];
    return e ? e : 1;
}
snd_pcm_sframes_t __wrap_snd_pcm_readi(snd_pcm_t *p,void *buf,snd_pcm_uframes_t frames) {
    mark('r');
    assert(p==IN && frames==12);
    ((int32_t *)buf)[0]=++read_count;
    return read_count==1 && read_err ? read_err : frames;
}
int __wrap_snd_pcm_delay(snd_pcm_t *p,snd_pcm_sframes_t *delay) {
    mark('l');
    *delay=7;
    return read_count==1 ? delay_err : 0;
}
snd_pcm_sframes_t __wrap_snd_pcm_writei(snd_pcm_t *p,const void *src,snd_pcm_uframes_t n) {
    mark('W');
    assert(p==OUT && n==12);
    int e=write_errors[writes++];
    return e ? e : n;
}
static void capture(snd_pcm_t *out,int result,int recovered,const char *expected) {
    int32_t samples[120]={0};
    int flag=-1;
    assert(flow_read(IN,out,samples,12,&flag)==result);
    assert(flag==recovered);
    if(result>=0) assert(samples[0]==read_count);
    if(strcmp(ops,expected)) fprintf(stderr,"actual=%s expected=%s\n",ops,expected);
    assert(!strcmp(ops,expected));
}
static void playback(int result,const char *expected) {
    int32_t block[48]={0};
    assert(flow_write(OUT,block,12)==result);
    assert(!strcmp(ops,expected));
}
int main(void) {
    reset(); capture(OUT,7,0,"wrl");
    reset(); wait_errors[0]=-EPIPE; capture(OUT,7,1,"wpswrl");
    reset(); wait_errors[0]=-EBUSY; capture(OUT,7,1,"wpswrl");
    reset(); read_err=-EBUSY; capture(OUT,7,1,"wrpswrl");
    reset(); delay_err=-EBUSY; capture(OUT,7,1,"wrlpswrl");
    reset(); prepared=1; start_err=-EBUSY; capture(OUT,7,1,"spswrl");
    reset(); wait_errors[0]=-EPIPE; prepare_errors[0]=-EBUSY;
    capture(OUT,7,2,"wpDdpPswrl");
    reset(); wait_errors[0]=-EPIPE; prepare_errors[0]=-EBUSY;
    capture(NULL,7,1,"wpdpswrl");
    reset(); wait_errors[0]=-EPIPE; start_err=-EBUSY;
    capture(OUT,7,2,"wpsDdpPswrl");
    reset(); wait_errors[0]=-EPIPE; wait_errors[1]=-EPIPE;
    capture(OUT,7,2,"wpswDdpPswrl");
    reset(); wait_errors[0]=-EPIPE; prepare_errors[0]=prepare_errors[1]=prepare_errors[2]=-EBUSY;
    capture(OUT,-EBUSY,0,"wpDdpDdp");
    reset(); wait_errors[0]=-EPIPE; prepare_errors[0]=-EBUSY; drop_errors[0]=-ENODEV;
    capture(OUT,-ENODEV,0,"wpD");
    reset(); wait_errors[0]=-ENODEV; capture(OUT,-ENODEV,0,"w");
    reset(); wait_errors[0]=-EPIPE; prepare_errors[0]=-ENODEV; capture(OUT,-ENODEV,0,"wp");
    reset(); wait_errors[0]=-EPIPE; wait_errors[1]=-ETIMEDOUT; capture(OUT,-ETIMEDOUT,0,"wpsw");
    reset(); playback(0,"W");
    reset(); write_errors[0]=-EPIPE; playback(1,"WPW");
    reset(); write_errors[0]=-EPIPE; prepare_errors[0]=-ENODEV; playback(-ENODEV,"WP");
    reset(); write_errors[0]=-ENODEV; playback(-ENODEV,"W");
    reset(); write_errors[0]=write_errors[1]=-EPIPE; playback(2,"WPWDP");
    reset(); playback(0,"W");
    reset(); write_errors[0]=-EPIPE; prepare_errors[0]=-EBUSY; playback(2,"WPDP");
    reset(); playback(0,"W");
    reset(); write_errors[0]=-EBUSY; playback(2,"WDP");
    reset(); write_errors[0]=-EBUSY; playback(2,"WDP");
    reset(); write_errors[0]=-EBUSY; playback(-EBUSY,"W");
    reset(); playback(0,"W");
    puts("PCM injection checks passed");
}
