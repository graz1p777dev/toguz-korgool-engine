#include "exact.hpp"
#include <unordered_map>
#include <deque>
#include <numeric>
#include <chrono>
#include <stdexcept>
namespace kg {
struct StateHash { size_t operator()(const State& s) const {return hash(s);} };
struct Node { State state; std::vector<unsigned> pred; std::vector<std::pair<int,unsigned>> children; int value=2, remaining=0, witness=-1; };
ExactResult solve_exact(const State& root){
 auto start=std::chrono::steady_clock::now(); std::string e;if(!valid(root,e))throw std::runtime_error(e);
 if(std::accumulate(root.p.begin(),root.p.end(),0)>3)throw std::runtime_error("exact solver supports at most 3 stones on board");
 std::vector<Node> g;std::unordered_map<State,unsigned,StateHash> ids;g.push_back(Node{root});ids.emplace(root,0);size_t edges=0;
 for(size_t i=0;i<g.size();++i){State s=g[i].state;if(auto t=terminal(s)){g[i].value=*t;continue;}auto moves=legal(s);g[i].remaining=(int)moves.size();for(int m:moves){State child=move(s,m);auto it=ids.find(child);unsigned id;if(it==ids.end()){id=(unsigned)g.size();ids.emplace(child,id);g.push_back(Node{child});}else id=it->second;g[i].children.emplace_back(m,id);g[id].pred.push_back((unsigned)i);++edges;}}
 std::deque<unsigned> q;for(unsigned i=0;i<g.size();++i)if(g[i].value!=2&&g[i].value!=0)q.push_back(i);
 while(!q.empty()){unsigned c=q.front();q.pop_front();int v=g[c].value;for(unsigned p:g[c].pred){auto& parent=g[p];if(parent.value!=2)continue;if(v==-1){parent.value=1;parent.witness=(int)c;q.push_back(p);}else if(v==1&&--parent.remaining==0){parent.value=-1;q.push_back(p);}}}
 for(auto& n:g)if(n.value==2)n.value=0;
 int chosen=-1;if(!g[0].children.empty()){if(g[0].value==1){for(auto [m,c]:g[0].children)if((int)c==g[0].witness){chosen=m;break;}}else{for(auto [m,c]:g[0].children)if(-g[c].value==g[0].value){chosen=m;break;}}if(chosen<0)throw std::logic_error("no optimal witness");}
 return {g[0].value,chosen,g.size(),edges,std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count()};
}
}
