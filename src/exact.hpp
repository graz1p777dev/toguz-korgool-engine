#pragma once
#include "core.hpp"
namespace kg {
struct ExactResult { int outcome=0, move=-1; size_t states=0, edges=0; double ms=0; };
ExactResult solve_exact(const State&);
}
