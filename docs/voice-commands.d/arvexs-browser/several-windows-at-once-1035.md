
### Several windows at once (#1035)

Claude can work up to three sites at the same time, each in its own window of ARVEX's Chrome and on its own screen. The windows open in the background: nothing takes focus, and ARVEX never uses your mouse or keyboard for them. Each window's title starts with "ARVEX: <task>". With two or more windows open, a fill runs in the background and ARVEX says one line when each is ready (when it isn't already talking). A button press asks first, one question at a time, starting with the site ("Fiverr: press Save").

| Say | What happens |
| --- | --- |
| "what are you working on" (while a window is open) | One line per window: "Two windows. Upwork: six of nine fields filled. Fiverr: waiting for your yes to press Save.", then any other running jobs. No Claude call |
| "stop" (while a window is filling), "stop the browser" | Stops every window and leaves them open ("Stopped both windows. They're still open for you.") |
| "stop the Fiverr one", "stop Fiverr", "stop the Fiverr window", "stop filling Fiverr", "cancel the Fiverr one" | Stops only that window |
| "use screens three and four for your browser", "use screen three for your browser", "put your browser on screens three and four", "open your browser windows on screen four" | Remembers the screens (in `data/screens.json`) for the next windows; open ones stay where they are. The face's screen is never used. A screen that isn't there leaves the setting as it was. Window one goes to the first screen, window two to the second; extra windows share the last one. Without a list, `ARVEX_BROWSER_SCREEN` is used as before |
| a fourth site | Goes to the oldest window you stopped (or that failed to load). A bare "stop" only frees the windows it stopped mid-fill; to free a finished one, name it ("stop the Fiverr one"). If none was stopped: "I'm already running three windows: Upwork, Fiverr and GitHub. Say stop on one first." Nothing opens, and a filled form waiting for you is never navigated away from |

