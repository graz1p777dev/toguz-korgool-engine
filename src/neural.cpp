#include "neural.hpp"
#include "json.hpp"
#include <fstream>
#include <cmath>
#include <algorithm>
#include <stdexcept>
namespace kg {
std::array<float,56> features(const State&s){std::array<float,56>x{};int j=0;for(int a:{s.side,1-s.side})for(int i=0;i<9;i++){float v=s.p[a*9+i]/162.f;x[j++]=v;x[j++]=std::sqrt(v);}x[36]=s.q[s.side]/162.f;x[37]=s.q[1-s.side]/162.f;x[38+s.t[s.side]+1]=1.f;x[47+s.t[1-s.side]+1]=1.f;return x;}
NeuralModel NeuralModel::load(const std::string&path){std::ifstream f(path);if(!f)throw std::runtime_error("cannot open neural model");auto j=nlohmann::json::parse(f);if(j.at("format")!="toguz-mlp-v1"||j.at("features")!="canonical-56-v1"||j.at("output_scale")!=1000)throw std::runtime_error("unsupported neural model format");if(j.at("layers").size()!=3)throw std::runtime_error("model must have three layers");NeuralModel m;auto read=[&](int layer,int ni,int no,float*w,float*b){auto& l=j.at("layers").at(layer);if(l.at("in")!=ni||l.at("out")!=no)throw std::runtime_error("invalid declared layer dimensions");auto&ws=l.at("weights");auto&bs=l.at("bias");if(ws.size()!=size_t(no)||bs.size()!=size_t(no))throw std::runtime_error("invalid model shape");for(int o=0;o<no;o++){if(ws.at(o).size()!=size_t(ni))throw std::runtime_error("invalid weight shape");b[o]=bs.at(o).get<float>();if(!std::isfinite(b[o])||std::abs(b[o])>1000)throw std::runtime_error("invalid bias");for(int i=0;i<ni;i++){w[o*ni+i]=ws.at(o).at(i).get<float>();if(!std::isfinite(w[o*ni+i])||std::abs(w[o*ni+i])>1000)throw std::runtime_error("invalid weight");}}};read(0,56,64,m.w1.data(),m.b1.data());read(1,64,32,m.w2.data(),m.b2.data());read(2,32,1,m.w3.data(),&m.b3);auto t1=m.w1;auto t2=m.w2;for(int o=0;o<64;o++)for(int i=0;i<56;i++)m.w1[i*64+o]=t1[o*56+i];for(int o=0;o<32;o++)for(int i=0;i<64;i++)m.w2[i*32+o]=t2[o*64+i];return m;}
float NeuralModel::score(const State&s)const{auto x=features(s);auto a=b1;auto b=b2;for(int i=0;i<56;i++){const float*w=&w1[i*64];float v=x[i];for(int o=0;o<64;o++)a[o]+=w[o]*v;}for(auto&v:a)v=std::max(0.f,v);for(int i=0;i<64;i++){const float*w=&w2[i*32];float v=a[i];for(int o=0;o<32;o++)b[o]+=w[o]*v;}float v=b3;for(int i=0;i<32;i++)v+=w3[i]*std::max(0.f,b[i]);return v*1000.f;}

int neural_evaluate(const State&s,const NeuralModel*m,float blend){int h=evaluate(s);if(!m||blend==0)return h;double v=(1.0-blend)*h+blend*m->score(s);return int(std::lround(std::clamp(v,-30000.0,30000.0)));}
}
