class CheckFailed(Exception):
    pass


class CheckSkipped(Exception):
    pass


def expect(condition, message: str) -> None:
    if not condition:
        raise CheckFailed(message)
