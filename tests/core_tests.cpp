#include "core.hpp"
#include <iostream>
#include <random>
#include <algorithm>
using namespace kg;
void check(bool v,const char*m){if(!v){std::cerr<<m<<'\n';std::exit(1);}}
int main(){State z; z.q={81,81}; check(terminal(z).has_value() && *terminal(z)==0,"81:81"); z.q={82,80};check(terminal(z).has_value() && *terminal(z)==1,"82 win");z.q={80,80};z.p[9]=2;check(terminal(z).has_value() && *terminal(z)==-1,"starvation sweep");z.side=1;check(!terminal(z).has_value(),"starvation turn");std::string err;z.p[9]=3;check(!valid(z,err),"invalid total");auto s=initial();uint64_t p[]={9,73,613,5199,43184,360035};for(int d=1;d<=6;d++)check(perft(s,d)==p[d-1],"perft");std::mt19937 rng(20261028);for(int i=0;i<100;i++){s=initial();for(int k=0;k<i&&!terminal(s);k++){auto v=legal(s);auto next=move(s,v[rng()%v.size()]);std::string e;check(valid(next,e),"state invariants");check(hash(next)==hash(State(next)),"hash copy");s=next;}if(terminal(s))continue;for(int d=1;d<=3;d++){auto a=search(s,{d,0,0,true});auto b=search(s,{d,0,0,false});check(a.score==b.score,"tt mismatch");check(a.score==minimax(s,d),"minimax mismatch");}auto a=search(s,{30,0,1,true});auto v=legal(s);check(std::find(v.begin(),v.end(),a.move)!=v.end(),"timeout move illegal");}std::cout<<"perft 1-6, 100 positions invariants/minimax/TT/timeout passed\n";}

