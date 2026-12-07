# Testing a release on your PC

GitHub's test servers have no microphone, speakers or screen, so these checks need you and your real PC. Install the release first (the release notes walk you through it step by step). Testing takes about 15 minutes.

How to use this page: do one step at a time. Each step says what to do and what you should see. Tick the box when it works. If something is different, write down the step number and what you saw, then carry on with the next step.

## 1. Open Command Prompt in the ARVEX folder

1. Open **File Explorer** and go to your ARVEX folder (the one with the folders `arvex`, `docs`, `scripts` and `web` inside).
2. Click once in the **address bar** at the top, type `cmd` and press **Enter**.
3. A black Command Prompt window opens, ending with your ARVEX folder and `>`.

Type each command below exactly as shown, then press **Enter**.

## No API key yet? Test the face only

- [ ] Type `scripts\demo.bat` and press **Enter**. After a few seconds the face opens full screen.
- [ ] Watch for 20 seconds. It moves through idle (dim blue, slow waves), listening (bright blue, "Go ahead"), thinking (amber, fast-flowing lines) and speaking (the warm core in the face pulses), 5 seconds each.
- [ ] Press **F**. The face leaves full screen. Press **F** again to go back.
- [ ] Click the black Command Prompt window and press **Ctrl+C**. The demo stops.

The rest of this page needs an API key in `.env`.

## 2. Before you start

- [ ] Type `.venv\Scripts\python -m arvex --version` and press **Enter**. You see `ARVEX 0.0.15` (the version you installed).
- [ ] Type `.venv\Scripts\python -m arvex --check` and press **Enter**. After a short wait you see `[ OK ]` for Claude, the voice, your microphone(s) and speech recognition, and then **All good**. The microphone line says `Microphone "..." picks up sound`. If it says `isn't picking up any sound` instead, follow the steps it prints to switch to a microphone that works.
- [ ] In the same check, a line says `[ OK ] Backup voice bm_george works`. If it says `isn't downloaded` instead, type `.venv\Scripts\python -m arvex --download-voice`, press **Enter**, wait for `The backup voice is ready`, and run the check again.

## 3. Start ARVEX

- [ ] Type `scripts\run.bat` and press **Enter**. After a few seconds the face opens full screen in Edge (or Chrome).
- [ ] If the face shows **Bring ARVEX online**, click once anywhere on it. The message goes away.
- [ ] **Idle:** the face is a dim blue head-and-shoulders outline filled with slowly moving lines, with a soft glow in the middle. Leave it for 10 seconds and watch.

## 4. Talk to ARVEX

Speak in a normal voice, about an arm's length from the microphone.

- [ ] **Wake word:** say **"ARVEX"**. The face turns bright blue and shows "Go ahead" (**listening**). The lines ripple when you speak.
- [ ] Now ask **"what's the time?"** and stop talking. The face turns amber and its lines flow fast (**thinking**).
- [ ] A second later it turns blue again and the warm core in the face pulses while a British male voice tells you the time (**speaking**). The words also appear as subtitles.
- [ ] **All in one go:** say **"ARVEX, tell me a joke"** without a pause. It answers with a joke.
- [ ] **Follow-up:** straight after the joke (within about 6 seconds), say **"another one"** without saying ARVEX. It tells another joke, so it remembered what you were talking about.
- [ ] **Memory:** say **"ARVEX, remember that my favourite colour is blue"**. It confirms it. Press **Ctrl+C** in the Command Prompt window, start again with `scripts\run.bat`, then ask **"ARVEX, what's my favourite colour?"**. It says blue. Then say **"ARVEX, forget that"** and it confirms it has forgotten.
- [ ] **Change face:** say **"ARVEX, change your face"**. It says "Changing my face." and the face looks different. Say **"switch to the hologram face"** and then **"use the Jarvis face"**; each one changes it. Say **"go back to the normal face"** to return.
- [ ] **Jobs:** ask **"ARVEX, what are you working on?"**. It says nothing is running.
- [ ] **Which voice:** ask **"ARVEX, which voice are you using?"**. It names its normal voice. (Your own voice is optional; skip "use my voice" unless you set it up.)
- [ ] **Lists:** say **"ARVEX, add milk and eggs to my shopping list"**, then **"what's on my shopping list?"**. It reads both back. Say **"tick off milk"** and ask again; only eggs is left.
- [ ] **Screen:** say **"ARVEX, what's on my screen?"**. It describes what is showing on your main screen.
- [ ] **Web search:** ask **"ARVEX, what's in the news today?"**. It answers and says where the news came from. Say **"turn off web search"**; it confirms.
- [ ] **Meeting notes:** say **"ARVEX, take notes on testing"**, talk for a few seconds, then say **"stop notes"** (or press **Ctrl+Alt+N**). It confirms each step.
- [ ] **Your own wording:** say **"ARVEX, talk in a lower voice"** or **"make the other screens go away"**. It does it instead of saying it can't.
- [ ] **Hotkey:** open Notepad (press the **Windows** key, type `notepad`, press **Enter**). With Notepad in front, press **Ctrl+Alt+A** together, then ask **"what day is it?"**. ARVEX listens and answers.
- [ ] Click back on the face (or press **Alt+Tab** until you see it).
- [ ] **Click:** click once on the face and ask a question. It answers.
- [ ] **Space:** press the **Space** bar and ask a question. It answers.

