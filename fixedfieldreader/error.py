"""The exceptions fixedfieldreader raises."""


class Error(Exception):
    """Base class of fixedfieldreader's exceptions.

    Args:
        msg: The error's message.
    """
    def __init__(self, msg):
        super().__init__(msg)


class RowError(Error):
    """A line couldn't be read.

    Readers raise it, or log and skip the line, as their `badlines` says.

    Args:
        line_num: The line's number, counted from 1.
        msg: What's wrong with it.

    Attributes:
        line_num: The line's number, counted from 1.
    """
    def __init__(self, line_num, msg):
        super().__init__(f"Error at line {line_num}: {msg}")
        self.line_num = line_num


class RowLengthError(RowError):
    """A line's length doesn't match the fields.

    It's too short for them, or, with `wholeline`, longer than them.

    Args:
        line_num: The line's number, counted from 1.
        msg: What's wrong with it.
        exp_len: The fields' length in bytes.
        act_len: The line's length in bytes.

    Attributes:
        exp_len: The fields' length in bytes.
        act_len: The line's length in bytes.
    """
    def __init__(self, line_num, msg, exp_len, act_len):
        super().__init__(line_num, msg)
        self.exp_len = exp_len
        self.act_len = act_len


class RowValueError(RowError):
    """A field couldn't be decoded or converted to its type.

    Args:
        line_num: The line's number, counted from 1.
        field: The field's name.
        value: Its stripped text, or its bytes if they couldn't be decoded.
        msg: Why it couldn't be read.

    Attributes:
        field: The field's name.
        value: Its value: its stripped text, or its bytes if they couldn't
            be decoded.
    """
    def __init__(self, line_num, field, value, msg):
        super().__init__(line_num, f"field {field!r}, value {value!r}: {msg}")
        self.field = field
        self.value = value


class InitError(Error):
    """A factory or reader was given an invalid description or argument.

    Args:
        msg: What's invalid.
    """
    def __init__(self, msg):
        super().__init__(f"Initialization Error: {msg}")
