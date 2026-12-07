# Phone calls over Bluetooth on Windows (option B): feasibility

Research note for #1363, part of #1341. Docs only: no code, nothing paired, dialled or recorded. Sources were read on 6 Nov 2026. Links marked *(not re-read)* could not be opened from the office this run: those points come from earlier reading, so treat them, and the links themselves, as unchecked.

**Verdict: Not feasible.** Windows can carry a phone call over Bluetooth and an app can dial it, but no Windows API lets an app read the far side's audio or play its own audio into the call. That is the part B needs, so A (speakerphone) stays the path.

## Findings

| Question | Answer | Source |
| --- | --- | --- |
| Windows as a hands-free unit (HFP) to a phone | Yes. Windows 11 has HFP 1.7.2 built in. Windows 10 desktop has HFP 1.6 with wideband speech from 1703. The call API's `PhoneCallAudioDevice` says the phone is reached "via Bluetooth Hands-Free Profile". Choosing PC or phone for the call audio needs build 20348 or later, so in practice Windows 11. | [Profile support](https://learn.microsoft.com/en-us/windows-hardware/drivers/bluetooth/general-bluetooth-support-in-windows), [Bluetooth features by release](https://learn.microsoft.com/en-us/windows-hardware/design/component-guidelines/bluetooth), [PhoneCallAudioDevice](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.calls.phonecallaudiodevice) |
| Can an app **dial a number**? | Partly. `PhoneLine.Dial(number, name)` exists, and Windows 10 desktop has supported the call APIs since 1703. But the caller must be in the foreground, and the app needs package identity with the `phoneCall` capability. Linking the Bluetooth phone needs `phoneLineTransportManagement`, a **restricted** capability (fine for a sideloaded package, but not normally approved for the Store). A plain `python.exe` has no package identity, so ARVEX would need a signed MSIX helper and the PyWinRT bindings, which are a new dependency. | [PhoneLine.Dial](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.calls.phoneline.dial), [PhoneLineTransportDevice](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.calls.phonelinetransportdevice), [Capabilities](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/app-capability-declarations) |
| Can an app **read the far side** and **speak into the call**? | No API for it. `PhoneCall` offers mute, hold, DTMF and "audio on the PC or on the phone" (`ChangeAudioDevice`), but no audio stream. With audio on the PC, Windows plays the far side on the speakers and sends the PC mic to the phone. An app *might* hear the far side by WASAPI loopback of the speakers (untested). Speaking into the call means sound reaching the mic. Doing that without the room needs a virtual audio driver (out of plan). Doing it through the room is option A again, and the call's echo cancelling may delete ARVEX's own voice. | [PhoneCall](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.calls.phonecall), [TransportDeviceAudioRoutingStatus](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.calls.transportdeviceaudioroutingstatus), [Loopback recording](https://learn.microsoft.com/en-us/windows/win32/coreaudio/loopback-recording) |
| Phone Link | Phone Link places and answers calls from the paired phone over Bluetooth, with the audio on the PC. It is Microsoft's own app and has **no public API** for other apps. Using it would mean UI automation, which the ticket rules out. It also likely holds the phone's call link itself, so a second app may conflict with it (unchecked, not in the docs). | [Phone Link requirements](https://support.microsoft.com/en-us/topic/phone-link-requirements-and-setup-cd2a1ee7-75a7-66a6-9d4e-b48d8c3b40c9) *(not re-read)* |
| iPhone versus Android | **iPhone: same answer, Not feasible.** An iPhone is a normal HFP audio gateway (like in a car), so Windows can dial it and carry its calls. Phone Link for iPhone does calls over Bluetooth only and needs Windows 11. The audio limit above is on the Windows side, so it is the same for both phones. Android gets more in Phone Link (the Link to Windows app), but no extra call-audio access. | [iPhone Bluetooth profiles](https://support.apple.com/en-us/103194) *(not re-read)*, [Phone Link requirements](https://support.microsoft.com/en-us/topic/phone-link-requirements-and-setup-cd2a1ee7-75a7-66a6-9d4e-b48d8c3b40c9) *(not re-read)* |

## Out of plan (not free, or needs drivers, hardware or admin)

- **Virtual audio cable driver** (third-party, admin install) to feed TTS into the call. This is the only route to real call audio. **Out of plan.**
- **Signed MSIX helper:** trusting a self-signed certificate needs admin. A paid code-signing certificate avoids that but costs money. **Out of plan.**
- **Bluetooth adapter**, if Dilshan's PC has none. It is extra hardware. **Out of plan.**
- Paid telephony (Twilio and others) is already ruled out by #1341.

## Ask Dilshan (only if B is ever reopened)

These hands-on tests would settle what the docs can't. Nobody runs them until Dilshan asks.

1. Settings, then Bluetooth & devices: does the PC have Bluetooth, and which Windows 11 version is it (`winver`)?
2. Call his own number through Phone Link with the audio on the PC, while a loopback recorder runs. Does it capture the far side?
3. During that call, play a clip through the speakers. Can the other side hear it, or does echo cancelling remove it?

Even if both tests pass, B is option A with Phone Link in place of the phone's speaker. It does not get past the echo problem. If B is reopened, it would sit behind the same `arvex/calls/bridge.py` interface as A (step 8 in [phone-calls.md](phone-calls.md)), so nothing else changes.
