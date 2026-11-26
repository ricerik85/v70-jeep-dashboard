/* KW206RSAT 4.5 diagnostic build. Candidate signals require vehicle comparison. */
#include "../../../jeep-research/embedded/jeep_mode22.h"
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#define BYTE(a) (*(volatile u8 *)(a))
#define WORD(a) (*(volatile u32 *)(a))
#define HALF(a) (*(volatile u16 *)(a))
#define FN(a,t) ((t)((a)|1u))
#define INLINE static __attribute__((always_inline)) inline
#define STATE_TAG 0x33504a57u
#define POLL_TICKS 100u
#define EXPIRE_TICKS 1000u
#define DEADLINE_TICKS 40u

struct sample {
    int32_t value;
    u32 updated;
    u8 status, raw, nrc, reason;
};
struct probe_state {
    u32 tag, last_poll, revision, drawn_revision, drawn_tick, generation;
    u8 next, last_link, drawn_alarm, spare;
    struct sample samples[5];
};
_Static_assert(sizeof(struct probe_state) <= 180, "Existing page-cache capacity");
#define STATE ((volatile struct probe_state *)0x20004174)

INLINE u32 tick(void) { return FN(0x08008208,u32 (*)(void))(); }
INLINE void delay(u32 value) { FN(0x0800819c,void (*)(u32))(value); }
INLINE void copy_bytes(volatile u8 *dst, const volatile u8 *src, u32 count) {
    for (u32 i=0;i<count;i++) dst[i]=src[i];
}
INLINE void filter(u32 extended,u32 wildcard) {
    FN(0x0800c3cc,void (*)(u32,u32))(extended,wildcard);
}
INLINE u32 lock(void) {
    u32 mask;
    __asm__ volatile("mrs %0, primask\ncpsid i" : "=r"(mask) :: "memory");
    return mask;
}
INLINE void unlock(u32 mask) {
    __asm__ volatile("msr primask, %0" :: "r"(mask) : "memory");
}

/* Called only by the stock communication task, after its generic poll. */
__attribute__((used)) void jeep_poll(void) {
    FN(0x08016e68,void (*)(void))();
    volatile struct probe_state *state=STATE;
    u32 now=tick();
    u32 state_mask=lock();
    if (state->tag!=STATE_TAG || BYTE(0x20004009)!=12) { unlock(state_mask); return; }
    if (!BYTE(0x20003af2)) {
        state->revision++;
        for(u32 i=0;i<5;i++) state->samples[i].status=JEEP_UNAVAILABLE;
        state->last_link=0;
        state->revision++;
        unlock(state_mask);
        return;
    }
    u32 protocol=BYTE(0x20003af1);
    if ((protocol!=1 && protocol!=8) || BYTE(0x20003af5) ||
        BYTE(0x20003af6)!=1 || !WORD(0x20003afc) ||
        BYTE(0x200000c5)==0xad || BYTE(0x200000ba)==3) { unlock(state_mask); return; }
    if ((u32)(now-state->last_poll)<POLL_TICKS && state->last_link) { unlock(state_mask); return; }
    state->last_link=1;
    state->last_poll=now;
    u32 selected=state->next;
    if (selected>=5) selected=0;
    state->next=(selected+1)%5;
    u32 generation=state->generation;
    unlock(state_mask);
    const struct jeep_profile *profile=jeep_profile_for(selected);
    u8 route[20], request_saved[10], record[20];
    u8 request[8]={3,0x22,(u8)(profile->did>>8),(u8)profile->did,0,0,0,0};
    copy_bytes(route,(volatile u8 *)0x20003af4,20);
    copy_bytes(request_saved,(volatile u8 *)0x200039cb,10);
    BYTE(0x20003af5)=0;
    BYTE(0x20003af6)=1;
    WORD(0x20003af8)=profile->request_id;
    WORD(0x20003afc)=profile->response_id;
    WORD(0x20003b00)=profile->request_id;
    HALF(0x20003b04)=DEADLINE_TICKS;
    filter(0,0);
    FN(0x08011ac4,void (*)(u32,const u8 *))(protocol,request);
    struct jeep_result result=jeep_parse_raw(selected,0,0);
    u32 start=tick();
    if(FN(0x0800c2d4,u32 (*)(void))()) {
        /* Both clock deadline and attempt cap bound repeated pending/unrelated frames. */
        for(u32 attempt=0;attempt<40 && (u32)(tick()-start)<DEADLINE_TICKS;attempt++) {
            if(!FN(0x0800c15c,u32 (*)(u8 *,u32))(record,1)) continue;
            if((u32)(tick()-start)>=DEADLINE_TICKS) break;
            result=jeep_parse_raw(selected,record,20);
            if(result.status==JEEP_VALUE || result.status==JEEP_NEGATIVE) break;
            delay(1);
        }
    }
    copy_bytes((volatile u8 *)0x20003af4,route,20);
    copy_bytes((volatile u8 *)0x200039cb,request_saved,10);
    filter(route[1],0);
    u32 interrupt_mask=lock();
    HALF(0x20003eb0)=HALF(0x20003eb2);
    unlock(interrupt_mask);
    u32 updated=tick();
    interrupt_mask=lock();
    if(state->tag!=STATE_TAG || state->generation!=generation || BYTE(0x20004009)!=12) {
        unlock(interrupt_mask);
        return;
    }
    /* Publish status last, so the UI cannot observe a new value with old metadata. */
    volatile struct sample *sample=&state->samples[selected];
    state->revision++;
    sample->status=JEEP_UNAVAILABLE;
    sample->value=result.value;
    sample->raw=result.raw;
    sample->nrc=result.nrc;
    sample->reason=result.reason;
    sample->updated=updated;
    sample->status=result.status;
    state->revision++;
    unlock(interrupt_mask);
}

