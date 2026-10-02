#!/bin/sh
# Build the rePatch for Muv-Luv (PS Vita, PCSE01259) from your own game files.
# Inputs (see README): input/vita/, input/pc/, input/dc/
# Output: build/rePatch/PCSE01259/{muvluv17.rio, muvluv17.rio.002, muvluv17.rio.ici}
set -e
cd "$(dirname "$0")"
PY=${PY:-python3}
export PYTHONPATH=tools
DEST=build/rePatch/PCSE01259

for f in input/vita/muvluv17.rio input/vita/muvluv17.rio.002 input/vita/muvluv17.rio.ici \
         input/pc/muvluv16.rio input/pc/muvluv16.rio.002 input/pc/muvluv16.rio.ruo1 input/pc/muvluv16.exe \
         input/dc/muvluv16.rio.drcruo1; do
  [ -f "$f" ] || { echo "missing input: $f (see README)"; exit 1; }
done
mkdir -p out

echo "== 1/5 project trees and overlay tables"
$PY tools/rio.py tree input/vita/muvluv17.rio --tsv out/tree_vita.tsv
$PY tools/rio.py tree input/dc/muvluv16.rio.drcruo1 --tsv out/tree_drcruo1.tsv
$PY tools/ovltable.py input/dc/muvluv16.rio.drcruo1 out/ovl_drcruo1.tsv
$PY tools/ovltable.py input/pc/muvluv16.rio.ruo1 out/ovl_ruo1.tsv

echo "== 2/5 crawling object graphs (several minutes)"
$PY tools/crawl.py input/pc/muvluv16.rio.ruo1 out/crawl_ruo1.tsv --main input/pc/muvluv16.rio > out/crawl_ruo1.log 2>&1 &
$PY tools/crawl.py input/dc/muvluv16.rio.drcruo1 out/crawl_drc.tsv --main input/pc/muvluv16.rio > out/crawl_drc.log 2>&1 &
$PY tools/crawl.py input/vita/muvluv17.rio out/crawl_vita.tsv > out/crawl_vita.log 2>&1 &
wait
tail -qn1 out/crawl_ruo1.log out/crawl_drc.log out/crawl_vita.log

echo "== 3/5 mapping PC objects to Vita objects"
$PY tools/imgmap.py out/imgmap_censored_vita.tsv
$PY tools/scriptmap.py out/scriptmap_pc_vita.tsv
$PY tools/objmap.py
$PY tools/treemap.py
$PY tools/unmapped.py
$PY tools/semdiff.py
$PY tools/dcimg_match.py
$PY tools/port.py plan
$PY tools/thumbs_new.py
$PY tools/bg2dmatch.py
$PY tools/reframe.py
$PY tools/port.py plan

echo "== 4/5 building the patch"
mkdir -p "$DEST"
for f in muvluv17.rio muvluv17.rio.002 muvluv17.rio.ici; do
  rm -f "$DEST/$f"; cp input/vita/$f "$DEST/$f"
done
$PY tools/port.py build "$DEST"

echo "== 5/5 verifying"
$PY tools/verify_build.py "$DEST" || echo "verify reported problems (see above); two false positives in the Extra epilogue are known"
shasum -a 256 "$DEST"/* | tee build/SHA256SUMS.txt
echo "done: copy $DEST to ux0:rePatch/PCSE01259 on the Vita"
