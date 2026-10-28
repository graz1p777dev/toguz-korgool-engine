#pragma once
#include <array>
#include <vector>
#include <cstdint>
#include <string>
#include <optional>
namespace kg {
struct State { std::array<int,18> p{}; std::array<int,2> q{}; std::array<int,2> t{-1,-1}; int side=0; bool operator==(const State&) const = default; };
State initial(); bool valid(const State&,std::string&); int owner(const State&,int); std::vector<int> legal(const State&); std::optional<int> terminal(const State&); State move(const State&,int); uint64_t hash(const State&); uint64_t perft(const State&,int);
struct NeuralModel;
struct Limits {int depth=6; uint64_t nodes=0; int ms=0; bool tt=true; const NeuralModel* model=nullptr; float blend=0.5f;};
struct Result {int move=-1,score=0,depth=0; uint64_t nodes=0; double ms=0; std::vector<int> pv; std::string status="estimate";};
Result search(const State&, Limits); int evaluate(const State&); int minimax(const State&,int);
}
