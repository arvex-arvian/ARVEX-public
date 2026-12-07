# A free backup brain on your PC (Ollama)

ARVEX's main brain is Claude. A **backup brain** answers when Claude can't: when this month's Claude budget is used up (`ARVEX_CLAUDE_MONTHLY_CAP_USD`), when Claude is down or out of credit, or when there's no Claude key at all. The backup mostly talks. If you let it (see "Let the free brain use a few tools" below), it can also check the weather, use your lists, change its face or voice, go to sleep and look up its own settings. It never reads email, the screen, the camera or memory and never controls the PC; built-in commands still do those.

The free choice is **Ollama** on your PC. Nothing you say leaves the PC. It takes about 15 minutes and 2 GB of disk.

## The quick way: one double-click

Open your ARVEX folder, then the `scripts` folder, and double-click **setup-local-brain.bat**. It shows what your PC can run, installs Ollama, downloads `qwen2.5:3b` and sets `ARVEX_BACKUP_BRAIN=ollama` in `.env`. Restart ARVEX when it says **Done**. If it can't install Ollama, it tells you where to download it; then double-click it again.

Prefer to do it by hand? Follow steps 1 to 3 below.

## 1. Install Ollama

1. Click the **Start** button, type `cmd`, and press **Enter**. A black Command Prompt window opens.
2. Copy this line, paste it into the window (right-click pastes), and press **Enter**:

   ```
   winget install Ollama.Ollama
   ```

3. If Windows asks "Do you want to allow this app to make changes?", click **Yes**.
4. When it says **Successfully installed**, close the window.

If `winget` isn't found, download the installer from [ollama.com/download](https://ollama.com/download) and run it instead.

## 2. Download the model

1. Open a **new** Command Prompt (Start, type `cmd`, **Enter**).
2. Paste this and press **Enter**:

   ```
   ollama pull qwen2.5:3b
   ```

3. Wait until it says **success** (about 2 GB).

`qwen2.5:3b` runs on the CPU, so it works without a graphics card. Its replies come in a second or two.

## 3. Tell ARVEX to use it

1. Open your ARVEX folder, `C:\Users\<you>\ARVEX`, and open the file `.env` with Notepad.
2. Find the line `ARVEX_BACKUP_BRAIN=` and change it to:

   ```
   ARVEX_BACKUP_BRAIN=ollama
   ```

3. Save the file (**Ctrl+S**) and close Notepad.
4. Restart ARVEX.

## 4. Check it works

1. In a Command Prompt, go to the ARVEX folder:

   ```
   cd %USERPROFILE%\ARVEX
   ```

2. Run the self-check:

   ```
   .venv\Scripts\python -m arvex --check
   ```

3. Look for the line **Backup brain (local): Ollama is ready.**

Or just ask: **"ARVEX, is the backup brain ready?"**

## 5. Save money: local brain first (optional)

Once the backup brain works, ARVEX can send easy questions to it first, so Claude is only paid for the hard ones.

The quickest way: say **"ARVEX, use local first"** (or **"stop using local first"**). ARVEX saves it in `.env` and it stays after a restart. Close Notepad first if `.env` is open in it, or saving there later puts the old value back. Choice 3 in setup (`scripts\setup.ps1 -ChooseBrain`) turns it on too. Or by hand:

1. Open the `.env` file in the ARVEX folder with Notepad:

   ```
   notepad %USERPROFILE%\ARVEX\.env
   ```

2. Add this line, save, and restart ARVEX:

   ```
   ARVEX_LOCAL_FIRST=true
   ```

How it decides, with no AI and no wait:

- **Local brain:** short chat and simple questions, for example "tell me a joke" or "what is the capital of France?"
- **Claude:** anything long, with numbers or links, or that needs a tool (other than the few in step 6) or fresh facts (open, email, search, weather, today, my notes...), and reasoning or writing (why, explain, compare, write, fix...).
- If the local brain says it isn't sure, takes longer than 10 seconds (`ARVEX_LOCAL_FIRST_SECONDS`), or stops working, Claude answers instead and you only notice a short wait.

The log shows how many turns each brain answered this run, for example `Turns this run: local brain 12, Claude 5`.

## 6. Let the free brain use a few tools (optional)

Off by default. Say **"ARVEX, let the free brain use tools"** (or add `ARVEX_LOCAL_TOOLS=true` to `.env`). Say **"ARVEX, keep tools with Claude"** to turn it off again. The spoken choice is remembered after a restart and wins over the `.env` line.

