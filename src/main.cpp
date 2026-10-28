#include "core.hpp"
#include "exact.hpp"
#include "neural.hpp"
#include "json.hpp"
#include <iostream>
#include <fstream>
#include <random>
#include <iomanip>
#include <thread>
#include <atomic>
#include <mutex>
#include <cmath>
using namespace kg;using json=nlohmann::json;
json pack(const State&s){return {{"pits",s.p},{"scores",s.q},{"tuzes",s.t},{"side",s.side}};}
State unpack(const json&j){
 auto integer=[](const json&v){if(!v.is_number_integer()||v.get<double>()<(-2147483647.0-1)||v.get<double>()>2147483647.0)throw std::runtime_error("32-bit integer expected");return v.get<int>();};
 for(const char*key:{"pits","scores","tuzes"}){if(!j.at(key).is_array()||j.at(key).size()!=(std::string(key)=="pits"?18u:2u))throw std::runtime_error("invalid array length");for(const auto&v:j.at(key))integer(v);}
 State s;s.p=j.at("pits").get<std::array<int,18>>();s.q=j.at("scores").get<std::array<int,2>>();s.t=j.at("tuzes").get<std::array<int,2>>();s.side=integer(j.at("side"));std::string err;if(!valid(s,err))throw std::runtime_error(err);return s;
}
json result(const Result&r){return {{"move",r.move<0?0:r.move%9+1},{"global_move",r.move},{"score",r.score},{"status",r.status},{"depth",r.depth},{"nodes",r.nodes},{"time_ms",r.ms},{"nps",r.ms>0?uint64_t(r.nodes*1000/r.ms):0},{"pv_global_zero_based",r.pv}};}
void show(const State&s){std::cout<<"Player 1: ";for(int i=9;i<18;i++)std::cout<<s.p[i]<<' ';std::cout<<"  kazan "<<s.q[1]<<" tuz "<<s.t[1]+1<<"\nPlayer 0: ";for(int i=0;i<9;i++)std::cout<<s.p[i]<<' ';std::cout<<"  kazan "<<s.q[0]<<" tuz "<<s.t[0]+1<<"\nSide: "<<s.side<<'\n';}
void dataset(int games,int offset,int workers,unsigned seed,int every,const std::string&path,Limits lim){
 if(games<1||games>100000||workers<1||workers>64||every<1||every>100)throw std::runtime_error("invalid dataset options");
 std::ofstream out(path);if(!out)throw std::runtime_error("cannot write dataset");
 std::atomic<int> next{0},done{0};std::vector<std::string> batches(games);std::exception_ptr error;std::mutex mx;
 auto worker=[&](){try{for(;;){int g=next.fetch_add(1);if(g>=games)break;int game=offset+g;std::mt19937 rng(seed+unsigned(game)*2654435761u);State s=initial();std::vector<json> rows;int ply=0;
 for(;ply<500&&!terminal(s);ply++){auto ms=legal(s);auto r=search(s,lim);if(ply%every==0)rows.push_back({{"state",pack(s)},{"target",r.score},{"game_id",game},{"heuristic",evaluate(s)},{"depth",r.depth},{"ply",ply},{"seed",seed}});int m=r.move;if(ply<12||rng()%100<15)m=ms[rng()%ms.size()];s=move(s,m);}
 auto t=terminal(s);int outcome0=t?(s.side==0?*t:-*t):0;std::string text;for(auto&row:rows){int side=row["state"]["side"];row["outcome"]=t?json(side==0?outcome0:-outcome0):json(nullptr);row["game_status"]=t?"terminal":"truncated";text+=row.dump();text+='\n';}batches[g]=std::move(text);int n=++done;if(n%10==0){std::lock_guard lock(mx);std::cerr<<"games "<<n<<"/"<<games<<'\n';}}
 }catch(...){std::lock_guard lock(mx);error=std::current_exception();next=games;}};
 std::vector<std::thread> threads;for(int i=0;i<workers;i++)threads.emplace_back(worker);for(auto&t:threads)t.join();if(error)std::rethrow_exception(error);for(auto&b:batches)out<<b;
 std::cerr<<"Saved "<<games<<" games to "<<path<<'\n';
}
int main(int argc,char**argv){try{
 if(argc<2){std::cerr<<"Usage: toguz play|analyze|serve|dataset|perft|bench|transition [options]\n";return 1;}
 std::string cmd=argv[1],file,modelPath,output="dataset.jsonl";int depth=5,ms=0,human=0,games=100,workers=1,every=2,offset=0;unsigned seed=20261028;uint64_t nodes=0;bool tt=true,exact=false;float blend=.5f;
 for(int i=2;i<argc;i++){std::string a=argv[i];auto arg=[&](){if(i+1>=argc)throw std::runtime_error("missing value: "+a);return std::string(argv[++i]);};
 if(a=="--position")file=arg();else if(a=="--depth")depth=std::stoi(arg());else if(a=="--time-ms")ms=std::stoi(arg());else if(a=="--nodes"){auto x=arg();if(x.empty()||x[0]=='-')throw std::runtime_error("negative nodes");nodes=std::stoull(x);}else if(a=="--human")human=std::stoi(arg());else if(a=="--model")modelPath=arg();else if(a=="--blend")blend=std::stof(arg());else if(a=="--games")games=std::stoi(arg());else if(a=="--workers")workers=std::stoi(arg());else if(a=="--sample-every")every=std::stoi(arg());else if(a=="--start-id")offset=std::stoi(arg());else if(a=="--seed")seed=std::stoul(arg());else if(a=="--output")output=arg();else if(a=="--no-tt")tt=false;else if(a=="--exact")exact=true;else throw std::runtime_error("unknown option: "+a);}
 if(depth<1||depth>100||ms<0||human<0||human>1||!std::isfinite(blend)||blend<0||blend>1)throw std::runtime_error("invalid limits");
 if(exact&&(cmd!="analyze"||ms||nodes))throw std::runtime_error("--exact only supports analyze without time or node limits");
 State s=initial();if(!file.empty()){std::ifstream f(file);if(!f)throw std::runtime_error("cannot open position");s=unpack(json::parse(f));}
 std::optional<NeuralModel> model;if(!modelPath.empty())model=NeuralModel::load(modelPath);Limits lim{depth,nodes,ms,tt,model?&*model:nullptr,blend};
 if(cmd=="dataset")dataset(games,offset,workers,seed,every,output,lim);
 else if(cmd=="serve"){std::string line;while(std::getline(std::cin,line)){try{auto j=json::parse(line);State x=unpack(j.at("state"));Limits l=lim;l.depth=j.value("depth",l.depth);if(j.contains("nodes")&&(!j["nodes"].is_number_integer()||j["nodes"].get<double>()<0))throw std::runtime_error("invalid nodes");l.nodes=j.value("nodes",l.nodes);l.ms=j.value("time_ms",l.ms);l.blend=j.value("blend",l.blend);if(!j.value("neural",true))l.model=nullptr;if(!std::isfinite(l.blend)||l.blend<0||l.blend>1)throw std::runtime_error("invalid blend");
 if(j.value("op",std::string("analyze"))=="evaluate")std::cout<<json({{"heuristic",evaluate(x)},{"neural",l.model?json(l.model->score(x)):json(nullptr)},{"blended",neural_evaluate(x,l.model,l.blend)},{"features",features(x)}}).dump()<<std::endl;
 else std::cout<<result(search(x,l)).dump()<<std::endl;
 }catch(const std::exception&e){std::cout<<json({{"error",e.what()}}).dump()<<std::endl;}}}
 else if(cmd=="perft")std::cout<<perft(s,depth)<<'\n';
 else if(cmd=="analyze"){if(exact&&!terminal(s)){auto x=solve_exact(s);std::cout<<json({{"status","proven"},{"outcome",x.outcome},{"move",x.move<0?0:x.move%9+1},{"global_move",x.move},{"states",x.states},{"edges",x.edges},{"time_ms",x.ms}}).dump(2)<<'\n';}else std::cout<<result(search(s,lim)).dump(2)<<'\n';}
 else if(cmd=="transition"){std::string line;while(std::getline(std::cin,line)){try{auto j=json::parse(line);auto before=unpack(j.at("state"));auto next=move(before,j.at("move").get<int>());std::cout<<json({{"state",pack(next)},{"hash",hash(next)}}).dump()<<std::endl;}catch(const std::exception&e){std::cout<<json({{"error",e.what()}}).dump()<<std::endl;}}}
 else if(cmd=="play"){while(!terminal(s)){show(s);int m;if(s.side==human){std::cout<<"Your pit 1-9 (or q, save filename.json): "<<std::flush;std::string x;if(!std::getline(std::cin,x)||x=="q")return 0;if(x.rfind("save ",0)==0){std::ofstream out(x.substr(5));if(!out)std::cout<<"Cannot save position\n";else out<<pack(s).dump(2)<<"\n";continue;}try{m=std::stoi(x)-1+human*9;auto v=legal(s);if(std::find(v.begin(),v.end(),m)==v.end())throw std::runtime_error("illegal");}catch(...){std::cout<<"Invalid move\n";continue;}}else{auto r=search(s,lim);m=r.move;std::cout<<"Engine: "<<m%9+1<<" score "<<r.score<<" depth "<<r.depth<<" time "<<r.ms<<"ms\n";}s=move(s,m);}show(s);int v=*terminal(s);std::cout<<"Result: "<<(v==0?"draw":v>0?"side to move wins":"side to move loses")<<'\n';}
 else if(cmd=="bench"){std::mt19937 rng(20261028);for(int pos=0;pos<4;pos++){s=initial();for(int i=0;i<pos*30&&!terminal(s);i++){auto m=legal(s);s=move(s,m[rng()%m.size()]);}std::cout<<json({{"position",pack(s)},{"result",result(search(s,lim))}}).dump()<<'\n';}}
 else throw std::runtime_error("unknown command");
 }catch(const std::exception&e){std::cerr<<e.what()<<'\n';return 1;}}
