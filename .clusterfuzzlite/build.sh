#!/bin/bash -eu
# Build every atheris target in fuzz/. argus_cli and argus_gui are stdlib-only
# single files at the repository root; --paths lets pyinstaller find them.
for fuzzer in "$SRC"/argus-db/fuzz/fuzz_*.py; do
  compile_python_fuzzer "$fuzzer" --paths="$SRC/argus-db" --paths="$SRC/argus-db/fuzz"
done
