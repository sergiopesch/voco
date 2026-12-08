#!/usr/bin/env bash
# TEST ONLY: build transcribe.cpp, the candidates' runtime, at the commit the
# benchmark ran, with the CPU features VOCO ships: AVX2, FMA and F16C, no AVX-512,
# no host tuning.
#   build-transcribe-cpp.sh DIR     -> DIR/src/transcribe.cpp and DIR/build/avx2
set -euo pipefail
root=${1:?give the folder to build in}
commit=fcdf11ce393741db1bf7a84c9d3b6d74c6684866
mkdir -p "$root/src" "$root/build"
if [[ ! -d $root/src/transcribe.cpp/.git ]]; then
  git clone https://github.com/handy-computer/transcribe.cpp.git "$root/src/transcribe.cpp"
fi
git -C "$root/src/transcribe.cpp" checkout --quiet "$commit"
git -C "$root/src/transcribe.cpp" submodule update --init --recursive
podman run --rm --network=none -v "$root":/w -w /w/src/transcribe.cpp localhost/voco-engine-bench:1 bash -c '
  cmake -S . -B /w/build/avx2 -DCMAKE_BUILD_TYPE=Release -DTRANSCRIBE_BUILD_SHARED=ON -DTRANSCRIBE_BUILD_TESTS=OFF \
    -DGGML_NATIVE=OFF -DGGML_SSE42=ON -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON -DGGML_BMI2=OFF \
    -DGGML_AVX512=OFF -DGGML_AVX512_VBMI=OFF -DGGML_AVX512_VNNI=OFF -DGGML_AVX512_BF16=OFF -DGGML_AVX_VNNI=OFF \
    > /w/build/cmake-avx2.log 2>&1 && cmake --build /w/build/avx2 -j 8 > /w/build/make-avx2.log 2>&1'
ls -l "$root/build/avx2/src/libtranscribe.so"
