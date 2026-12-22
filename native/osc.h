// OSC for the R2L display. Drive commands are one-way.
#pragma once
#include "control.h"
#include <cstdio>
namespace tpp {
inline uint32_t word(const uint8_t* p){return (uint32_t(p[0])<<24)|(uint32_t(p[1])<<16)|(uint32_t(p[2])<<8)|p[3];}
inline void putWord(uint8_t* p,uint32_t v){p[0]=v>>24;p[1]=v>>16;p[2]=v>>8;p[3]=v;}
struct Cursor {
    const uint8_t* p;unsigned n;
    const char* string(){
        unsigned end=0;while(end<n&&p[end])end++;
        unsigned padded=(end+4)&~3U;
        if(end>=n||padded>n)return nullptr;
        for(unsigned i=end;i<padded;i++)if(p[i])return nullptr;
        auto text=reinterpret_cast<const char*>(p);p+=padded;n-=padded;return text;
    }
    uint32_t integer(){auto v=word(p);p+=4;n-=4;return v;}
    float real(){auto u=integer();float f;memcpy(&f,&u,4);return f;}
};
enum class Operation { Pulse, Train, SetMode, SetLimit, Status, TrainStatus, TemperatureQuery };
struct Request {
    Operation op=Operation::Pulse;
    bool train=false,weighted=false;
    Mode mode=DefaultMode;
    int pulses=0;
    unsigned periodUs=0,spanUs=0,active=0,count=0;
    uint8_t order[9]{};
    float levels[9]{},limit=0;
};
inline Outcome parseMessage(Cursor c,const char* addr,Request& req){
    const char* a=c.string();const char* t=c.string();
    if(!a||!t)return Bad;
    size_t base=strlen(addr);
    if(strncmp(a,addr,base)||(a[base]&&a[base]!='/'))return WrongUnit;
    const char* suffix=a+base;
    if(!strcmp(t,",")&&!c.n){
        if(!strcmp(suffix,"/temperature"))req.op=Operation::TemperatureQuery;
        else if(!strcmp(suffix,"/status"))req.op=Operation::Status;
        else if(!strcmp(suffix,"/train/status"))req.op=Operation::TrainStatus;
        else return Bad;
        return Done;
    }
    if(!strcmp(suffix,"/config")){
        req.op=Operation::SetMode;
        if(strcmp(t,",s"))return Bad;
        const char* mode=c.string();
        if(!mode||c.n)return Bad;
        if(!strcmp(mode,"synchronous"))req.mode=Synchronous;
        else if(!strcmp(mode,"interleave"))req.mode=Interleave;
        else return Bad;
        return Done;
    }
    if(!strcmp(suffix,"/config/limit")){
        req.op=Operation::SetLimit;
        if(strcmp(t,",f")||c.n!=4)return Bad;
        req.limit=c.real();
        return std::isfinite(req.limit)&&req.limit>=100&&req.limit<=750?Done:Bad;
    }
    req.train=!strcmp(suffix,"/train");
    req.op=req.train?Operation::Train:Operation::Pulse;
    req.weighted=req.train||!strcmp(suffix,"/pattern");
    if(!req.weighted&&*suffix)return Bad;
    const char* prefix=req.train?",iff":req.weighted?",f":",ff";
    unsigned prefixLen=strlen(prefix);
    if(strncmp(t,prefix,prefixLen)||c.n!=4*(strlen(t)-1))return Bad;
    const char* siteTags=t+prefixLen;
    unsigned sites=0;
    while(*siteTags){
        if(*siteTags++!='i'||(req.weighted&&*siteTags++!='f')||++sites>9)return Bad;
    }
    if(!sites||(req.mode==Synchronous&&sites>3))return Bad;
    if(req.train)req.pulses=int(c.integer());
    const float level=req.weighted?0:c.real();
    const float ms=c.real();
    if(!std::isfinite(ms)||ms<1||ms>100)return Bad;
    req.spanUs=unsigned(std::lround(double(ms)*1000));
    if(req.train){
        float duty=c.real();
        if(req.pulses<1||req.pulses>32||!std::isfinite(duty)||duty<.05f||duty>1)return Bad;
        req.periodUs=unsigned(std::lround(double(req.spanUs)/duty));
    }
    unsigned seen=0;
    while(c.n){
        int id=int(c.integer()),row=id/10,col=id%10;
        if(row<1||row>3||col<1||col>3)return Bad;
        unsigned site=(row-1)*3+col-1,bit=1U<<site;
        if(seen&bit)return Bad;
        seen|=bit;
        float l=req.weighted?c.real():level;
        if(!std::isfinite(l)||l<0||l>1)return Bad;
        req.levels[site]=l;
        if(l>0){req.order[req.count++]=site;req.active|=bit;}
    }
    // The board has one RUN signal. Distinct simultaneous PWM fractions
    // cannot share that signal. A pattern may still set each level separately
    // in the default interleaved mode.
    if(req.mode==Synchronous)
        for(unsigned n=1;n<req.count;n++)
            if(req.levels[req.order[n]]!=req.levels[req.order[0]])return Bad;
    if(req.train){
        const unsigned passUs=req.spanUs*(req.mode==Interleave?req.count:1);
        req.periodUs=std::max(req.periodUs,passUs);
        if(uint64_t(req.pulses-1)*req.periodUs+passUs>2000000)return Bad;
    }
    return Done;
}
struct Writer {
    char tags[64]={','};uint8_t values[370]{};unsigned count=1,size=0;
    void integer(int32_t x){tags[count++]='i';putWord(values+size,uint32_t(x));size+=4;}
    void real(float f){tags[count++]='f';uint32_t u;memcpy(&u,&f,4);putWord(values+size,u);size+=4;}
    void string(const char* s){tags[count++]='s';unsigned n=strlen(s);memcpy(values+size,s,n);size+=(n+4)&~3U;}
    unsigned finish(const char* addr,const char* suffix,uint8_t* out)const{
        char path[50];snprintf(path,sizeof(path),"%s%s",addr,suffix);
        unsigned n=(strlen(path)+4)&~3U,m=(count+4)&~3U;
        memset(out,0,n+m);memcpy(out,path,strlen(path));memcpy(out+n,tags,count);memcpy(out+n+m,values,size);return n+m+size;
    }
};
struct TrainProgress {
    int requested=0,completed=0;
    const char* result="idle";
};
template<class Hardware> Outcome runPass(State& st,Hardware& hw,const Request& r){
    if(!r.count)return Idle;
    if(!st.calibrated)return MissingCal;
    if(!st.armed||!st.initialized||st.fault)return Unarmed;
    if(st.mode==Synchronous)
        return runPulse(st,hw,r.active,r.spanUs,r.levels);
    // Each active pixel owns the requested duration, in packet order.
    for(unsigned k=0;k<r.count;k++){
        auto code=runPulse(st,hw,1U<<r.order[k],r.spanUs,r.levels);
        if(code!=Done)return code;
    }
    return Done;
}
template<class Hardware> Outcome runTrain(State& st,Hardware& hw,const Request& r,TrainProgress& progress){
    progress={r.pulses,0,"playing"};
    uint64_t start=hw.now();
    for(int j=0;j<r.pulses;j++){
        uint64_t onset=start+uint64_t(j)*r.periodUs;
        if(j){
            auto status=waitRunning(hw,onset);
            if(status!=Done||!hw.readIdle()){
                if(status!=Unarmed){st.armed=false;st.fault=true;}
                return status==Done?Sensor:status;
            }
        }
        auto code=runPass(st,hw,r);
        if(code!=Done)return code;
        progress.completed++;
    }
    return Done;
}
struct Server {
    char addr[32]="/tpp/ta/1";
    Mode mode=DefaultMode;float limit=450;
    TrainProgress progress;
    void reset(int id){snprintf(addr,sizeof(addr),"/tpp/ta/%d",id);progress={};}
    template<class Hardware> unsigned handle(const uint8_t* data,unsigned n,uint8_t* reply,
                                              State& st,Hardware& hw,bool& playing,bool duringPlayback=false){
        playing=false;
        if(!n||n>256||n%4)return 0;
        Request r;
        r.mode=mode;
        Outcome result=parseMessage({data,n},addr,r);
        Writer w;
        if(r.op==Operation::SetMode||r.op==Operation::SetLimit){
            if(result==Done){
                if(r.op==Operation::SetMode)mode=r.mode;
                else limit=r.limit;
            }
            w.string(result==Done?"configured":"invalid");
            return w.finish(addr,r.op==Operation::SetMode?"/config":"/config/limit",reply);
        }
        if(result!=Done)return 0;
        if(r.op==Operation::TemperatureQuery){
            if(!st.initialized||!st.calibrated)return 0;
            // Project copies to a common time. Polling must not change integration steps.
            const auto now=hw.now();
            for(auto pixel:st.cell){
                advance(pixel,st.cal.ambient,now,0,st.tuning,st.wires);
                w.real(pixel.t);
            }
            return w.finish(addr,"/temperature",reply);
        }
        if(r.op==Operation::TrainStatus){
            w.integer(progress.requested);w.integer(progress.completed);w.string(progress.result);
            return w.finish(addr,"/train/status",reply);
        }
        if(r.op==Operation::Status){
            if(!duringPlayback)hw.readIdle();
            w.string(!st.armed||st.fault?"disabled":duringPlayback?"playing":"ready");w.integer(st.calibrated);w.integer(st.fault);
            w.integer(st.wires);w.real(hw.voltage());w.real(limit);
            w.string(mode==Interleave?"interleave":"synchronous");
            return w.finish(addr,"/status",reply);
        }
        if(duringPlayback)return 0;
        st.mode=mode;st.ceiling=limit;playing=true;
        if(!hw.readIdle()){
            st.armed=false;st.fault=true;
            if(r.train)progress={r.pulses,0,"invalid_rail"};
            return 0;
        }
        if(r.train)progress.result=outcomeName(runTrain(st,hw,r,progress));
        else runPass(st,hw,r);
        return 0;
    }
};
}
