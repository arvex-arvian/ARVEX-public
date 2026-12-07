"""A script's globals, read at the moment they are used (#1778).

The office scripts were split under 200 lines; code moved into a helper file reads the main script's globals through
`ModuleView(globals())`, so `monkeypatch.setattr(delivery_lead, "call", ...)` in a test still reaches it. The tests load
each script by file path under its own name, so the helper can't look the script up in sys.modules.
"""


class ModuleView:
    def __init__(self, names):
        self._names = names  # the script's own globals() dict, not a copy

    def __getattr__(self, name):
        try:
            return self._names[name]
        except KeyError:
            raise AttributeError(name) from None
