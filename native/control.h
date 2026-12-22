// Shared implementation for the XIAO and deterministic fixture. Times are microseconds;
// power (W) x time (us) gives energy in microjoules.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>

namespace tpp {
constexpr float R20=2.8935470f, C20=25.137826f, Free=2.9f/4.2f;
constexpr float ErrorQ=.008f, WindowK=65.f;
constexpr int ProbeUs=80, CompactProbeUs=40, ColdProbeUs=96, MinSlot=8;
constexpr int Order[]={0,1,2,5,4,3,6,7,8};
constexpr float Qt[]={20,100,200,300,400,500,600,700,800,900,1000,1100,1200};
constexpr float Qr[]={1,1.006,1.015,1.028,1.045,1.065,1.068,1.057,1.051,1.052,1.062,1.071,1.080};
constexpr float Cp[]={460,460,480,500,520,540,560,600,630,650,670,700};
inline float interpolate(float t,const float* y,int n){
    for(int k=1;k<n;k++) if(t<=Qt[k])
        return y[k-1]+std::max(0.f,(t-Qt[k-1])/(Qt[k]-Qt[k-1]))*(y[k]-y[k-1]);
    return y[n-1];
}
inline float q(float t){return interpolate(t,Qr,13);}
inline float capacity(float t){return C20*Free*interpolate(t,Cp,12)/460.f;}
inline int edge(int pixel){return Order[pixel]+1;} // This permutation is its own inverse.
struct Pins { unsigned hi,en; };
inline Pins isolated(int site){unsigned high=1U<<(edge(site)-1); return {high,high|(high>>1)};}
inline Pins group(unsigned mask){
    unsigned high=0;bool level=false;
    for(int i=0;i<9;i++){level^=bool(mask&(1U<<Order[i]));high|=unsigned(level)<<i;}
    return {high,511};
}
inline uint32_t shiftWord(Pins p){return (p.hi&255)|((p.en&511)<<8);}
inline float wireRef(int count){return R20*2.f/count;}
inline float massScale(int count){return .5f*count;}
enum Mode {Synchronous, Interleave};
constexpr Mode DefaultMode=Interleave;
struct Calibration {float ambient=25, r20=R20,switchOhm=.068f,series[9]{};};
struct Pixel {float t=25,s=25,upper=25; uint64_t stamp=0;};
struct State {
    // Conductance per two wires (W/K), support capacity (J/K), ambient loss (W/K).
    struct Tuning{float gPair=.00020f,cs=.00010f,ga=.00060f;};
    Tuning tuning;int wires=2;Mode mode=DefaultMode;Calibration cal; Pixel cell[9]; float ceiling=450;
    bool armed=false,calibrated=false,initialized=false,fault=false;
    void initializeThermal(uint64_t now){
        for(auto& p:cell)p={cal.ambient,cal.ambient,cal.ambient,now};
        initialized=true;armed=false;fault=false;
    }
};
enum Outcome {Done,Idle,Bad,Unarmed,MissingCal,Small,Temperature,Ambiguous,Mismatch,Sensor,Current,Timing,Fault,WrongUnit};
inline const char* outcomeName(Outcome code){
    static constexpr const char* names[]={"complete","idle","invalid","disabled","uncalibrated",
        "below_resolution","temperature_limit","ambiguous_R","inconsistent_R","invalid_sample",
        "current_limit","timing_limit","hardware_fault","wrong_unit"};
    static_assert(sizeof(names)/sizeof(*names)==WrongUnit+1);
    return names[code];
}
struct Reading { bool started=false,ok=false,hwfault=false,expired=false,stale=false; float v=0,i=0; unsigned sampleUs=0,onUs=0;uint64_t end=0;float beforeObservation=0,afterObservation=0,measuredRatio=0; };
// Split bar-center to bar-center NiCr power between the 2.90 mm free span
// and the two supported portions (nominally 0.65 mm each). Use the same exchange
// heat flow in both balances and freeze material properties over a single step.
// The resistance-derived upper endpoint is propagated conservatively during each pulse.
inline void advance(Pixel& x,float ambient,uint64_t to,float p,State::Tuning fit,int wires=2){
    if(to<=x.stamp)return;
    if(p==0 && x.t==ambient && x.s==ambient){x.stamp=to;return;}
    float dt=float(to-x.stamp)*1.e-6f;
    const float conductance=fit.gPair*massScale(wires);
    float c=capacity(x.t)*massScale(wires)*1.e-6f, a=conductance/c,b=conductance/fit.cs,g=fit.ga/fit.cs;
    float src=0;
    if(p>0){
        const float span=Free*q(x.t);
        src=p*span/(span+(1-Free)*q(x.s));
    }
    float ends=(p-src)/fit.cs; // Supported NiCr shares the support temperature.
    if(dt<.002f){
        // Midpoint step during short slots; avoids transcendental calls in the hot loop.
        float tMid=x.t+.5f*dt*(src/c-a*(x.t-x.s));
        float sMid=x.s+.5f*dt*(ends+b*(x.t-x.s)-g*(x.s-ambient));
        float delta=dt*(src/c-a*(tMid-sMid));
        x.t+=delta;x.s+=dt*(ends+b*(tMid-sMid)-g*(sMid-ambient));
        x.upper=std::max(x.t,x.upper+delta);x.stamp=to;return;
    }
    float d=std::sqrt((a+b+g)*(a+b+g)-4*a*g);
    float slow=-2*a*g/(a+b+g+d),fast=-(a+b+g+d)/2.f;
    float ss=ambient+p/fit.ga,tt=ss+src/conductance;
    float t0=x.t-tt,s0=x.s-ss;
    // Use expm1 to avoid cancellation of large source equilibria on short powered steps.
    float ds=std::expm1(slow*dt),df=std::expm1(fast*dt);
    auto inc=[&](float z,float dz){
        float coef=(dz-fast*z)/d;
        return coef*ds+(z-coef)*df;
    };
    float old=x.t;
    x.t+=inc(t0,-a*(t0-s0));x.s+=inc(s0,b*t0-(b+g)*s0);
    x.upper=std::max(x.t,x.upper+(x.t-old));x.stamp=to;
}
inline float ratio(float wire,float surroundings){return Free*q(wire)+(1-Free)*q(surroundings);}
inline Outcome correct(Pixel& x,float ambient,float measured){
    // Intersect each exact piecewise-linear segment with both the measurement band
    // and reachable temperature range. Count connected components across table knots.
    float lo=std::max(ambient,x.t-WindowK),hi=std::min(800.f,x.t+WindowK);
    int components=0;float last=-1e5f,best=x.t,cost=1e20f;
    for(int k=1;k<13;k++){
        float a=std::max(lo,Qt[k-1]),b=std::min(hi,Qt[k]);if(b<a)continue;
        float slope=Free*(Qr[k]-Qr[k-1])/(Qt[k]-Qt[k-1]);
        float base=ratio(a,x.s),t1=a+(measured-ErrorQ-base)/slope,t2=a+(measured+ErrorQ-base)/slope;
        float l=std::max(a,std::min(t1,t2)),h=std::min(b,std::max(t1,t2));
        if(l>h)continue;
        if(l>last+.001f)components++;
        last=h;
        float w=WindowK*WindowK/(ErrorQ*ErrorQ);
        float x0=std::clamp((x.t+w*slope*(measured-base+slope*a))/(1+w*slope*slope),l,h);
        float pr=(x0-x.t)/WindowK,rr=(ratio(x0,x.s)-measured)/ErrorQ, score=pr*pr+rr*rr;
        if(score<cost){cost=score;best=x0;}
    }
    if(components!=1)return components?Ambiguous:Mismatch;
    x.t=best;x.upper=last;
    return Done;
}
// Solve the chain at driven or floating nodes using a tridiagonal passive conductance
// matrix. Fit cold residual after a 40 mOhm cable allocation at each tap. Approximate
// bilateral leg R includes switch and EB copper; T0 is permanently grounded.
struct Power {float site[9]{},bus=0,pin=0;};
inline bool admissible(const Power& p){
    return p.bus>0 && p.bus<=8 && p.pin<=5;
}
inline Power predict(const State& st,Pins pins,float vm){
    float diag[10]{},rhs[10]{},off[9]{},conductance[10]{},drive[10]{},v[10]{};
    for(int n=0;n<10;n++){
        if(n && !(pins.en&(1U<<(n-1))))continue;
        conductance[n]=1.f/(n?.044f+st.cal.switchOhm:.044f);
        drive[n]=(n&&(pins.hi&(1U<<(n-1))))?vm:0.f;
        diag[n]+=conductance[n];rhs[n]+=drive[n]*conductance[n];
    }
    for(int e=0;e<9;e++){
        int k=Order[e];float rn=st.cal.r20*ratio(st.cell[k].t,st.cell[k].s);
        off[e]=-1.f/(rn+std::max(0.f,st.cal.series[k]-.088f));diag[e]-=off[e];diag[e+1]-=off[e];
    }
    for(int n=1;n<10;n++){float w=off[n-1]/diag[n-1];diag[n]-=w*off[n-1];rhs[n]-=w*rhs[n-1];}
    for(int n=9;n>=0;n--)v[n]=(rhs[n]-(n==9?0.f:off[n]*v[n+1]))/diag[n];
    Power p;
    for(int n=0;n<10;n++){
        float i=conductance[n]*(drive[n]-v[n]);p.bus+=std::max(0.f,i);p.pin=std::max(p.pin,std::abs(i));
        if(n){int k=Order[n-1];float wireI=(v[n]-v[n-1])*off[n-1];p.site[k]=wireI*wireI*st.cal.r20*ratio(st.cell[k].t,st.cell[k].s);}
    }
    float busScale=vm/(vm+.021f*p.bus);
    p.bus*=busScale;p.pin*=busScale;for(float& w:p.site)w*=busScale*busScale;
    return p;
}
inline bool calibratedSeries(float x){return std::isfinite(x)&&x>=0.f&&x<=.75f;}
inline bool coldReading(float ambient,float r20,const Reading& r,float& series,int wires=2){
    if(!r.ok||!(r.i>.25f&&r.i<5.f&&r.v>3&&r.sampleUs>0&&r.sampleUs<ColdProbeUs))return false;
    float t=ambient+r20*q(ambient)*r.i*r.i*r.sampleUs*Free/(capacity(ambient)*massScale(wires));
    series=r.v/r.i-r20*ratio(t,ambient);
    return calibratedSeries(series);
}
inline float powerBound(const State& st){return 6.3f*6.3f/st.cal.r20;}
// Wait only with the outputs blank. Between waits, service local disarm and driver faults.
template<class Hardware> Outcome waitRunning(Hardware& hw,uint64_t until){
    while(true){
        Outcome event=hw.service();
        if(event!=Done)return event;
        uint64_t now=hw.now();
        if(now>=until)return Done;
        hw.waitUntil(std::min(until,now+1000));
    }
}
// One finite timer program. At full level the output stays high until cutoff.
// At lower levels distribute ON time evenly across the requested duration.
// Use fewer carrier cycles when necessary to measure during the first high.
struct Pulse {
    unsigned span, on, cycles;
    // Keep the original carrier phase when a temperature cutoff shortens
    // the last high. All preceding edges stay where the command put them.
    const unsigned periodSpan=span, totalOn=on, count=cycles;
    static constexpr unsigned Period=200; // 5 kHz nominal
    static constexpr unsigned MaxCycles=100000/Period; // 100 ms OSC maximum
    unsigned rise(unsigned k) const {return k==cycles ? span : k*periodSpan/count;}
    unsigned width(unsigned k) const {
        return (k+1==cycles ? on : (k+1)*totalOn/count)-k*totalOn/count;
    }
    void stopAt(unsigned elapsed){
        span=std::min(elapsed,periodSpan);
        on=cycles=0;
        for(unsigned k=0;k<count;k++){
            unsigned begin=k*periodSpan/count;
            if(begin>=span)break;
            on+=std::min(span-begin,(k+1)*totalOn/count-k*totalOn/count);
            cycles++;
        }
    }
    // RMT encodes two consecutive levels per word. Each duration is 15
    // bits. Long low times may occupy more than one word.
    template<class Symbol,size_t N> unsigned encode(Symbol (&words)[N]) const {
        unsigned n=0;
        for(unsigned k=0;k<cycles;k++){
            const unsigned high=width(k);
            unsigned low=rise(k+1)-rise(k)-high;
            if(!low && k+1==cycles)low=5;
            if(!high||high>32767||!low||n>=N)return 0;
            const unsigned first=low>32767?30000:low;
            auto& word=words[n++];
            word.level0=1;word.duration0=high;
            word.level1=0;word.duration1=first;
            for(low-=first;low;){
                if(n>=N||low<2)return 0;
                const unsigned part=low>65534?30000:low;
                auto& blank=words[n++];
                blank.level0=blank.level1=0;
                blank.duration0=part/2;blank.duration1=part-part/2;
                low-=part;
            }
        }
        return n;
    }
    static Pulse make(unsigned span,unsigned on){
        if(on==span)return {span,on,1};
        const unsigned minHigh=on<2*CompactProbeUs?MinSlot:CompactProbeUs;
        unsigned cycles=std::min({(span+Period/2)/Period,on/minHigh,(span-on)/MinSlot});
        return {span,on,std::max(1U,cycles)};
    }
};

// Stop at the first crossing of the configured temperature. The prediction
// and the observer use the same heat balance and the same PWM edges.
inline void heat(Pixel& x,const State& st,uint64_t end,float watts){
    while(x.stamp<end)
        advance(x,st.cal.ambient,std::min(x.stamp+100,end),watts,st.tuning,st.wires);
}
inline void truncateAtTarget(const State& st,int i,float watts,Pulse& wave,uint64_t start){
    Pixel x=st.cell[i];
    for(unsigned k=0;k<wave.cycles;k++){
        const auto begin=start+wave.rise(k);
        advance(x,st.cal.ambient,begin,0,st.tuning,st.wires);
        const auto finish=begin+wave.width(k);
        while(x.stamp<finish && x.t<st.ceiling){
            Pixel next=x;
            advance(next,st.cal.ambient,std::min(x.stamp+100,finish),watts,st.tuning,st.wires);
            if(next.t>st.ceiling)break;
            x=next;
        }
        if(x.stamp>=finish)continue;
        // Only the last integration step can contain the first crossing.
        unsigned lo=unsigned(x.stamp-begin),hi=std::min(lo+100,wave.width(k));
        while(hi-lo>1 && x.t<st.ceiling){
            unsigned mid=(lo+hi)/2;
            Pixel end=x;
            advance(end,st.cal.ambient,begin+mid,watts,st.tuning,st.wires);
            if(end.t<=st.ceiling)lo=mid;else hi=mid;
        }
        if(lo<MinSlot)lo=0;
        wave.span=unsigned(begin-start)+lo;
        wave.on=k*wave.totalOn/wave.count+lo;
        wave.cycles=k+(lo>0);
        return;
    }
}

// The ADC samples the first high of the programmed pulse. Apply its
// resistance correction immediately and shorten the remaining time if needed.
struct Feedback {
    State& st;
    unsigned mask;
    int site;
    Power power;
    Outcome code=Done;
    void sample(Reading& r,uint64_t start,Pulse& wave){
        if(!r.ok){code=Sensor;return;}
        if(r.i>0){
            if(!(r.i<=8 && (site<0||r.i<=5) && power.pin*(r.i/power.bus)<=5 &&
                 std::abs(power.bus-r.i)<std::max(.25f,.22f*power.bus))){
                code=Current;return;
            }
            float scale=r.i/power.bus;
            for(float& w:power.site)w*=scale*scale;
        }
        if(site>=0){
            if(!(r.i>.25f&&r.v>1.f&&r.sampleUs>0&&r.sampleUs<wave.width(0))){
                code=Sensor;return;
            }
            const float rn=r.v/r.i-st.cal.series[site],w=r.i*r.i*rn;
            if(!(rn>0&&std::isfinite(w)&&w<powerBound(st))){code=Sensor;return;}
            power.site[site]=w;
            auto& c=st.cell[site];
            advance(c,st.cal.ambient,start,0,st.tuning,st.wires);
            heat(c,st,start+r.sampleUs,w);
            r.measuredRatio=rn/st.cal.r20;
            r.beforeObservation=c.t;
            code=correct(c,st.cal.ambient,r.measuredRatio);
            r.afterObservation=c.t;
            if(code!=Done)return;
        }
        for(int i=0;i<9 && wave.on;i++)if(mask>>i&1)
            truncateAtTarget(st,i,power.site[i],wave,start);
    }
};

// Both numerical fixtures observe the same first plateau and emit only
// the part of the waveform that precedes the corrected cutoff.
template<class Hardware> Reading replay(Hardware& hw,Pins pins,Pulse& wave,Feedback& feedback){
    const int site=feedback.site;
    const unsigned first=wave.width(0);
    hw.waitUntil(hw.now()+18+(site>=0&&first<ProbeUs?14:0));
    const auto start=hw.now();
    Reading r=hw.sample(pins,first,site);
    feedback.sample(r,start,wave);
    if(feedback.code!=Done||!wave.on||(site>=0&&wave.span<std::min(first,unsigned(CompactProbeUs)))){
        wave.stopAt(std::min(first,unsigned(CompactProbeUs)));
    }
    for(unsigned k=0;k<wave.cycles;k++){
        hw.waitUntil(start+wave.rise(k));
        auto edge=hw.emit(pins,wave.width(k),k?-1:site);
        if(!edge.ok||edge.hwfault){r.ok=false;r.hwfault=edge.hwfault;break;}
    }
    r.end=start+wave.span;
    r.onUs=wave.on;
    hw.waitUntil(r.end+8);
    return r;
}

template<class Hardware> Outcome deliver(State& st,Hardware& hw,unsigned mask,
                                        Pulse wave,int site,Reading& r,uint64_t diagnosticEnd=0){
    const float vm=hw.voltage();
    if(!(vm>=5.7f&&vm<=6.3f))return Sensor;
    auto pins=site>=0?isolated(site):group(mask);
    Feedback fb{st,mask,site,predict(st,pins,vm)};
    if(!admissible(fb.power))return Current;
    const auto requested=wave.on;
    for(int i=0;i<9&&wave.on;i++)if(mask>>i&1)
        truncateAtTarget(st,i,fb.power.site[i],wave,st.cell[i].stamp);
    if(!wave.on||(diagnosticEnd&&wave.on!=requested))return Temperature;
    if(wave.width(0)<CompactProbeUs)fb.site=-1;
    if(diagnosticEnd){
        r=hw.fire(pins,wave.on,site,diagnosticEnd);
        if(r.expired)return Timing;
        if(r.ok){Pulse fixed=wave;fb.sample(r,r.end-wave.span,fixed);}
    }else r=hw.play(pins,wave,fb);

    if(r.hwfault)fb.code=Fault;
    else if(fb.code==Done&&(!r.started||!r.ok||r.onUs!=wave.on||r.end<wave.span))fb.code=Sensor;
    if(fb.code!=Done){
        // Account for heat even when the measurement failed.
        if(r.started){
            for(int i=0;i<9;i++)if(mask>>i&1){
                auto& c=st.cell[i];
                const auto end=hw.now();
                advance(c,st.cal.ambient,end-wave.on,0,st.tuning,st.wires);
                heat(c,st,end,powerBound(st));
            }
        }
        st.armed=false;st.fault=true;
        return fb.code;
    }
    for(int i=0;i<9;i++)if(mask>>i&1){
        auto& c=st.cell[i];
        for(unsigned k=0;k<wave.cycles;k++){
            const auto begin=r.end-wave.span+wave.rise(k);
            advance(c,st.cal.ambient,begin,0,st.tuning,st.wires);
            heat(c,st,begin+wave.width(k),fb.power.site[i]);
        }
    }
    hw.note(st,mask,wave.on,fb.site,r,fb.power);
    return wave.on<requested?Temperature:Done;
}

template<class Hardware> Outcome runPulse(State& st,Hardware& hw,unsigned mask,unsigned span,
                                         const float* levels){
    auto service=hw.service();
    if(service!=Done)return service;
    const uint64_t now=hw.now();
    int pixel=-1;
    for(int i=0;i<9;i++){
        advance(st.cell[i],st.cal.ambient,now,0,st.tuning,st.wires);
        if(mask>>i&1)pixel=i;
    }
    const unsigned on=unsigned(std::lround(levels[pixel]*span));
    if(on<MinSlot)return Small;
    Reading r;
    return deliver(st,hw,mask,Pulse::make(span,on),(mask&(mask-1))?-1:pixel,r);
}
} // namespace tpp
