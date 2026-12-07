# Muscle and blink switch for ARVEX (#1933): research and prototype

Dilshan, 22 Nov: "Can we do this", from a reel of a muscle-signal switch. **Research only: nothing is bought until
Dilshan says yes.**

## What it would do

A hands-free switch: a jaw clench or forearm flex (EMG), or a deliberate blink (the same sensor on the forehead, EOG),
read by a small sensor board on an ESP32, toggles the lights, wakes ARVEX, or (with a double clench) moves the desk.

## How it fits

| Piece | Where | State |
| --- | --- | --- |
| Sensor and filtering | a BioAmp-style EMG board on an ESP32: band-pass, rectify, envelope on the board | not bought |
| Link to ARVEX | the ESP32 sends the envelope (0..1, about 100 a second) in signed UDP packets to ARVEX on the home network: local only, never the internet. `arvex/emg_wire.py` (packets: HMAC with a shared key, a boot counter the board keeps in NVS + sequence against replays, saved on the PC so they hold across restarts, sensor address only) and `arvex/emg_listener.py` (binds one home or loopback address, off unless `ARVEX_EMG_SWITCH=on`) | **PC side built and tested** (#2191) with a fake board, `scripts/emg_switch_try.py`; the firmware comes with the hardware |
| Gestures | `arvex/emg_switch.py`: per-person calibration, clench = above "on" for 0.15-2 s and ended only by 0.08 s under "off" (one dropped sample doesn't split it), double = the second clench starts within 0.6 s of the first one's end, a rest after each gesture, ignored while ARVEX speaks or after a gap in the stream | **built and tested** with made-up streams |
| What a gesture does | single: lights toggle or wake ARVEX; double: a desk preset; "stop" always works | Dilshan picks, later |

## Safety

- Same rules as the desk (#1664): a desk move needs a **double** clench, never one noisy spike; "stop" and the kill
  switch always work; the desk's own gates apply.
- Electrodes on skin: the sensor board must be battery-powered or on a USB isolator while the PC is on mains, so no
  mains fault can reach the body. This is a must before anyone wears it.
- Only the paired board counts: the listener (built with the hardware) accepts samples signed with a shared key
  (HMAC) from that board, listens on the home LAN interface only (never `0.0.0.0` on a public network profile) and
  caps the sample rate, so another device on the Wi-Fi can't fake a double clench and move the desk.
- Nothing leaves the PC; no recording of the signal is kept.

## Parts (ESTIMATE, nothing ordered)

About US$25-60 in all: an EMG sensor board, gel electrodes and leads, an ESP32 (one may be spare from the desk box),
and a USB isolator or a battery pack. Prices change; check before ordering, **only after Dilshan's yes**.

## Next

1. Dilshan says yes or no to the parts.
2. With the parts: ESP32 firmware sending the envelope, calibration by voice ("ARVEX, calibrate my clench"), and a
   live test with the lights first, the desk last.
