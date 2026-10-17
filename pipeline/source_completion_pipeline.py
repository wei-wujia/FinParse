"""One shared source completion sequence; preserve field proof precedence."""
def apply(payload,doc,kind):
    from .source_completion import apply as complete
    from .source_binding import apply as bind
    from .source_context import apply as context
    return context(bind(complete(payload,doc,kind),doc,kind),doc,kind)
