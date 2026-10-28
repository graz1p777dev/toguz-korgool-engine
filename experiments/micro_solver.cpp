#include <algorithm>
#include <array>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <deque>
#include <fstream>
#include <functional>
#include <iostream>
#include <numeric>
#include <random>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

// Research prototype, C++23. Normative rules: ../FORMAL_MODEL.md.
// Complete state equality is used after hashing. No selective search/pruning.
struct State {
  std::array<uint8_t,18> p{};
  std::array<uint8_t,2> q{};
  std::array<uint8_t,2> t{9,9}; // none=9; otherwise opponent local pit 0..7
  uint8_t side=0;
  bool operator==(const State&) const = default;
};
struct Hash {
  size_t operator()(const State& s) const {
    uint64_t h=1469598103934665603ULL;
    auto put=[&](uint8_t v){ h=(h^v)*1099511628211ULL; };
    for(auto x:s.p)put(x);
    for(auto x:s.q)put(x);
    for(auto x:s.t)put(x);
    put(s.side);
    return h;
  }
};
int total_board(const State& s){return std::accumulate(s.p.begin(),s.p.end(),0);}
int owner(const State& s,int pit){
  int bank=pit/9, local=pit%9;
  return s.t[1-bank]==local ? 1-bank : -1;
}
std::vector<int> legal(const State& s){
  std::vector<int> m;
  for(int i=9*s.side;i<9*s.side+9;++i) if(s.p[i])m.push_back(i);
  return m;
}
// 2=nonterminal, otherwise WDL relative to side to move.
int terminal(const State& s){
  if(s.q[0]>=82) return s.side==0 ? 1:-1;
  if(s.q[1]>=82) return s.side==1 ? 1:-1;
  if(!legal(s).empty())return 2;
  int a=s.q[0], b=s.q[1];
  for(int i=0;i<9;++i)a+=s.p[i];
  for(int i=9;i<18;++i)b+=s.p[i];
  int fixed=(a>b)-(a<b);
  return s.side==0?fixed:-fixed;
}
void valid(const State& s){
  assert(total_board(s)+s.q[0]+s.q[1]==162);
  assert(s.side<=1);
  for(int a=0;a<2;++a){
    assert(s.t[a]==9||s.t[a]<8);
    if(s.t[a]!=9)assert(s.p[9*(1-a)+s.t[a]]==0);
  }
  assert(s.t[0]==9||s.t[1]==9||s.t[0]!=s.t[1]);
}
State move(const State& in,int src){
  assert(in.side==src/9 && in.p[src]>0);
  State s=in;
  int a=s.side, n=s.p[src]; s.p[src]=0;
  int start=n==1?(src+1)%18:src;
  // Quotient/remainder implementation, independent of Python stone loop.
  int laps=n/18, rem=n%18;
  for(int j=0;j<18;++j){
    int k=(start+j)%18, add=laps+(j<rem);
    int o=owner(s,k);
    if(o<0)s.p[k]+=add; else s.q[o]+=add;
  }
  int end=(start+n-1)%18;
  if(owner(s,end)<0 && end/9!=a){
    if(s.p[end]%2==0){s.q[a]+=s.p[end];s.p[end]=0;}
    else if(s.p[end]==3 && s.t[a]==9 && end%9!=8 && s.t[1-a]!=end%9){
      s.q[a]+=3;s.p[end]=0;s.t[a]=end%9;
    }
  }
  s.side=1-a;
  valid(s);
  assert(s.q[0]>=in.q[0]&&s.q[1]>=in.q[1]);
  return s;
}
State rotate(const State& s){
  State r=s;
  for(int i=0;i<18;++i)r.p[(i+9)%18]=s.p[i];
  std::swap(r.q[0],r.q[1]);std::swap(r.t[0],r.t[1]);r.side^=1;
  return r;
}
int sink_potential(const State& s){
  int best=1000000;
  for(int a=0;a<2;++a)if(s.t[a]!=9){
    int sink=9*(1-a)+s.t[a], phi=0;
    for(int i=0;i<18;++i)phi+=s.p[i]*((sink-i+18)%18);
    best=std::min(best,phi);
  }
  return best;
}
int sink_rank(const State& s){
  int r=total_board(s);
  return 17*r*(r-1)/2+r+sink_potential(s);
}
uint64_t perft(const State& s,int d){
  if(d==0)return 1;
  if(terminal(s)!=2)return 0;
  uint64_t sum=0;
  for(int m:legal(s))sum+=perft(move(s,m),d-1);
  return sum;
}
void print_state(std::ostream& o,const State& s){
  o<<"{\"p\":[";
  for(int i=0;i<18;++i)o<<(i?",":"")<<int(s.p[i]);
  o<<"],\"q\":["<<int(s.q[0])<<","<<int(s.q[1])<<"],\"t\":["<<int(s.t[0])<<","<<int(s.t[1])<<"],\"side\":"<<int(s.side)<<"}";
}
int main(int argc,char** argv){
  int K=argc>1?std::stoi(argv[1]):3;
  std::string out=argc>2?argv[2]:"micro_results.json";
  auto begin=std::chrono::steady_clock::now();
  std::vector<State> states;
  std::vector<std::pair<uint32_t,uint32_t>> groups;
  State temp;
  for(int ta: {9,0,1,2,3,4,5,6,7})for(int tb:{9,0,1,2,3,4,5,6,7}){
    if(ta!=9&&ta==tb)continue;
    temp.t={uint8_t(ta),uint8_t(tb)};
    std::vector<int> active;
    for(int i=0;i<18;++i)if(owner(temp,i)<0)active.push_back(i);
    for(int n=0;n<=K;++n){
      temp.p.fill(0);
      std::function<void(size_t,int)> enumerate=[&](size_t at,int left){
        if(at==active.size()){
          if(left)return;
          for(int side=0;side<2;++side){
            temp.side=side;
            uint32_t first=states.size();
            for(int q0=std::max(0,81-n);q0<=std::min(81,162-n);++q0){
              temp.q={uint8_t(q0),uint8_t(162-n-q0)};
              valid(temp); states.push_back(temp);
            }
            groups.emplace_back(first,states.size());
          }
          return;
        }
        for(int v=0;v<=left;++v){temp.p[active[at]]=v;enumerate(at+1,left-v);}
        temp.p[active[at]]=0;
      };
      enumerate(0,n);
    }
  }
  std::unordered_map<State,uint32_t,Hash> index;
  index.reserve(states.size()*1.2);
  for(uint32_t i=0;i<states.size();++i){
    auto inserted=index.emplace(states[i],i).second;
    if(!inserted){std::cerr<<"Duplicate enumeration state\n";return 1;}
  }
  const uint32_t N=states.size(), sinkWin=N, sinkLoss=N+1,sinkDraw=N+2;
  std::vector<std::vector<uint32_t>> pred(N+3);
  std::vector<uint8_t> remaining(N+3,0);
  std::vector<int8_t> value(N+3,2);
  std::vector<uint32_t> rank(N+3,0), maxrank(N+3,0);
  std::vector<int8_t> witness(N,-1);
  std::deque<uint32_t> queue;
  uint64_t edges=0, rotation_checks=0;
  value[sinkWin]=1;value[sinkLoss]=-1;value[sinkDraw]=0;
  queue.push_back(sinkWin);queue.push_back(sinkLoss);
  for(uint32_t i=0;i<N;++i){
    const auto& s=states[i];int t=terminal(s);
    if(t!=2){value[i]=t;if(t)queue.push_back(i);continue;}
    auto moves=legal(s);remaining[i]=moves.size();
    for(int m:moves){
      State child=move(s,m);
      assert(rotate(child)==move(rotate(s),(m+9)%18));++rotation_checks;
      int ct=terminal(child);uint32_t j;
      if(ct==2){auto it=index.find(child);assert(it!=index.end());j=it->second;}
      else j=ct==1?sinkWin:ct==-1?sinkLoss:sinkDraw;
      pred[j].push_back(i);++edges;
    }
  }
  uint64_t queued=0;
  while(!queue.empty()){
    uint32_t child=queue.front();queue.pop_front();++queued;
    for(uint32_t parent:pred[child]){
      if(value[parent]!=2)continue;
      if(value[child]==-1){
        value[parent]=1;rank[parent]=rank[child]+1;queue.push_back(parent);
      }else if(value[child]==1){
        maxrank[parent]=std::max(maxrank[parent],rank[child]);
        assert(remaining[parent]);
        if(--remaining[parent]==0){value[parent]=-1;rank[parent]=maxrank[parent]+1;queue.push_back(parent);}
      }
    }
  }
  uint64_t wdl[3]{}, nonterminalDraws=0, monotoneChecks=0, monotoneFailures=0, rotationValueChecks=0;
  uint32_t maxRank=0;
  for(uint32_t i=0;i<N;++i){
    if(value[i]==2)value[i]=0;
    ++wdl[value[i]+1];maxRank=std::max(maxRank,rank[i]);
    if(!value[i]&&terminal(states[i])==2)++nonterminalDraws;
  }
  for(auto [first,last]:groups){
    int prev=-2;
    for(uint32_t i=first;i<last;++i){
      int fixed=states[i].side?-value[i]:value[i];
      if(prev!=-2){++monotoneChecks;if(fixed<prev)++monotoneFailures;}
      prev=fixed;
    }
  }
  uint64_t recurrenceChecks=0, certificateChecks=0;
  for(uint32_t i=0;i<N;++i){
    assert(value[i]==value[index.at(rotate(states[i]))]);++rotationValueChecks;
    if(terminal(states[i])!=2)continue;
    int best=-2;bool progress=false,drawEscape=false;
    for(int m:legal(states[i])){
      State child=move(states[i],m);int cv=terminal(child);uint32_t cr=0;
      if(cv==2){auto j=index.at(child);cv=value[j];cr=rank[j];}
      best=std::max(best,-cv);
      if(value[i]==1 && cv==-1 && cr<rank[i]){progress=true;witness[i]=m;}
      if(value[i]==-1)assert(cv==1 && cr<rank[i]);
      if(value[i]==0){assert(cv>=0);if(cv==0)drawEscape=true;}
    }
    assert(best==value[i]);++recurrenceChecks;
    if(value[i]==1)assert(progress);
    if(value[i]==0)assert(drawEscape);
    ++certificateChecks;
  }
  // Independent dynamic program on the proved acyclic tuz subspace.
  // It ignores early-majority stopping and maximizes final P0 stone count.
  // Compare the induced WDL with the expanded early-stop graph above.
  std::vector<uint32_t> groupOf(N), order;
  for(uint32_t g=0;g<groups.size();++g){
    auto [first,last]=groups[g];
    for(uint32_t i=first;i<last;++i)groupOf[i]=g;
    if(states[first].t[0]!=9||states[first].t[1]!=9)order.push_back(g);
  }
  std::sort(order.begin(),order.end(),[&](uint32_t a,uint32_t b){
    return sink_rank(states[groups[a].first])<sink_rank(states[groups[b].first]);
  });
  std::vector<int16_t> future(groups.size(),-1);
  uint64_t scalarChecks=0, rankChecks=0;
  for(uint32_t g:order){
    auto [first,last]=groups[g];const State& s=states[first];auto moves=legal(s);
    int best=s.side?1000:-1000;
    if(moves.empty())best=std::accumulate(s.p.begin(),s.p.begin()+9,0);
    else for(int m:moves){
      State child=move(s,m);
      assert(sink_rank(child)<sink_rank(s));++rankChecks;
      int c0=child.q[0]-s.q[0], r=total_board(child);
      child.q={uint8_t(81-r),81};
      uint32_t cg=groupOf[index.at(child)];
      assert(future[cg]>=0);
      int candidate=c0+future[cg];
      if(s.side)best=std::min(best,candidate);else best=std::max(best,candidate);
    }
    future[g]=best;
    assert(best>=0&&best<=total_board(s));
    for(uint32_t i=first;i<last;++i){
      int margin=states[i].q[0]+best-81;
      int v=(margin>0)-(margin<0);if(s.side)v=-v;
      assert(v==value[i]);++scalarChecks;
    }
  }
  State initial;initial.p.fill(9);
  std::vector<uint64_t> pf;
  for(int d=1;d<=7;++d)pf.push_back(perft(initial,d));
  // Uniform-random legal move sample, not an estimate of expert play.
  std::mt19937_64 rng(20261028);std::vector<int> lengths;
  uint64_t branchSum=0,visited=0,repetitions=0,cutoffs=0,randomWDL[3]{};
  std::ofstream sample(out+".transitions.jsonl");
  int exported=0;
  for(int game=0;game<5000;++game){
    State s=initial;int ply=0;std::unordered_set<State,Hash> seen;
    while(terminal(s)==2 && ply<2000){
      if(!seen.insert(s).second){++repetitions;break;}
      auto ms=legal(s);branchSum+=ms.size();++visited;
      int m=ms[std::uniform_int_distribution<int>(0,int(ms.size())-1)(rng)];
      State next=move(s,m);
      for(int a=0;a<2;++a)if(next.t[a]==9)assert(next.q[a]%2==0);
      if(exported<10000){
        sample<<"{\"before\":";print_state(sample,s);sample<<",\"move\":"<<m<<",\"after\":";print_state(sample,next);sample<<"}\n";++exported;
      }
      s=next;++ply;
    }
    if(ply==2000)++cutoffs;
    if(terminal(s)!=2){int r=terminal(s);if(s.side)r=-r;++randomWDL[r+1];}
    lengths.push_back(ply);
  }
  std::sort(lengths.begin(),lengths.end());
  State mirrorA;mirrorA.q={80,80};mirrorA.p[0]=2;
  State mirrorB=mirrorA;mirrorB.p[0]=0;mirrorB.p[8]=2;
  State cycle;cycle.q={80,80};cycle.p[8]=cycle.p[17]=1;
  State cyc=cycle;
  std::vector<int> cycleMoves{8,17};
  for(int i=0;i<8;++i){cycleMoves.push_back(i);cycleMoves.push_back(9+i);}
  for(int m:cycleMoves){assert(terminal(cyc)==2);cyc=move(cyc,m);}
  assert(cyc==cycle);
  double seconds=std::chrono::duration<double>(std::chrono::steady_clock::now()-begin).count();
  std::ofstream o(out);
  o<<"{\n\"profile\":\"KG-core-infinite-draw-v1\",\n\"K\":"<<K<<",\n\"states\":"<<N<<",\n\"board_groups\":"<<groups.size()<<",\n\"edges\":"<<edges<<",\n\"wdl_side_to_move\":{\"loss\":"<<wdl[0]<<",\"draw\":"<<wdl[1]<<",\"win\":"<<wdl[2]<<"},\n";
  o<<"\"nonterminal_draws\":"<<nonterminalDraws<<",\n\"max_attractor_rank\":"<<maxRank<<",\n\"monotonicity_checks\":"<<monotoneChecks<<",\n\"monotonicity_failures\":"<<monotoneFailures<<",\n\"rotation_move_checks\":"<<rotation_checks<<",\n\"rotation_value_checks\":"<<rotationValueChecks<<",\n\"bellman_checks\":"<<recurrenceChecks<<",\n\"progress_certificate_checks\":"<<certificateChecks<<",\n";
  o<<"\"scalar_tuz_board_groups\":"<<order.size()<<",\n\"scalar_tuz_wdl_checks\":"<<scalarChecks<<",\n\"sink_rank_checks\":"<<rankChecks<<",\n";
  o<<"\"perft\":[";for(size_t i=0;i<pf.size();++i)o<<(i?",":"")<<pf[i];o<<"],\n";
  o<<"\"random\":{\"seed\":20261028,\"games\":5000,\"visited_nonterminal\":"<<visited<<",\"mean_branching\":"<<double(branchSum)/visited<<",\"mean_plies\":"<<double(std::accumulate(lengths.begin(),lengths.end(),uint64_t(0)))/lengths.size()<<",\"min_plies\":"<<lengths.front()<<",\"median_plies\":"<<lengths[lengths.size()/2]<<",\"p95_plies\":"<<lengths[lengths.size()*95/100]<<",\"max_plies\":"<<lengths.back()<<",\"repetition_stops\":"<<repetitions<<",\"cutoffs\":"<<cutoffs<<",\"player0_wins\":"<<randomWDL[2]<<",\"draws\":"<<randomWDL[1]<<",\"player1_wins\":"<<randomWDL[0]<<"},\n";
  o<<"\"mirror_counterexample_values\":["<<int(value[index.at(mirrorA)])<<","<<int(value[index.at(mirrorB)])<<"],\n\"cycle_plies\":18,\n\"cycle_state_value\":"<<int(value[index.at(cycle)])<<",\n\"transition_samples\":"<<exported<<",\n\"wall_seconds_all_experiments\":"<<seconds<<"\n}\n";
  std::cout<<"Wrote "<<out<<"; "<<N<<" states, "<<edges<<" edges; monotonicity failures "<<monotoneFailures<<"; total "<<seconds<<" s\n";
}
