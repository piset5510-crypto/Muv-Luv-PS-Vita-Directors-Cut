# Muv-Luv PS Vita Director's Cut

Builds a [rePatch](https://github.com/dots-tb/rePatch-reDux0) for the PS Vita release of
**Muv-Luv** (PCSE01259, USA) that brings over the PC **Director's Cut** content:

- the restored scenes in Extra and Unlimited, with their CGs and voices
- the uncensored versions of CGs that were edited for the Vita, including the CG gallery copies

The patch is built on your own computer from your own copies of the games. **This repository
contains no game data**, and the built patch must not be shared: it is a modified copy of the
game's archives.

Tested on a PS Vita (HENkaku/Ensō + rePatch) and in Vita3K. All restored days that were tested
play with images and voices, and saves and the CG gallery work.

## What you need

**Games (legally owned):**

| Input | Where it comes from | Files |
|---|---|---|
| `input/vita/` | Your decrypted dump of Muv-Luv PCSE01259 (USA), app data | `muvluv17.rio`, `muvluv17.rio.002`, `muvluv17.rio.ici` |
| `input/pc/` | Steam *Muv-Luv* (app 802880) install folder | `muvluv16.rio`, `muvluv16.rio.002`, `muvluv16.rio.ruo1`, `muvluv16.exe` |
| `input/dc/` | The official 18+ Director's Cut patch for the PC version, extracted with [innoextract](https://constexpr.org/innoextract/) (`innoextract MuvLuv_DirectorsCut.exe`, then use the `app/` folder) | `muvluv16.rio.drcruo1` |

The Vita files must be decrypted (for example copied with VitaShell's *Open decrypted* on
`ux0:app/PCSE01259`). The patch was developed against the files below; other versions will
probably not work:

```
65a0a439603e1d3d135130056e209b9ad1bb5fa19571554a614877d461a8a6dc  input/vita/muvluv17.rio
d508d84f2ede181f9da8e2b06f337158a5b954baf3b83ab9cee3f43973cc73ee  input/vita/muvluv17.rio.002
50bd7b7d3dd8dc8e26c3b43d4eca7aaf0029c0d6de6132c1fb2ad34578280e01  input/vita/muvluv17.rio.ici
6773590d06b0fd38b98b319003aff3b9da14fa159dda1ee0d8a871070217ad4e  input/pc/muvluv16.rio
bf2cc141b6c486e57b649859ed6e793651abd40f3fa2bc75c6dc917100e929e7  input/pc/muvluv16.rio.002
c5e9e7f16daf81587776e947ef456355f6191a4be25a6c6556d07d16aee182cf  input/pc/muvluv16.rio.ruo1
8c6c42e2e853f75b7b28944d99d0e86fe42dfe7344ee916de6683dae491123fb  input/pc/muvluv16.exe
ccf106725e72a9f6b77f1f4ff2a3958eb49aec2b3fcc38608cdb1f80da6f8798  input/dc/muvluv16.rio.drcruo1
fb6486ff044218039bd812ec6dafdfbdcfc81fcf803c2fe2ba9d20d7fed34ef6  MuvLuv_DirectorsCut.exe (installer)
```

Check yours with `shasum -a 256 input/*/*`.

**Software:**

- Python 3.10+ with `pip install -r requirements.txt` (numpy, Pillow, OpenCV)
- `ffmpeg` (resamples the restored voices)
- `libvorbis` (re-encodes the voices; macOS: `brew install libvorbis ffmpeg`)
- `git` (used for fast byte diffs)
- About 10 GB of free disk space. A full build takes 30–60 minutes.

Developed on macOS. Linux should work. On Windows, use WSL.

## Building

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
# put the game files into input/vita, input/pc, input/dc as above
PY=.venv/bin/python ./build.sh
```

The result is in `build/rePatch/PCSE01259/`, with checksums in `build/SHA256SUMS.txt`. A clean
build from the inputs listed above produced:

```
1b74f83ea7aa0d5bc72bf4356bed9eff36c9c3aeeb4a79ca0248d53ee6b1e39d  muvluv17.rio
d1e42a639c925720b44423a969696a6c4f1e59912f900aa7e57dc1d3046bd843  muvluv17.rio.002
574d711a034b117400e7d18b573eb0d23236b7b430b4d384688d9ffb1d54175b  muvluv17.rio.ici
```

If yours differ, check that your inputs match and that the verify step passes. The last
step (`tools/verify_build.py`) checks every object the patch writes: encryption checksums,
that every converted voice decodes, and that every reference points at a real object. Two
false positives in the Extra epilogue script are known and harmless.

## Installing on the Vita

1. Install the rePatch plugin (it goes in the `*KERNEL` section of your taiHEN `config.txt`) and
   reboot.
2. Copy the three files in `build/rePatch/PCSE01259/` to `ux0:rePatch/PCSE01259/` (about 2.3 GB).
3. Start the game normally.

To check that the patch is working, play into **Extra 10/24 (Wed)**. The scene where Takeru
walks in on Meiya shows the uncensored CG.

## Saves

- Saves made before a restored day, and all saves made on the patched game, work normally.
- A save made **in the middle of** a restored day on the unpatched game resumes in the
  original version of that day. `tools/saveedit.py` can move such a save onto the restored
  script. It needs the `out/` folder from your build and a decrypted copy of the save folder
  (VitaShell *Open decrypted* on `ux0:user/00/savedata/PCSE01259`):

  ```sh
  # slot 6 -> new slot 44, keep the position (e.g. a save at a choice menu)
  PYTHONPATH=tools .venv/bin/python tools/saveedit.py 6 44 --savedir path/to/AGESUUC
  ```

  Copy the new `VMR000nn.UUC` back with VitaShell's *Open decrypted*. Back up your saves first.

## Restored content

| Route | Day | Content |
|---|---|---|
| Extra | 10/24 | Meiya changing scene, uncensored |
| Extra | 11/16, 11/17, 11/19 | Ayamine, Sakaki and Tama scenes |
| Extra | 12/19 | Marimo scene (choose *Embrace Marimo-chan*) |
| Extra | Epilogue | Sumika and Meiya scenes |
| Unlimited | 12/24 | Restored scene |
| CG gallery | | Uncensored copies |

## Known limitations

- The mosaic in some restored CGs is part of the PC Director's Cut art itself.
- The restored days use the Steam English script, not the Vita's revised lines.
- A few ending-title label images use a PC-only image format that isn't converted yet. One of
  them can appear in the Unlimited Epilogue.
- In **Vita3K**, the ending credits smear (a known emulator bug,
  [Vita3K/compatibility#695](https://github.com/Vita3K/compatibility/issues/695)). They are
  fine on hardware.

## How it works

- Both versions use the rUGP engine's archive format (`.rio` "oceans" of serialized objects).
  The tools crawl both object graphs and map PC objects to their Vita equivalents. They do this
  by aligning script reference sequences, the project tree, and image thumbnails.
- The Director's Cut scripts and assets that have no Vita equivalent are transplanted, with
  every object reference translated.
- Images are converted to the Vita's palette format.
- Voices are re-encoded from the PC `oor` Vorbis variant to the Vita's (48 kHz, length header,
  page granules).
- New data is appended to `muvluv17.rio.002`, and the `.ici` install table is updated.

Main entry points: `build.sh`, `tools/port.py` (plan and build), `tools/crawl.py`,
`tools/r6ti.py` (image codec), `tools/oorcodec.py` (sound codec), `tools/rugp_crypt.py`,
`tools/saveedit.py`.

## Acknowledgements

Format knowledge builds on earlier reverse-engineering work:
[osmium76/rugptools](https://github.com/osmium76/rugptools) (archive and Cr6Ti image readers),
[regomne/chinesize](https://github.com/regomne/chinesize) (`alterdec`, `rugpExPic`) and
[tsudoko/deoptimizeobs](https://github.com/tsudoko/deoptimizeobs) (the `oor` sound container).

Muv-Luv is © âge / aNCHOR. This project is not affiliated with them.
