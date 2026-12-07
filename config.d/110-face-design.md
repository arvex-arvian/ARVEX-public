## Change the face design

ARVEX has more than one look for its face. `contour` is the default.

The easiest way is to ask ARVEX. Say the wake word, then one of these:

- "Change your face" or "Next face": shows the next design.
- "Switch to hologram", "Use the Jarvis face", "Show the lifelike face" or "Go back to your normal face": shows that design.

ARVEX says which face it is using. The choice stays until ARVEX restarts.

You can also click the ARVEX page and press **V**. Each press shows the next design. Reload the page and the one you picked stays.

To make one the default every time ARVEX starts:

1. Open File Explorer and go to your ARVEX folder (for example `C:\Users\<you>\ARVEX`).
2. Right-click the file `.env` and choose **Open with** > **Notepad**. (If you can't see `.env`, click **View** > **Show** > **Hidden items**.)
3. Find the line that starts with `ARVEX_FACE=`. If there isn't one, add it at the bottom.
4. Change it to one of these, then save with **Ctrl+S**:

```
ARVEX_FACE=contour
```

```
ARVEX_FACE=lifelike
```

```
ARVEX_FACE=hologram
```

```
ARVEX_FACE=jarvis
```

5. Close ARVEX's Command Prompt window, then start ARVEX again (double-click `scripts\run.bat`).

If ARVEX won't start and says `ARVEX_FACE must be one of ...`, check the spelling on that line.

