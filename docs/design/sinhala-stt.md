# Sinhala speech to text: which free local model? (#68)

Research spike for #289 (ARVEX understands Sinhala). Nothing in `arvex/` changes, and English mode works exactly as before.
The bench is `scripts/sinhala_stt_bench.py`. Everything runs on this PC. No audio or text is sent anywhere.

## Status: the numbers still need a run on Dilshan's PC

The office machines have no NVIDIA GPU and don't download multi-GB models, so **no model has been measured yet**.
The tables below are empty until someone runs the bench on Dilshan's PC (steps below) and pastes in what it prints.
Until then this note makes **no recommendation**. The rule for choosing is already fixed (see "How we choose").
#68 stays open until the tables, the recommendation, the CPU fallback and the `language` answer are filled in.

## Results

### Public set: 50 OpenSLR SLR52 clips (sanity check only)

FLEURS has no Sinhala (`si_lk` isn't one of its configs), so the public set is a fixed sample of 50 clips from
[OpenSLR SLR52](https://www.openslr.org/52/) (CC BY-SA 4.0). Public Sinhala Whisper fine-tunes are often
trained on SLR52, so their scores here may look **better than they really are**. Dilshan's own clips decide.

| model | language | clips | WER % | CER % | s/clip | RTF | peak VRAM MB | peak RAM MB |
|---|---|---|---|---|---|---|---|---|
| large-v3 | si | not measured yet | | | | | | |
| large-v3 | auto | not measured yet | | | | | | |
| large-v3-turbo | si | not measured yet | | | | | | |
| large-v3-turbo | auto | not measured yet | | | | | | |
| Sinhala fine-tune (CT2) | si | not measured yet | | | | | | |
| mms-1b-all (sin) | sin | not measured yet | | | | | | |

### Dilshan's own clips (these decide)

The same models, one row each for `pure`, `mixed`, `commands` and `all`. Mixed and commands are also decoded with `en`.
Not measured yet.

## How we choose

- **Speed bar:** each clip has to decode in **≤ 1.5 s on the GPU** (s/clip), the same bar as the English accent check (#259).
  The CPU-only fallback gets ≤ 3 s per clip. If no model makes that, this note will say plainly that Sinhala on CPU is too slow.
  The bar is per clip, not RTF: Whisper pads every clip to 30 s, so a short command isn't faster in proportion. RTF is in the table for reference.
  If every allowed model ends in an error row, the bench says "No allowed model ran" and exits with 1: that is a broken run, not "too slow".
- **Accuracy:** among the models that meet the bar, the lowest WER over Dilshan's clips (`all`, with `si` or auto) wins.
  If another model is within 1 WER point, the faster one wins. The bench prints this choice at the end of each run.
- **Licence:** MMS (`facebook/mms-1b-all`) is CC-BY-NC 4.0. We measure it for comparison but never recommend it,
  because ARVEX also has paid products. A Sinhala fine-tune can only be recommended if its model card gives a
  permissive licence (MIT or Apache-2.0). Write the model id and licence in the table when you fill it in.
- **Which `language` for mixed speech:** compare the `si`, `auto` and `en` rows for `mixed` and `commands`.
  CER matters most here: with `si`, Whisper often writes "Chrome" in Sinhala script, which counts as errors
  against a reference that keeps English words in Latin letters.
- **Memory budget for #289:** the Sinhala model plus the loaded English `small.en` (int8, under 1 GB) must leave
  **≥ 1.5 GB of VRAM free**. If they don't fit together, #289 swaps models on a language switch instead of keeping both loaded.
  Rough sizes: large-v3 fp16 about 4.5 GB, int8 about 2.9 GB. The bench uses `int8_float16` on the GPU and `int8` on the CPU.
  Peak VRAM is the whole GPU's use minus what was in use before the model started, so anything else that takes GPU
  memory during the run (a game, a browser video) counts as the model's. Close those apps for this column.

## Running the bench

**Disk:** about 3 GB (large-v3) + 1.6 GB (large-v3-turbo) + about 4 GB (MMS), plus torch (several GB) for MMS.

1. Close ARVEX. Its Whisper holds GPU memory and slows the timings; the bench warns if ARVEX is running.
2. Make a separate venv for the bench, so torch and transformers can't replace the locked packages English mode runs on.
   From the repo folder: `py -3.12 -m venv .venv-sinhala-bench`, then `.venv-sinhala-bench\Scripts\python -m pip install -r requirements.txt`,
   and for MMS, the fine-tune and the VRAM column also `-r requirements-sinhala-bench.txt`. Run every command below with
   `.venv-sinhala-bench\Scripts\python` instead of `python`. Never install `requirements-sinhala-bench.txt` into ARVEX's own environment.
   Without it, MMS shows `error: transformers or torch not installed` and VRAM shows `n/a`.
3. Fine-tune: pick a public Whisper model fine-tuned for Sinhala on Hugging Face. Use it only if its model card gives MIT or
   Apache-2.0 **and** it ships `model.safetensors` (skip one that only has `pytorch_model.bin`). Never add `--trust_remote_code`. Convert it once:
   `ct2-transformers-converter --model <hf-id> --output_dir D:\models\whisper-si-ct2 --quantization float16 --copy_files tokenizer.json preprocessor_config.json`
4. First run only, with downloads allowed: `python scripts/sinhala_stt_bench.py --download --ft D:\models\whisper-si-ct2`
5. After that it runs offline (models load from the local cache only):
   `python scripts/sinhala_stt_bench.py --ft D:\models\whisper-si-ct2`, then again with `--device cpu` for the CPU fallback.
6. Run it once on the SLR52 folder and once on Dilshan's folder (`python scripts/sinhala_stt_bench.py <folder>`), and paste both tables above.

Each model runs in a child process of its own. A missing package, a missing CUDA DLL, running out of GPU memory
or a hang (1 h limit) shows up as `error: ...` in that model's row, and the other models still run.
The first clip of each model is a warm-up and isn't timed. s/clip is the mean decode time per clip; RTF is decode time divided by audio length.

## The clips folder

Default: `%LOCALAPPDATA%\ARVEX\sinhala-bench\`, which is outside the repo. Pass another folder as the first argument.
Any folder whose name starts with `sinhala-bench` is also in `.gitignore`, in case someone makes it inside the repo. **Never commit clips.**

```
sinhala-bench\
  pure\01.wav  pure\01.txt
  mixed\01.wav mixed\01.txt
  commands\01.wav commands\01.txt
```

Use one folder for Dilshan's clips and a separate one for SLR52, `%LOCALAPPDATA%\ARVEX\sinhala-bench-slr52\` (its clips
go in an `slr52\` subfolder there), so the `all` row and the recommendation are about one set.

- Each `.wav` needs a `.txt` with the same name, holding exactly what was said (UTF-8).
- Audio must be **16 kHz, mono, 16-bit**. Anything else is skipped with a warning. Convert with
  `ffmpeg -i in.m4a -ac 1 -ar 16000 -sample_fmt s16 out.wav`.
- Before scoring, both sides get the same clean-up: Unicode NFC, ZWJ/ZWNJ removed, punctuation removed,
  Latin letters lowercased, spaces collapsed. That way spelling variants of the same word aren't counted as errors.

### Recording guide for Dilshan (about 20 clips)

Record in the room where you use ARVEX, when nobody else is talking nearby, at your normal voice, about 3 to 8 s each.
Save the recordings straight into a folder that doesn't sync to the cloud (not `Documents` or `Desktop` if OneDrive backs
them up, and not a phone's voice-memo app that syncs):

- **pure** (about 7): everyday Sinhala sentences, for example asking the time or the weather.
- **mixed** (about 7): the way you really talk, for example "Chrome eka open karanna", "meeting eka kiyatada?".
- **commands** (about 6): short commands you would give ARVEX, mixed or pure.

Write each `.txt` with **Sinhala words in Sinhala script and English words (app names, tech words) in Latin letters**,
for example `Chrome එක open කරන්න`. That is how #289 wants ARVEX to see the text.

**Privacy:** these are recordings of your voice. The bench uploads nothing and never prints what it heard. Your
recorder app keeps its own copy, though: after converting to `.wav`, delete the originals (and any copy on your phone
or in its cloud). Then the `sinhala-bench` folder holds the only copy, and deleting it deletes them.

### The SLR52 sample

Download the SLR52 files from openslr.org, then copy 50 clips picked at random with a fixed seed (so the sample is
the same next time) into `slr52\`, each converted with the ffmpeg command above, with its sentence from
`utt_spk_text.tsv` as the `.txt`. SLR52 is CC BY-SA, so these clips also stay out of git.

## Out of scope

Changing `arvex/stt.py` or adding a language setting (#289, #286), cloud speech to text, training our own model,
and a Sinhala wake word, voice or face text.
