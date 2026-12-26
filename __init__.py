"""Agent Galaxy is UI only (see dashboard/ and desktop/). This module exists so Hermes's agent-side
plugin loader accepts the package; it registers no hooks, tools or commands."""


def register(ctx):
    pass
