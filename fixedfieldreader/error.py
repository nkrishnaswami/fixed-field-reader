class Error(Exception):
    def __init__(self, msg):
        super().__init__(msg)


class RowError(Error):
    def __init__(self, line_num, msg):
        super().__init__(f"Error at line {line_num}: {msg}")
        self.line_num = line_num
    
class RowLengthError(RowError):
    def __init__(self, line_num, msg, exp_len, act_len):
        super().__init__(line_num, msg)
        self.exp_len = exp_len
        self.act_len = act_len
    

class RowValueError(RowError):
    def __init__(self, line_num, field, value, msg):
        super().__init__(line_num, f"field {field!r}, value {value!r}: {msg}")
        self.field = field
        self.value = value


class InitError(Error):
    def __init__(self, msg):
        super().__init__(f"Initialization Error: {msg}")
