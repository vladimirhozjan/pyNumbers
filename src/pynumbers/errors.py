"""Exceptions raised by pynumbers."""


class NumbersError(Exception):
    """Base class of every pynumbers error."""


class FormatError(NumbersError):
    """The file is not a Numbers document, or it is damaged."""


class PasswordError(NumbersError):
    """The document is encrypted and the password is missing or wrong."""


class FormulaError(NumbersError, ValueError):
    """A formula cannot be parsed or refers to something that does not exist."""


class UnsupportedError(NumbersError):
    """The document uses a feature in a way pynumbers cannot change safely."""
