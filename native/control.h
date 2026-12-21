// Shared implementation for the XIAO and deterministic fixture. Times are microseconds;
// power (W) x time (us) gives energy in microjoules.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>

namespace tpp {
constexpr float R20=2.8935470f, C20=25.137826f, Free=2.9f/4.2f;
constexpr float Pmax=16.f, FullScaleW=4.36f, ErrorQ=.008f, WindowK=65.f, MarginK=25.f, BlindLimitUJ=3000.f;
constexpr int ProbeUs=80, CompactProbeUs=40, ColdProbeUs=96, MinSlot=8, MaxSlot=256;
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
struct Pixel {float t=25,s=25,upper=25; uint64_t stamp=0,lastProbe=0;float sinceProbe=0;};
struct State {
    // Conductance per two wires (W/K), support capacity (J/K), ambient loss (W/K).
    struct Tuning{float gPair=.00020f,cs=.00010f,ga=.00060f;};
    Tuning tuning;int wires=2;Mode mode=DefaultMode;Calibration cal; Pixel cell[9]; float ceiling=450;
    bool armed=false,calibrated=false,initialized=false,fault=false;
    void initializeThermal(uint64_t now){
        for(auto& p:cell)p={cal.ambient,cal.ambient,cal.ambient,now,now,0};
        initialized=true;armed=false;fault=false;
    }
};
enum Outcome {Done,Idle,Bad,Unarmed,MissingCal,Small,Temperature,Ambiguous,Mismatch,Sensor,Current,Timing,Fault,WrongUnit,ProbeDue};
inline const char* outcomeName(Outcome code){
    static constexpr const char* names[]={"complete","idle","invalid","disabled","uncalibrated",
        "below_resolution","temperature_limit","ambiguous_R","inconsistent_R","invalid_sample",
        "current_limit","timing_limit","hardware_fault","wrong_unit","probe_required"};
    static_assert(sizeof(names)/sizeof(*names)==ProbeDue+1);
    return names[code];
}
struct Reading { bool started=false,ok=false,hwfault=false,expired=false,stale=false; float v=0,i=0; unsigned sampleUs=0,onUs=0;uint64_t end=0;float beforeObservation=0,afterObservation=0,measuredRatio=0; };
struct Window {
    Outcome status=Done;
    bool started=false;
    float dose[9]{};
};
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
inline bool admissible(const Power& p,float scale=1.f){
    return p.bus>0 && p.bus*scale<=8 && p.pin*scale<=5;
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
inline float powerBound(const State& st){return std::max(Pmax,1.08f*6.3f*6.3f/st.cal.r20);}
inline bool headroom(const State& st,int i,unsigned us){
    return st.cell[i].upper+MarginK+powerBound(st)*(us+5)/(C20*massScale(st.wires))<st.ceiling;
}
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
// Runtime and thermal identification share one guarded, metered electrical interval.
template<class Hardware> Outcome driveSlot(State& st,Hardware& hw,Window& out,Reading& r,
        unsigned active,Pins pins,unsigned us,int site,uint64_t deadline,float& scale,unsigned shortMask=0){
    const float bound=powerBound(st);
    Outcome event=hw.service();
    if(event!=Done)return event;
    uint64_t now=hw.now();
    if(now+us+20>deadline){
        if(site>=0||now+MinSlot+20>deadline)return Timing;
        us=unsigned(deadline-now-20);
    }
    for(int i=0;i<9;i++){advance(st.cell[i],st.cal.ambient,now,0,st.tuning,st.wires);if((active>>i&1)&&!headroom(st,i,us))return Temperature;}
    if(st.mode==Interleave){
        float c=Free*C20*massScale(st.wires);
        for(int i=0;i<9;i++)if((active>>i&1)&&st.cell[i].upper+MarginK+bound*(us+5)/c>=st.ceiling)return Temperature;
    }
    const float rail=hw.voltage();if(!(rail>=5.7f&&rail<=6.3f))return Sensor;
    Power p=predict(st,pins,rail);
    float priorScale=scale>0?scale:1.f;
    if(!admissible(p,std::max(1.f,priorScale)))return Current;
    for(int k=0;k<9;k++)if((shortMask&active)>>k&1)
        if(st.cell[k].sinceProbe+(us+5)*bound>BlindLimitUJ)return ProbeDue;
    r=hw.fire(pins,us,site,deadline);
    if(r.expired)return Timing;
    if(r.onUs>0)us=r.onUs;
    out.started|=r.started;
    // A failed sample still cost energy. Carry the bounded heat into recovery
    // and latch the fault in the caller, even if no usable current was returned.
    auto unknown=[&](Outcome reason){
        if(r.started){
            const auto end=r.end>=us?r.end:hw.now();
            for(int k=0;k<9;k++)if(active>>k&1){
                auto& pixel=st.cell[k];
                advance(pixel,st.cal.ambient,end-us,0,st.tuning,st.wires);
                advance(pixel,st.cal.ambient,end,bound,st.tuning,st.wires);
            }
        }
        return reason;
    };
    if(r.hwfault)return unknown(Fault);
    if(!r.ok||r.end<us)return unknown(Sensor);
    const auto began=r.end-us;
    for(auto& c:st.cell)advance(c,st.cal.ambient,began,0,st.tuning,st.wires);
    if(r.i>0){
        if(!(r.i<=8 && (site<0||r.i<=5) && p.pin*(r.i/p.bus)<=5 && std::abs(p.bus-r.i)<std::max(.25f,.22f*p.bus)))return unknown(Current);
        priorScale=r.i/p.bus;
        scale=priorScale;
    }
    for(float& w:p.site)w*=priorScale*priorScale;
    Outcome observation=Done;
    if(site>=0){
        if(!(r.i>.25f&&r.v>1.f&&r.sampleUs>0&&r.sampleUs<us))return unknown(Sensor);
        float rn=r.v/r.i-st.cal.series[site],w=r.i*r.i*rn;
        if(!(rn>0&&std::isfinite(w)&&w<bound))return unknown(Sensor);
        p.site[site]=w;
        Pixel& c=st.cell[site];
        advance(c,st.cal.ambient,began+r.sampleUs,w,st.tuning,st.wires);
        r.measuredRatio=rn/st.cal.r20;r.beforeObservation=c.t;
        observation=correct(c,st.cal.ambient,r.measuredRatio);r.afterObservation=c.t;
        if(observation==Done){c.sinceProbe=0;c.lastProbe=began+r.sampleUs;}
    }else{
        for(int k=0;k<9;k++)if(active>>k&1)st.cell[k].sinceProbe+=bound*(us+5);
    }
    // Even a rejected observation follows an actual timed pulse.
    for(int k=0;k<9;k++){
        advance(st.cell[k],st.cal.ambient,r.end,p.site[k],st.tuning,st.wires);
        out.dose[k]+=us*p.site[k];
    }
    if(observation!=Done)return observation;
    hw.note(st,active,us,site,r,p);
    for(const auto& c:st.cell)if(c.upper+MarginK>=st.ceiling)return Temperature;
    return Done;
}
// Check every target before heating any pixel in this pass. A measurement
// consumes part of the requested energy, even in a one-pixel pulse.
struct PulsePlan {
    float targets[9]{};
    unsigned probeUs[9]{},shortMask=0;
    Outcome prepare(const State& st,unsigned active,unsigned span,const float* levels,
                    bool repeated,float rail,uint64_t now){
        if(!active)return Idle;
        if(!st.calibrated)return MissingCal;
        if(!st.armed||!st.initialized||st.fault)return Unarmed;
        const float bound=powerBound(st);
        const float probePower=std::min(bound,1.08f*rail*rail/st.cal.r20);
        for(int i=0;i<9;i++)if(active>>i&1){
            float e=targets[i]=FullScaleW*levels[i]*span;
            if(e<bound*MinSlot*.5f)return Small;
            probeUs[i]=std::min(unsigned(ProbeUs),unsigned(e/probePower));
            if(probeUs[i]>=CompactProbeUs)continue;
            if(repeated)return ProbeDue;
            const auto& c=st.cell[i];
            if(c.sinceProbe>0&&(c.sinceProbe+e>BlindLimitUJ||now-c.lastProbe>100000))return ProbeDue;
            shortMask|=1U<<i;
        }
        return Done;
    }
};
// One pulse addresses a single pixel in interleave mode or a simultaneous group.
template<class Hardware> Outcome runPulse(State& st,Hardware& hw,unsigned activeMask,unsigned span,
                                          const PulsePlan& plan,uint64_t start){
    Window out;
    const float bound=powerBound(st),railAtStart=hw.voltage();
    const auto& targets=plan.targets;
    const auto& probeUs=plan.probeUs;
    unsigned frames=1,tranches[9]{};
    for(int i=0;i<9;i++)if(activeMask>>i&1){
        tranches[i]=std::max(1U,std::min((span+999)/1000,unsigned(targets[i]/(bound*(ProbeUs+MinSlot)))));
        frames=std::max(frames,tranches[i]);
    }
    const uint64_t deadline=start+span;
    // Shared-current corrections are retained within this command for short continuations
    // of the same parity pattern, which have no ADC aperture of their own.
    float currentScale[512]{};
    auto attempt=[&](unsigned active,Pins pins,unsigned us,int site){
        Reading reading;
        return driveSlot(st,hw,out,reading,active,pins,us,site,deadline,currentScale[active],plan.shortMask);
    };
    for(unsigned f=0;f<frames&&out.status==Done;f++){
        out.status=waitRunning(hw,start+uint64_t(f)*span/frames);
        if(out.status!=Done)break;
        uint64_t frameStart=hw.now();
        for(auto& pixel:st.cell)advance(pixel,st.cal.ambient,frameStart,0,st.tuning,st.wires);
        // Probes heat the array. Admit the whole synchronous selection before any probe.
        Power simultaneous;
        if(!f && __builtin_popcount(activeMask)>1){
            simultaneous=predict(st,group(activeMask),railAtStart);
            if(!admissible(simultaneous)){out.status=Current;break;}
            // Even at equal levels one branch can finish early. Less supply sag
            // can push a remaining pair above the tap limit.
            if(__builtin_popcount(activeMask)==3){
                for(unsigned bits=activeMask;bits;bits&=bits-1){
                    unsigned pair=activeMask^(bits & -bits);
                    if(!admissible(predict(st,group(pair),railAtStart))){out.status=Current;break;}
                }
                if(out.status!=Done)break;
            }
        }
        float aim[9]{};unsigned probeMask=0;
        for(int i=0;i<9;i++)if(activeMask>>i&1){
            unsigned index=f*tranches[i]/frames;
            bool next=f==0||index!=(f-1)*tranches[i]/frames;
            aim[i]=targets[i]*float(index+1)/tranches[i];
            if(next&&!(plan.shortMask>>i&1))probeMask|=1U<<i;
        }
        unsigned dwell[9]={};
        std::copy_n(probeUs,9,dwell);
        if(__builtin_popcount(probeMask)>1){
            // Shared taps make some selected branches cooler at the same group duty.
            // Deposit part of their extra demand during their already required probe,
            // eliminating otherwise separate trailing enable/latch transitions.
            auto pg=(!f && probeMask==activeMask)?simultaneous:predict(st,group(probeMask),hw.voltage());
            float pSingle[9]{},sharedUs=1.e8f;
            for(int i=0;i<9;i++)if(probeMask>>i&1){
                auto ps=predict(st,isolated(i),hw.voltage());pSingle[i]=ps.site[i];
                sharedUs=std::min(sharedUs,std::max(0.f,aim[i]-out.dose[i]-probeUs[i]*pSingle[i])/pg.site[i]);
            }
            for(int i=0;i<9;i++)if(probeMask>>i&1){
                float need=aim[i]-out.dose[i];
                float want=(need-sharedUs*pg.site[i])/pSingle[i];
                float permitted=std::min({160.f,need/bound,C20*massScale(st.wires)*(st.ceiling-MarginK-st.cell[i].upper)/bound-6.f});
                dwell[i]=unsigned(std::max(float(probeUs[i]),std::min(std::round(want),std::floor(permitted))));
            }
        }
        for(unsigned i=0;i<9&&out.status==Done;i++)
            if(probeMask>>i&1)out.status=attempt(1U<<i,isolated(i),dwell[i],i);
        for(int iter=0;iter<100&&out.status==Done;iter++){
            unsigned active=0;
            for(int i=0;i<9;i++)if((activeMask>>i&1)&&aim[i]-out.dose[i]>=bound*MinSlot*.5f)active|=1U<<i;
            if(!active)break;
            auto pins=group(active);auto p=predict(st,pins,hw.voltage());
            float scale=currentScale[active]>0?currentScale[active]:1.f;
            for(float& w:p.site)w*=scale*scale;
            float duration=st.mode==Interleave?128:MaxSlot,weakestNeed=0,maxWithinTolerance=duration;
            for(int i=0;i<9;i++)if(active>>i&1){
                float available=C20*massScale(st.wires)*(st.ceiling-MarginK-st.cell[i].upper)/bound-6.f;
                float w=std::max(.01f,p.site[i]),need=aim[i]-out.dose[i];
                duration=std::min(duration,std::min(available,need/w));
                weakestNeed=std::max(weakestNeed,need/w);
                maxWithinTolerance=std::min(maxWithinTolerance,std::min(available,(need+bound*MinSlot*.5f)/w));
            }
            // When another setup may not fit, spend the last joint dwell on the
            // neediest branch while all other branches remain within one half-slot
            // energy allowance. No thermal, current or wall-time limit changes.
            uint64_t current=hw.now();
            if(__builtin_popcount(active)>1 && (current>=deadline||deadline-current<unsigned(std::max(0.f,duration)+85)))
                duration=std::min(weakestNeed,maxWithinTolerance);
            if(duration<0){out.status=Temperature;break;}
            unsigned us=std::clamp(unsigned(std::lround(duration)),unsigned(MinSlot),unsigned(MaxSlot));
            out.status=attempt(active,pins,us,-1);
            if(iter==99&&out.status==Done)out.status=Timing;
        }
    }
    if(out.status==Done)out.status=waitRunning(hw,deadline);
    if(out.status!=Done&&out.status!=Unarmed&&!(out.status==Current&&!out.started)&&out.status!=Temperature&&out.status!=Timing&&out.status!=ProbeDue){
        st.armed=false;st.fault=true;
    }
    return out.status;
}
} // namespace tpp
