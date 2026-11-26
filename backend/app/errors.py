class UserError(Exception):
    """A problem the user can act on. The message is shown to them as-is."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
