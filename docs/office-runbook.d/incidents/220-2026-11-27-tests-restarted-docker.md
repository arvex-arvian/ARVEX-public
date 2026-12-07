### A test run restarted Docker on PRIVATE (2026-11-27)

- **Looked like**: the runner guard went red with `broken:PRIVATE` at 6:56pm (Melbourne), #2162.
- **Cause**: confirmed. While building #2137 on PRIVATE, the Docker guard's tests reached the new Docker Desktop restart for real: 7 `docker desktop restart` commands started at 6:54pm. They were stopped at once, but one restart had begun: Docker on PRIVATE was down about a minute (back at 6:56pm, `docker info` 29.9.2), and the PRIVATE runner's jobs failed fast in that minute. The runner itself (act_runner since 23 Nov) was never stopped. It went green by itself 30 minutes after the last fast failure.
- **Fix now**: nothing left to do; if it shows again, follow "Runner broken" above.
- **Prevention**: two checks. `docker_restart.restart_docker` refuses under pytest (#2137, not merged yet), and every test now fails if it runs a real `docker desktop ...`, Docker Desktop.exe, `wsl --shutdown` or a `schtasks` change on an `ARVEX runner` task, as a list, one string or inside `cmd /c` or `powershell -Command`, through `subprocess` or `asyncio` (`tests/office_live_guard.py`, #2162).

