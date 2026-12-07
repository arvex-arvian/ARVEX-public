"""Push a short alert to Dilshan's phone (ntfy) when he is needed or something is ready.
The topic is read from ARVEX's .env (ARVEX_NTFY_TOPIC) and never printed. Usage: notify.py [--title T] [--high] [--file body.txt] ["message"]
Tapping the push opens the office thread (ARVEX_OFFICE_THREAD_URL), and each sent push is logged (office_push.py, #2306).
Summaries: short status line, then one emoji point per line, then numbered to-dos (see push-when-needed memory)."""
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import office_push  # noqa: E402 - sits next to this file, in C:\gitea\office-tools too

ENV_FILE = pathlib.Path(r"C:\Users\dilsh\ARVEX\.env")


def main(argv: list[str]) -> None:
    env = ENV_FILE.read_text(encoding="utf-8")
    topics = re.findall(r"^ARVEX_NTFY_TOPIC=([A-Za-z0-9_-]{6,})\s*$", env, re.M)
    if not topics:
        sys.exit("no ntfy topic found")
    args, title, priority = argv, "ARVEX office", "default"
    body = None
    while args and args[0] in ("--title", "--high", "--file"):
        if args[0] == "--title":
            title, args = args[1], args[2:]
        elif args[0] == "--file":  # a UTF-8 file: keeps line breaks and emoji exactly
            body, args = pathlib.Path(args[1]).read_text(encoding="utf-8").strip(), args[2:]
        else:
            priority, args = "high", args[1:]
    body = body if body is not None else " ".join(args)
    office_push.send(topics[0], title, body, "notify", priority, env_file=ENV_FILE)
    print("sent")


if __name__ == "__main__":
    main(sys.argv[1:])
