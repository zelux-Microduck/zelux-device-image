#!/usr/bin/env bash
# Run on a Linux build host with Rust, cargo-zigbuild and Zig installed.
# Input is an exported independent robotd source tree, never a robot's live tree.
set -euo pipefail
source_root=${1:?usage: build-robotd-binaries.sh source-root target-dir}
target_dir=${2:?usage: build-robotd-binaries.sh source-root target-dir}
mkdir -p "$target_dir"
target_dir="$(cd "$target_dir" && pwd -P)"
cd "$source_root"
test -s zelux-audio-client/Cargo.toml && test -s pet-detect/models/pet_detect.onnx || {
    echo "The build source must include the audio socket client and pet classifier" >&2
    exit 1
}
export CARGO_TARGET_DIR="$target_dir"
export CARGO_PROFILE_RELEASE_DEBUG=0
export CARGO_PROFILE_RELEASE_LTO=false
export CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16
export CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-2}
cargo board --locked -p robotd -p robotctl -p sounds -p pet-detect --bins
cargo board --locked -p duck-control --example policy-preflight
for binary in robotd robotctl sounds pet-detect examples/policy-preflight; do
    LC_ALL=C readelf -h "$target_dir/aarch64-unknown-linux-gnu/release/$binary" | grep -E 'Machine: +AArch64'
done
