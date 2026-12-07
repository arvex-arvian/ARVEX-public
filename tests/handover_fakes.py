"""A fake desktop, clock, voice and face for the handover tests (#1037). No real input is ever sent."""

from arvex.handover import Handover


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t

    async def sleep(self, seconds):
        self.t += seconds


class Desk:
    """The desktop: `last_input` is when anyone last touched it (his or ARVEX's own)."""

    def __init__(self, clock, last_input=None):
        self.clock, self.last_input = clock, clock.t if last_input is None else last_input
        self.at, self.window, self.put_back = (300, 400), 42, []

    def idle_seconds(self):
        return self.clock.t - self.last_input

    def cursor(self):
        return self.at

    def set_cursor(self, at):
        self.put_back.append(("cursor", at))

    def foreground(self):
        return self.window

    def set_foreground(self, hwnd):
        self.put_back.append(("window", hwnd))


def rig(answers=(), last_input=None, ask=None, show=None):
    clock = Clock()
    desk = Desk(clock, last_input)
    said, asked, shown = [], [], []

    async def say(line):
        said.append(line)

    async def scripted_ask(line):
        asked.append(line)
        return answers[len(asked) - 1] if len(asked) <= len(answers) else ""

    async def record(card):
        shown.append(card)

    handover = Handover(desk, say, ask or scripted_ask, show or record, clock=clock, sleep=clock.sleep)
    return handover, clock, desk, said, asked, shown


async def he_moves_in(handover, clock, desk):
    """A step that has the screen, then sees his mouse move after ARVEX's own input."""
    async with handover.take("x") as turn:
        turn.sent()
        clock.t += 2
        desk.last_input = clock.t - 0.5  # his mouse, after ARVEX's last input
        await turn.check()
