#!/usr/bin/env bash
# Requires MemoWagon dev dependencies, Fast Anything, Node and Rust. No real AI.
set -euo pipefail
D=$(cd "$(dirname "$0")" && pwd)
R=$(git -C "$D" rev-parse --show-toplevel)
W=$(mktemp -d)
echo "Isolated results: $W"
export FAST_ANYTHING_HOME="$W/fa" PYO3_PYTHON
PYO3_PYTHON=$(python -c 'import sys; print(sys.executable)')
mkdir -p "$W/old" "$W/opt" "$W/data"
git -C "$R" archive 0bc299f src pyproject.toml | tar -xf - -C "$W/old"
cp -R "$R/src" "$R/pyproject.toml" "$W/opt/"
cd "$W"
flags=()
if [ "$(uname -s)" = Darwin ]; then flags=(-C link-arg=-undefined -C link-arg=dynamic_lookup); fi
cargo rustc --manifest-path "$D/Cargo.toml" --locked --release --target-dir "$W/target" -- "${flags[@]}"
if [ "$(uname -s)" = Darwin ]; then
    cp target/release/libmemo_trial.dylib memo_trial.so
else
    cp target/release/libmemo_trial.so memo_trial.so
fi
for v in base python rust; do
    if [ "$v" = base ]; then cd "$W/old"; else cd "$W/opt"; fi
    export PYTHONPATH="$PWD/src:$W"
    python "$D/corpus.py" "$W/data" "$v" > "$W/$v-index.jsonl"
    for n in 100 1000 10000 100000; do
        echo "Measuring $v $n"
        key="$W/$v-$n"
        fast-anything resources --no-infer --runs 3 --json -- "$PYO3_PYTHON" \
            "$D/measure.py" "$W/data" "$v" "$n" --log "$key.jsonl" --evidence "$key" > "$key.fa"
    done
done
for v in rust base python; do
    if [ "$v" = base ]; then cd "$W/old"; else cd "$W/opt"; fi
    export PYTHONPATH="$PWD/src:$W"
    fast-anything resources --no-infer --runs 3 --json -- "$PYO3_PYTHON" \
        "$D/anchors.py" "$v" "$W/$v-near.jsonl" > "$W/$v-near.fa"
done
export PYTHONPATH="$W/opt/src:$W"
for v in rust python python rust python rust rust python; do
    python "$D/measure.py" "$W/data" "$v" 100000 --log "$W/$v-compare.jsonl" --evidence "$W/$v-check"
    cmp "$W/$v-check.bin" "$W/base-100000.bin"
    cmp "$W/$v-check.json" "$W/base-100000.json"
done
python "$D/check_equivalence.py" "$W"