What the free brain on this PC can then do, with no Claude credit:

| Tool | For example |
| --- | --- |
| Weather | "what's the weather?", "weather in Paris" |
| Lists | "add eggs to the shopping list", "show my to-do list", "tick off milk" |
| Face | "change your face to the hologram" |
| Voice | "use the heavy voice" |
| Sleep | "go to sleep" |
| About ARVEX | "what's new in your changelog?" |

How it stays safe:

- Only these six tools, all harmless and easy to undo. Email, screen, camera, memory, contacts and PC control always stay with Claude. An online free brain (Groq and the like) never gets tools.
- Every call is checked before anything runs: the right tool name, the right settings, nothing extra. A call that is nearly right (in a code block, with single quotes or a stray comma) is tidied once. A wrong call goes back to the model once; if it's still wrong, nothing runs. With local first on, Claude answers instead; as the backup, ARVEX says "I can't do that right now. My built-in commands still work."
- At most two tools per request. After the weather has been read, a second action asks you first.
- With local first on, a short request about the weather, a list, the face, the voice or sleep may go to the free brain. Anything else that needs a tool still goes to Claude.
- When the internet is down, the weather can't be checked by either brain: ARVEX says it can't reach the weather. Lists, face, voice and sleep still work offline.

## Keep it ready, or free its memory

Ollama normally lets go of the model 5 minutes after the last question, and loading it again takes a few seconds on a laptop. ARVEX asks Ollama to keep it for 60 minutes after each use instead, and loads it at start-up when local first is on.

- Say **"free the GPU"** (or "unload the local brain") when you need the memory for something else, like a game or Docker. It loads again by itself the next time it's needed.
- Say **"load the local brain"** to get it ready before you need it.
- To change the 60 minutes, add a line like `ARVEX_LOCAL_KEEP_ALIVE=2h` to `.env` (or `-1` to keep it loaded all the time).

## Manage models by voice

Once Ollama is installed, you can add, update and remove its models without opening a Command Prompt. ARVEX answers these itself, with no call to Claude.

| Say | What happens |
| --- | --- |
| **"which local models do you have?"** | Each model with its size, and which one is the backup brain |
| **"download qwen 2.5 7b"** | ARVEX says the size, checks there's room for it plus 2 GB to spare, and downloads it in the background. You can keep talking; it says one line when it's done or why it failed |
| **"update the local brain"** | Fetches the newest copy of the backup brain's model (`ARVEX_BACKUP_BRAIN_MODEL`) and says whether it changed |
| **"remove qwen 2.5 7b"** | Asks "Remove qwen 2.5 7b? Say yes to confirm." and deletes it only after a yes. It never removes the backup brain's model |