## 5. Controls on the face

Click on the face first, so it gets your keys.

- [ ] **Stop talking:** say **"ARVEX, tell me about the moon"**. While it is talking, press **Esc**. It stops.
- [ ] **Type a question:** press **Enter**. A text box appears. Type `what is 2 plus 2` and press **Enter**. It answers out loud.
- [ ] **Fresh start:** press **C**. Then say **"ARVEX, what were we talking about?"**. It says it doesn't know, because the conversation was cleared.
- [ ] **Faces:** press **V**. The face changes to the next design. Press it a few times to see all four.
- [ ] **Full screen:** press **F**. The face leaves full screen. Press **F** again to go back.
- [ ] **Backup voice:** turn off Wi-Fi (click the Wi-Fi icon at the bottom right of the taskbar, then click the **Wi-Fi** button so it turns grey). Click the face, press **Enter**, type `say hello` and press **Enter**. Claude needs the internet, so you hear a short spoken error message in a slightly different British voice instead of silence. Turn Wi-Fi back on the same way.
- [ ] **Quit:** click the Command Prompt window and press **Ctrl+C**. ARVEX says goodbye in the window and stops.

## 6. Privacy

- [ ] Start ARVEX again with `scripts\run.bat`. Talk normally for a minute (to someone else, or read something out loud) **without** saying "ARVEX" and without pressing anything. The face stays idle and ARVEX doesn't answer.
- [ ] Press **Ctrl+C** in the Command Prompt window to stop it.

## Talking over ARVEX, and asking ARVEX about itself

1. Start ARVEX: type `scripts\run.bat` and press **Enter**. Wait for the face to open.
2. Say **"ARVEX, tell me a long story."** While it is talking, say **"What time is it?"**. ARVEX should stop within about half a second and answer the new question.
3. Ask for a story again, and while it talks say just **"Stop."** ARVEX should go quiet and not answer anything.
4. Say **"ARVEX, is this your default face?"** It should say yes, it is its normal face.
5. Say **"ARVEX, switch to the hologram face."** Then ask again: **"ARVEX, is this your default face?"** It should say the hologram face is showing and the normal (contour) face is the default.
6. Say **"ARVEX, what version are you?"** and **"Which microphone are you using?"**. It should answer from its own settings.

## 7. New in 0.0.9

- [ ] **Timer:** say **"ARVEX, set a timer for 1 minute"**. It confirms, the face shows a countdown ring, and after a minute it tells you the time is up.
- [ ] **How it works:** say **"ARVEX, how does the wake word work?"**. It gives a short explanation and names the file. Say **"go deeper"** and it adds the main parts.
- [ ] **Download watch:** say **"ARVEX, tell me when the download finishes"**. Download any small file. ARVEX tells you once it has finished.
- [ ] **Read a file:** ask ARVEX to read and summarise one of your `.txt`, `.md`, `.pdf` or `.docx` files, and name it. It gives a short summary of the file.
- [ ] **Only your voice (if you have enrolled):** ask someone else to say **"ARVEX, what's the time?"** near the microphone. ARVEX should not answer. Then ask it yourself, and it answers. Skip this step if you have not enrolled your voice.
- [ ] **Webcam (optional, only if you set `ARVEX_WEBCAM=true`):** say **"ARVEX, turn the camera on"**, then ask it what you look like. It answers once and keeps no photo. Say **"turn the camera off"** when done.
- [ ] **Command (optional, only if you set `ARVEX_COMMAND_HOME`):** say **"ARVEX, run the tests in ARVEX"**. It reports the result, or says why it did not run.