INLINE void fill(u32 x,u32 y,u32 w,u32 h,u32 color) {
    FN(0x0800da98,void (*)(u32,u32,u32,u32,u32))(x,y,w,h,color);
}
INLINE void text(u32 x,u32 y,u32 end,const u8 *font,u32 color,const char *s) {
    FN(0x0800f1d0,u32 (*)(u32,u32,u32,u32,u32,const void *,u32,u32,const char *))
        (x,y,end,1,3,font,color,0x0841,s);
}
static char *number(char *out,int32_t value) {
    char reversed[11];
    u32 count=0;
    if(value<0) { *out++='-'; value=-value; }
    do { reversed[count++]=(char)('0'+value%10); value/=10; } while(value);
    while(count) *out++=reversed[--count];
    *out=0;
    return out;
}
static void hexadecimal(char *out,u8 value) {
    const char digits[]="0123456789ABCDEF";
    out[0]=digits[value>>4]; out[1]=digits[value&15]; out[2]=0;
}

/* The diagnostic screen uses the existing five-slot page and its bounded queue. */
__attribute__((section(".text.entry"),used)) void jeep_dash(void) {
    if(BYTE(0x20004009)==13) BYTE(0x20004009)=12;
    u8 first_id=BYTE(0x200036c8);
    FN(0x08012dc8,void (*)(u32))(BYTE(0x20004009));
    if(BYTE(0x20004009)!=12) return;
    if(BYTE(0x20003589)>5) BYTE(0x200036c8)=first_id;
    BYTE(0x200036c3)=5;
    BYTE(0x200036c4)=0x13;
    BYTE(0x200036c5)=0x89;
    BYTE(0x20003589)=3;
    FN(0x0800b400,void (*)(void))();
    volatile struct probe_state *state=STATE;
    u32 now=tick(),force=BYTE(0x2000400a)!=12 || state->tag!=STATE_TAG;
    if(state->tag!=STATE_TAG) {
        u32 mask=lock();
        state->tag=0;
        for(u32 i=0;i<sizeof(*state);i++) ((volatile u8 *)state)[i]=0;
        for(u32 i=0;i<5;i++) state->samples[i].status=JEEP_UNAVAILABLE;
        state->generation=now;
        state->tag=STATE_TAG;
        unlock(mask);
    }
    BYTE(0x2000400a)=12;
    if(WORD(0x20004004) && (u32)(now-WORD(0x20004004))>2000) {
        BYTE(0x200001b2)=1; BYTE(0x20004008)=0; WORD(0x20004004)=0;
    }
    struct sample snapshot[5];
    u32 revision=state->revision;
    if(revision&1) return;
    copy_bytes((u8 *)snapshot,(const volatile u8 *)state->samples,sizeof(snapshot));
    if(revision!=state->revision) return;
    now=tick();
    u32 alarm=HALF(0x200000f8)!=0;
    if(!force && state->drawn_revision==state->revision &&
       state->drawn_alarm==alarm && (u32)(now-state->drawn_tick)<100) return;
    state->drawn_revision=revision;
    state->drawn_tick=now;
    state->drawn_alarm=alarm;
    u8 font[6];
    FN(0x08014178,void (*)(void *,u32,u32))(font,3,6);
    fill(0,0,480,320,0x0841);
    text(12,8,350,font,alarm?0xf800:0xfd20,alarm?"CHECK GAUGE / JEEP PROBE":"WK / JEEP PROBE");
    text(394,8,478,font,0xef5b,"B03");
    text(12,35,476,font,0x9cd3,BYTE(0x20003af2)?"CANDIDATE READINGS - VERIFY IN JEEP":"NO LINK - USB HAS NO VEHICLE DATA");
    const char *labels[5]={"OIL PSI 022A","VVT KPA 069E","VVT OIL 069F","TRANS A 5043","TRANS B 04FE"};
    const char *statuses[5]={"OK","WAIT","PEND","NRC","BAD"};
    u32 connected=BYTE(0x20003af2) && !BYTE(0x20003af5) &&
        (BYTE(0x20003af1)==1 || BYTE(0x20003af1)==8);
    for(u32 i=0;i<5;i++) {
        const struct sample *sample=&snapshot[i];
        u32 status=connected?sample->status:JEEP_UNAVAILABLE;
        if(status>4) status=JEEP_MALFORMED;
        u32 fresh=connected && status==JEEP_VALUE && (u32)(now-sample->updated)<EXPIRE_TICKS;
        char value[24]="--",raw[3],detail[10]="";
        if(fresh) {
            int32_t numeric=sample->value;
            char *end;
            if(i==0) {
                end=number(value,numeric/100);
                *end++='.'; *end++='0'+(numeric%100)/10; *end=0;
            } else {
                if(i>=2 && !(BYTE(0x2000300c)&0x80)) numeric=numeric*9/5+32;
                end=number(value,numeric);
                if(i>=2) { *end++=' '; *end++=(BYTE(0x2000300c)&0x80)?'C':'F'; *end=0; }
            }
        }
        hexadecimal(raw,sample->raw);
        if(status==JEEP_NEGATIVE || status==JEEP_PENDING) hexadecimal(detail,sample->nrc);
        u32 y=73+i*39;
        text(12,y,219,font,0xfd20,labels[i]);
        text(221,y,330,font,0xef5b,value);
        text(337,y,403,font,0x9cd3,connected && status==JEEP_VALUE && !fresh?"OLD":statuses[status]);
        text(412,y,478,font,0x9cd3,detail[0]?detail:raw);
        fill(12,y+29,456,1,0x2945);
    }
    char coolant[80]="--",voltage[80]="--";
    if(connected) {
        FN(0x080148b0,u32 (*)(u32,char *))(5,coolant);
        FN(0x080148b0,u32 (*)(u32,char *))(0x89,voltage);
    }
    text(12,282,105,font,0xfd20,"CLT");
    text(65,282,190,font,0xef5b,coolant);
    text(221,282,290,font,0xfd20,"VOLT");
    text(294,282,478,font,0xef5b,voltage);
}