- **Only these models can be downloaded by voice:** `qwen2.5:3b` (about 1.9 GB), `qwen2.5:7b` (about 4.7 GB) and `llama3.2:3b` (about 2.0 GB). For any other model, use `ollama pull` as in step 2.
- **Licences:** Qwen2.5 7B is Apache-2.0; Qwen2.5 3B uses the Qwen Research licence and Llama 3.2 the Llama 3.2 Community License. Both are fine for your own personal use; see the model cards on [ollama.com/library](https://ollama.com/library).
- **One download at a time.** Asking again while one runs tells you how far it has got. If ARVEX closes mid-download, Ollama carries on from where it stopped the next time.
- **With voice lock on,** only your voice can download, update or remove a model.
- **Where the models live:** ARVEX checks free space on the drive of `%USERPROFILE%\.ollama\models`, or of `OLLAMA_MODELS` if that is set for ARVEX too. If you moved Ollama's models to another drive, set `OLLAMA_MODELS` as a Windows user variable (not only in the Ollama app), so ARVEX checks the right drive. Ollama itself stops with "no space left" if the disk fills anyway, and ARVEX says so.
- ARVEX talks only to Ollama on this PC (`127.0.0.1:11434`) through Ollama's own API, never through a shell command. Ollama then downloads from its own library, the same as typing `ollama pull`.
- If Ollama isn't installed or running, every one of these says so in one sentence: install it (step 1) or open it from the Start menu.

## Other choices

| Setting | Use it for |
| --- | --- |
| `ARVEX_BACKUP_BRAIN=ollama` | Ollama on this PC (default model `qwen2.5:3b`) |
| `ARVEX_BACKUP_BRAIN=lmstudio` | [LM Studio](https://lmstudio.ai) on this PC, with its server started in the Developer tab |
| `ARVEX_BACKUP_BRAIN=llamacpp` | `llama-server` from llama.cpp on this PC |
| `ARVEX_BACKUP_BRAIN_MODEL=` | Another model name, for example `qwen2.5:7b` (needs about 5 GB of free memory) |
| `ARVEX_BACKUP_BRAIN_URL=` plus `ARVEX_BACKUP_BRAIN_KEY=` | An online OpenAI-style service instead, such as a free tier. It gets only your question, never earlier turns, memory or notes, unless you set `ARVEX_PRIVATE_TO_FREE_CLOUD=true` |

Which model is best on your PC? [Local models: how we pick one](design/local-models.md) has the bench, its rule and the results.

## If something goes wrong

| ARVEX says | What to do |
| --- | --- |
| "Ollama isn't running on this PC" | Click **Start**, type `Ollama`, and open it. It then runs in the tray by the clock |
| "Ollama doesn't have the model qwen2.5:3b" | Do step 2 again |
| "There's no backup brain set up" | Do step 3 again and restart ARVEX |
| Replies are slow | Close other big programs, or keep the 3b model rather than 7b |
| "Ollama couldn't load qwen2.5:3b" or "free the GPU" did nothing | Ollama is busy or out of memory. Say **"free the GPU"**, close big programs (games, Docker, many Chrome tabs), then **"load the local brain"** |
| "ARVEX_LOCAL_FIRST is on but there's no local backup brain" (in `--check`) | Local first only works with a brain on this PC. Set `ARVEX_BACKUP_BRAIN=ollama` (step 3), or remove `ARVEX_LOCAL_FIRST=true` |
| "I can't reach Claude or my backup brain just now" | The internet is down and Ollama isn't running. Open Ollama from the Start menu; built-in commands (timers, volume, apps) still work meanwhile |
| The local brain never answers, Claude always does | "Turn off free models" may be on: say **"use free models"**. Short, simple questions go local; anything with a tool, numbers, today's news or "why/explain" goes to Claude by design |
| It forgets what we said a few turns ago | Small models have a small memory. ARVEX sends the newest turns that fit (`ARVEX_LOCAL_CONTEXT`, 2048 tokens). If you raised `num_ctx` in Ollama, raise this to match |
| The first local answer after a while is slow | The model was unloaded. ARVEX keeps it for 60 minutes after each use; set `ARVEX_LOCAL_KEEP_ALIVE=2h` (or `-1` for always) in `.env` |
| `winget` isn't found when running `setup-local-brain.bat` | Download Ollama from [ollama.com/download](https://ollama.com/download), install it, and double-click the script again |
| Not sure your PC is big enough | Say **"what can this PC run?"**, or run `.venv\Scripts\python -m arvex --hardware` in the ARVEX folder |

Still stuck? Look in `logs\arvex.log` for lines starting `Local brain:`, `Local first:`, `Local tools:` or `The backup brain failed`. They say what went wrong, never what you said.

## Training set for ARVEX's own model (#37)

The persona fine-tune (#178) learns from your own past chats. To build its examples, with the daily log switched on ("turn on the daily log"):

```bat
.venv\Scripts\python -m arvex.training_set --dry-run
.venv\Scripts\python -m arvex.training_set
```

The first line only counts; the second writes `data\training\arvex-persona-train.jsonl` and `arvex-persona-eval.jsonl` (one chat in ten, to check the trained model on chats it never saw). Each turn is cleaned again: passwords, tokens and emails are masked, and anything that still looks secret is left out, as are turns that used a tool, ARVEX's own fallback lines, very short or long turns and repeats. The files stay on this PC: nothing is uploaded and nothing calls Claude. Keep it that way: they hold your own chats, so never upload them to a hosted fine-tune service.

Forgetting covers these files too. "Forget Monday", "delete the whole log" and the daily log's keep-days limit delete them whenever they hold a chat from a day being forgotten; run the command again to rebuild them from what is left. To delete them by hand, delete the `data\training` folder.

One limit: when you cut ARVEX off, the log keeps only the part of the reply you heard, and doesn't mark it, so a cut-off reply can end up as an example. Look through the train file before a fine-tune.