## 8. New in 0.0.10

- [ ] **Stopwatch:** say **"ARVEX, start a stopwatch"**. The face shows it counting up. Wait a little, then say **"how long has it been?"** and then **"stop the stopwatch"**. It tells you the time each time. The **S** key on the face starts and stops it too.
- [ ] **Dashboard on a screen:** say **"ARVEX, open the dashboard on screen 1"**. The office dashboard opens in a new Chrome window that fills screen 1. Say **"open YouTube on screen 9"** and ARVEX says which screens it sees and opens nothing.
- [ ] **List card:** say **"ARVEX, what's on my shopping list?"**. A card with the list shows beside the face. Say **"hide the list"** and it goes away.
- [ ] **Pin the clock:** say **"ARVEX, pin the clock"** (or press **K**). The clock stays on screen.
- [ ] **Brain switches:** say **"ARVEX, which brains are on?"**. It names the ones that are on (the API and free models; the Max plan is off).
- [ ] **Autopilot:** say **"ARVEX, is the autopilot on?"**. It says no. Say **"run the email check now"**: it checks for buyer messages and saves reply drafts only, never sends. Say **"start the autopilot"**, then **"what's the autopilot doing?"**, then **"stop the autopilot"**. It answers each one.
- [ ] **Office by voice:** say **"ARVEX, how's the office?"**. It gives a short count of tickets and checks. Say **"keep me posted on the office"**, then **"are office updates on?"** (it says on), then **"stop the office updates"**.
- [ ] **Phone (only if your phone is paired):** say **"ARVEX, is my phone connected?"**. On the iPhone app, press **Dashboard**: it shows the PC's battery, CPU and memory and refreshes by itself. Don't press **Stop everything** unless you want to stop all tools.
- [ ] **Siri:** say **"ARVEX, how do I set up Siri?"**. It says the three steps.
- [ ] **Claude Code follow-up (optional, only if you set `ARVEX_PROJECTS`):** after a Claude Code job finishes, ask for another task in the same project. ARVEX reads it back as "Carry on with Claude Code in ...". Say **"start fresh with Claude Code in"** that project, and the next task starts a new conversation.

## 9. New in 0.0.11

Only if your phone is paired and you use the ARVEX Siri Shortcut. First add the two new **If** steps (directions and focus, step 8 in [shortcuts/README.md](../shortcuts/README.md)) to your Shortcut.

- [ ] **Directions:** say **"Hey Siri, ARVEX, navigate home"**. Maps opens with the route home. Then try **"...walking directions to the station"**: Maps picks walking.
- [ ] **Do Not Disturb:** say **"Hey Siri, ARVEX, turn on Do Not Disturb"**. It switches on. Say **"...turn Do Not Disturb off"** and it switches off.
- [ ] **Open an app:** say **"Hey Siri, ARVEX, open Spotify"** (or any app you have). The app opens. ARVEX can't press anything inside it.

## 10. New in 0.0.13

