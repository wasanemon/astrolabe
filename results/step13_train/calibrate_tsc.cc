#include <chrono>
#include <cmath>
#include <cstdint>
#include <iostream>
#include <thread>
#include <x86intrin.h>

int main() {
  unsigned int aux = 0;
  auto t0 = std::chrono::steady_clock::now();
  uint64_t c0 = __rdtscp(&aux);
  std::this_thread::sleep_for(std::chrono::milliseconds(500));
  auto t1 = std::chrono::steady_clock::now();
  uint64_t c1 = __rdtscp(&aux);
  double us = std::chrono::duration<double, std::micro>(t1 - t0).count();
  uint64_t mhz = static_cast<uint64_t>(std::llround((c1 - c0) / us));
  std::cout << mhz << std::endl;
  return 0;
}
