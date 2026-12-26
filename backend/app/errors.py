"""One error type for every broken business rule.

The code is stable for programs and tests; the message is written so that an AI
assistant can explain the problem to the user and recover.
"""


class RuleError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 409, **details):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.details = details  # extra machine-readable fields

    def body(self) -> dict:
        """The same error shape for REST and MCP."""
        return {"code": self.code, "message": self.message, **self.details}


def not_found(what: str) -> RuleError:
    return RuleError("NOT_FOUND", f"{what} not found", 404)
