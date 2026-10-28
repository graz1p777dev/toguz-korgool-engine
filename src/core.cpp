#include "core.hpp"
#include "neural.hpp"
#include <algorithm>
#include <numeric>
#include <stdexcept>
#include <chrono>
#include <cmath>
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif
namespace kg {
State initial(){ State s; s.p.fill(9); return s; }
int owner(const State& s,int i){int a=1-i/9;return s.t[a]==i%9?a:-1;}
bool valid(const State&s,std::string& e){if(s.side<0||s.side>1){e="invalid side";return false;} int n=0;for(int v:s.p){if(v<0||v>162){e="invalid pit";return false;}n+=v;}for(int v:s.q){if(v<0||v>162){e="invalid score";return false;}n+=v;}if(n!=162){e="stone total must equal 162";return false;}for(int a=0;a<2;a++){if(s.t[a]<-1||s.t[a]>7){e="invalid tuz";return false;}if(s.t[a]>=0&&s.p[(1-a)*9+s.t[a]]!=0){e="nonempty tuz";return false;}}if(s.t[0]>=0&&s.t[0]==s.t[1]){e="matching tuz indices";return false;}return true;}
std::vector<int> legal(const State&s){std::vector<int> v;for(int i=s.side*9;i<s.side*9+9;i++)if(s.p[i]>0&&owner(s,i)<0)v.push_back(i);return v;}
std::optional<int> terminal(const State&s){if(s.q[0]>=82)return s.side==0?1:-1;if(s.q[1]>=82)return s.side==1?1:-1;for(int i=s.side*9;i<s.side*9+9;i++)if(s.p[i]>0)return {};int a=s.q[0],b=s.q[1];for(int i=0;i<9;i++){a+=s.p[i];b+=s.p[i+9];}int v=(a>b)-(a<b);return s.side==0?v:-v;}
State move(const State& in,int m){if(m<0||m>=18||m/9!=in.side||in.p[m]==0||owner(in,m)>=0||terminal(in))throw std::runtime_error("illegal move");State s=in;int a=s.side,n=s.p[m];s.p[m]=0;int start=n==1?(m+1)%18:m;for(int i=0;i<18;i++){int j=(start+i)%18,add=n/18+(i<n%18),o=owner(s,j);if(o<0)s.p[j]+=add;else s.q[o]+=add;}int end=(start+n-1)%18;if(owner(s,end)<0&&end/9!=a){if(s.p[end]%2==0){s.q[a]+=s.p[end];s.p[end]=0;}else if(s.p[end]==3&&s.t[a]<0&&end%9!=8&&s.t[1-a]!=end%9){s.q[a]+=3;s.p[end]=0;s.t[a]=end%9;}}s.side^=1;return s;}
static uint64_t mix(uint64_t x){x+=0x9e3779b97f4a7c15ULL;x=(x^(x>>30))*0xbf58476d1ce4e5b9ULL;x=(x^(x>>27))*0x94d049bb133111ebULL;return x^(x>>31);}
uint64_t hash(const State&s){uint64_t h=0;for(int i=0;i<18;i++)h^=mix(i*163+s.p[i]);for(int a=0;a<2;a++){h^=mix(4000+a*163+s.q[a]);h^=mix(5000+a*9+s.t[a]+1);}return h^mix(5100+s.side);}
uint64_t perft(const State&s,int d){if(d==0)return 1;if(terminal(s))return 0;uint64_t n=0;for(int m:legal(s))n+=perft(move(s,m),d-1);return n;}
int evaluate(const State&s){int a=s.side,b=1-a;int boarda=0,boardb=0;for(int i=0;i<9;i++){boarda+=s.p[a*9+i];boardb+=s.p[b*9+i];}return 100*(s.q[a]-s.q[b])+2*(boarda-boardb)+40*((s.t[a]>=0)-(s.t[b]>=0));}
constexpr int WIN=1000000,INF=2000000;
int minimax(const State&s,int d){if(auto t=terminal(s))return *t*WIN;if(d==0)return evaluate(s);int best=-INF;for(int m:legal(s))best=std::max(best,-minimax(move(s,m),d-1));return best;}

struct Entry { uint64_t key=0; State s{}; int depth=-1,value=0,flag=0,best=-1; uint32_t generation=0; };
struct Storage { std::vector<Entry> table; uint32_t generation=0; };
#ifdef _WIN32
// Use the OS thread cleanup facility directly. MinGW's C++ thread_local
// destructor list can corrupt the heap when dataset workers exit concurrently.
// FLS retains one reusable table per worker and releases it at worker exit.
static void CALLBACK destroy_storage(void* value){delete static_cast<Storage*>(value);}
static Storage& search_storage(){
 static const DWORD slot=FlsAlloc(destroy_storage);
 if(slot==FLS_OUT_OF_INDEXES)throw std::runtime_error("cannot allocate search storage slot");
 auto* cache=static_cast<Storage*>(FlsGetValue(slot));
 if(!cache){
  cache=new Storage;
  if(!FlsSetValue(slot,cache)){delete cache;throw std::runtime_error("cannot initialize search storage");}
 }
 return *cache;
}
#else
static Storage& search_storage(){thread_local Storage cache;return cache;}
#endif
struct Worker {
 Limits lim;std::chrono::steady_clock::time_point start;uint64_t nodes=0;uint32_t generation;std::vector<Entry>* table;struct Stop{};
 std::array<std::array<int,2>,101> killers{};
 std::array<std::array<int,18>,2> history{};
 void init_ordering(){for(auto& k:killers)k={-1,-1};}
 void check(){if((lim.nodes&&nodes>=lim.nodes)||(lim.ms&&std::chrono::steady_clock::now()-start>=std::chrono::milliseconds(lim.ms)))throw Stop{};nodes++;}
 int go(const State&s,int d,int alpha,int beta,std::vector<int>&pv,int ply=0){
  check();if(auto t=terminal(s))return *t*WIN;if(d==0)return neural_evaluate(s,lim.model,lim.blend);
  uint64_t h=hash(s);Entry* e=table?&(*table)[h%table->size()]:nullptr;int hint=-1;
  // Depth equality preserves the requested fixed-depth minimax function. Bounds
  // can cut off directly, but never tighten the window used to classify a result.
  if(e&&e->generation==generation&&e->key==h&&e->s==s){hint=e->best;if(e->depth==d&&(e->flag==0||(e->flag==1&&e->value>=beta)||(e->flag==2&&e->value<=alpha))){pv={hint};return e->value;}}
  int orig=alpha,obeta=beta;
  struct Child{State state;int action,priority;};std::array<Child,9> children;int count=0;
  for(int m=s.side*9;m<s.side*9+9;m++)if(s.p[m]>0&&owner(s,m)<0){State c=move(s,m);int gain=c.q[s.side]-s.q[s.side];int priority=history[s.side][m];if(gain)priority+=1000000+gain*10000;if(c.t[s.side]!=s.t[s.side])priority+=500000;if(m==killers[ply][0])priority+=200000;else if(m==killers[ply][1])priority+=100000;if(m==hint)priority+=100000000;children[count++]={c,m,priority};}
  for(int i=1;i<count;i++){Child c=children[i];int j=i;while(j>0&&children[j-1].priority<c.priority){children[j]=children[j-1];--j;}children[j]=c;}
  int best=-INF,bm=-1;std::vector<int> bp;
  for(int i=0;i<count;i++){
   auto& c=children[i];std::vector<int> cp;int v;
   if(i==0)v=-go(c.state,d-1,-beta,-alpha,cp,ply+1);
   else{
    // Full-depth PVS: a scout only establishes whether this move raises alpha.
    // Any in-window improvement is searched again with the full window.
    v=-go(c.state,d-1,-alpha-1,-alpha,cp,ply+1);
    if(v>alpha&&v<beta){cp.clear();v=-go(c.state,d-1,-beta,-alpha,cp,ply+1);}
   }
   if(v>best){best=v;bm=c.action;bp=std::move(cp);}alpha=std::max(alpha,v);
   if(alpha>=beta){
    // Tactical ordering already handles captures and tuz creation. Quiet
    // cutoffs teach the next branches which moves are worth trying early.
    if(c.state.q[s.side]==s.q[s.side]&&c.state.t[s.side]==s.t[s.side]){
     if(killers[ply][0]!=c.action){killers[ply][1]=killers[ply][0];killers[ply][0]=c.action;}
     int& value=history[s.side][c.action];int bonus=std::min(2048,d*d*16);value+=bonus-value*bonus/32768;
    }
    break;
   }
  }
  pv={bm};pv.insert(pv.end(),bp.begin(),bp.end());if(e){*e={h,s,d,best,best<=orig?2:best>=obeta?1:0,bm,generation};}return best;
 }
};
Result search(const State&s,Limits lim){
 std::string validation_error;if(!valid(s,validation_error))throw std::runtime_error(validation_error);
 if(lim.depth<1||lim.depth>100||lim.ms<0||!std::isfinite(lim.blend)||lim.blend<0||lim.blend>1)throw std::runtime_error("invalid search limits");
 Result r;auto start=std::chrono::steady_clock::now();if(auto t=terminal(s)){r.status="terminal";r.score=*t*WIN;return r;}
 auto moves=legal(s);r.move=moves[0];r.pv={r.move};r.score=neural_evaluate(s,lim.model,lim.blend);
 Storage* cache=lim.tt?&search_storage():nullptr;
 if(cache){if(cache->table.empty())cache->table.resize((16*1024*1024)/sizeof(Entry));if(++cache->generation==0){for(auto&e:cache->table)e.generation=0;cache->generation=1;}}
 Worker w{lim,start,0,cache?cache->generation:0,cache?&cache->table:nullptr};
 w.init_ordering();
 for(int d=1;d<=lim.depth;d++){
  try{
   int center=r.score,width=d==1?INF:100;std::vector<int> pv;int score;
   for(;;){
    int alpha=std::max(-INF,center-width),beta=std::min(INF,center+width);pv.clear();
    score=w.go(s,d,alpha,beta,pv);
    if(score>alpha&&score<beta)break;
    // A failed aspiration search is a bound, never a completed iteration.
    // Widen until an exact result is obtained; Stop leaves r at the last
    // fully completed depth, including when a re-search is interrupted.
    width=std::min(2*INF,std::max(width*2,std::abs(score-center)+100));
   }
   r.score=score;r.move=pv[0];r.pv=std::move(pv);r.depth=d;
  }catch(const Worker::Stop&){break;}
 }
 r.nodes=w.nodes;r.ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();return r;
}
}


