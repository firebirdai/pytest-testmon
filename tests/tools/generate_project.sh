#!/usr/bin/env bash
# Writes the size-test project: 13,500 files, 4,500 of them test files holding 57,000 tests.
set -euo pipefail
out=$1
printf -v dirs '%02d ' {0..89}
for d in $dirs; do mkdir -p "$out/src/d$d" "$out/tests/d$d"; done
printf '[pytest]\npythonpath = .\ntestpaths = tests\n' > "$out/pytest.ini"
for ((i = 0; i < 8999; i++)); do
  printf -v d '%02d' $((i % 90))
  printf 'def value():\n    return %d\n' "$i" > "$out/src/d$d/m$i.py"
done
for ((i = 0; i < 4500; i++)); do
  printf -v d '%02d' $((i % 90))
  tests=$((i < 3000 ? 13 : 12))
  {
    printf 'from src.d%s.m%d import value\n' "$d" "$i"
    for ((t = 0; t < tests; t++)); do
      printf '\n\ndef test_%d():\n    assert value() == %d\n' "$t" "$i"
    done
  } > "$out/tests/d$d/test_$i.py"
done
