#pragma once
#include "core.hpp"
namespace kg {
std::array<float,56> features(const State& s);
struct NeuralModel {
 std::array<float,64*56> w1{};std::array<float,64> b1{};
 std::array<float,32*64> w2{};std::array<float,32> b2{};
 std::array<float,32> w3{};float b3=0;
 static NeuralModel load(const std::string& path);
 float score(const State&) const;
};
int neural_evaluate(const State&,const NeuralModel*,float blend);
}