- [ ] **Tickets by voice:** say **"ARVEX, open PRs"**. It gives the count and the oldest. Say **"create a ticket: test ticket"**, listen to the title, and answer **no**. No ticket is created.
- [ ] **HQ JOBS:** say **"show jobs"**. HQ opens on the JOBS tab with the running jobs. Pick one and its log updates.
- [ ] **HQ cards:** open the CARDS tab. EARNINGS, VIDEOS, CALENDAR, REPORTS and ACCOUNTS show real numbers, not example data.
- [ ] **Hand control (optional):** click **Hand** on HQ and allow the camera. Point to move the glowing cursor and pinch to tap a card. Turn Hand off when done.
- [ ] **Shorts styles:** say **"use the top five style"**, then **"write a Short about the five weirdest engines"**. A script with five ranked items is written. Nothing is uploaded.
- [ ] **Upload check:** say **"check my uploads"**. ARVEX says how many of the recent Shorts are fine.
- [ ] **Apify (with an Analytics export saved in `data\earning\apify\`):** say **"how much did Apify make last month?"**. One sentence with the amount. With no export it says "I don't have an Apify export yet; save it to data/earning/apify."

## 11. New in 0.0.14

- [ ] **Throw a window:** with two screens, click a window and say **"ARVEX, throw this to the left"**. The window moves to the next screen that way and ARVEX says "It's on screen 2." With one screen it says "I only see one screen."
- [ ] **Channels:** say **"ARVEX, how are my channels doing?"**. You hear a short round-up per channel; channels not signed in say "not connected yet".
- [ ] **Calendar from the phone (only with the Siri Shortcut and its new Add New Event branch):** say **"Hey Siri, ARVEX, put lunch with Sam in my calendar tomorrow at 1"**. ARVEX reads it back; say **yes** and it appears in the iPhone calendar.
- [ ] **Talking over ARVEX:** ask a question and wait for the answer to start. ARVEX should not cut off its own first words.

## 12. New in 0.0.15

Each check is a few seconds. Skip the ones for hardware you haven't set up (desk, lights, TV, second laptop).

- [ ] **Wake word, hotkey and a question:** say **"ARVEX, what's the time?"**, then press the hotkey and ask **"how fast are you?"**. The first word comes quickly, and the second answer gives the median and worst time to first word.
- [ ] **"Yes start" is a yes:** say **"start keeping a daily log"** and answer **"yes start"**. ARVEX starts the log (not "Very well, no log."). Say **"stop keeping a daily log"** after if you don't want it.
- [ ] **Unclear answer:** ask for something that asks first (for example **"create a ticket: test ticket"**) and answer **"hmm"**. ARVEX asks "Sorry, was that a yes?" once. Say **no**: nothing is filed.
- [ ] **Themes:** say **"blue and green theme"**. The face recolours and ARVEX says "Blue and green theme on." Press **E** for the next theme, then say **"theme off"**.
- [ ] **Face states and brain label:** watch the face go idle, listening, thinking and speaking during a question. After the reply, a small corner label says **Claude**.
- [ ] **TV layout:** say **"TV mode"**. The text grows and a coloured ring shows listening, thinking and speaking. Say **"desk layout"** (or press **D**) to go back.
- [ ] **Window trail:** with two screens, say **"move Chrome to screen 2"**. A short stream of cyan particles crosses the face. Say **"turn window trails off"**, then **"on"**.
- [ ] **Say it your way:** say **"make it quieter"**. ARVEX lowers its volume like "volume down".
- [ ] **Up to date:** say **"are you up to date?"**. You hear "Up to date." or how many updates behind (only in a Git copy).
- [ ] **Offline:** say **"can you work offline?"**. One sentence on which of the brain, hearing and voice are ready on this PC.
- [ ] **Sinhala:** say **"say good morning in Sinhala"**. You hear it in a Sinhala voice; the rest stays in the normal voice.
- [ ] **Air Control (camera on, after the setup in `docs/AIR_CONTROL.md`):** say **"turn air control on"**. ARVEX announces it, then the cursor follows your finger and a pinch clicks. Say **"turn air control off"**: ARVEX says "OK sir, continue."
- [ ] **Desk (with `ARVEX_DESK_URL` set):** say **"desk up"**, then **"stop"** within a few seconds. The desk stops at once.
- [ ] **Lights (with your zones file set):** say **"party mode"**, then **"ARVEX, stop"**. The scene ends.
- [ ] **Game mode:** say **"game mode"**. Every screen but the middle one goes black. Say **"normal screens"** and they come back.
- [ ] **Report a problem:** say **"ARVEX, report a problem"**. ARVEX says "Saved. I'll look at it." and a new folder appears in `data\reports\`.
- [ ] **iPhone app (if paired):** close ARVEX on the PC and open the app. It shows the Start button; press it and the app says "ARVEX is starting…" then connects.

## Reporting a problem

1. Start ARVEX with extra details turned on: type `scripts\run.bat --debug` and press **Enter**.
2. Do the step that went wrong again.
3. In the Command Prompt window, select the last 20 or so lines with your mouse and press **Enter** to copy them. (Or take a screenshot.)
4. Open a [new issue](https://github.com/arvex-arvian/ARVEX/issues/new), add the label `bug`, and write: the version, the step number, what you did, what you expected, and what happened. Paste the lines or the screenshot.

Never paste your `.env` file or your API key anywhere.

## Going back to the previous version

Each release keeps its own download on the [Releases](https://github.com/arvex-arvian/ARVEX/releases) page.

- **If you installed from the zip:** keep the old ARVEX folder until the new version works. To go back, open Command Prompt in the old folder (step 1 above) and run `scripts\run.bat` there. If you changed settings, copy your `.env` file from the new folder to the old one.
- **If you installed with Git:** in Command Prompt in the ARVEX folder, type `git checkout vX.Y.Z` (the version you want, for example `v0.0.1`) and press **Enter**, then type `.venv\Scripts\python -m pip install -r requirements.txt` and press **Enter**.
