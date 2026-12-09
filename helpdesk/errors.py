class HelpDeskError(Exception):
    pass


class ConfigError(HelpDeskError):
    pass


class InputValidationError(HelpDeskError):
    pass


class LLMAuthError(HelpDeskError):
    pass


class LLMRateLimitError(HelpDeskError):
    pass


class LLMConnectionError(HelpDeskError):
    pass


class LLMBadRequestError(HelpDeskError):
    pass


class LLMResponseError(HelpDeskError):
    pass
