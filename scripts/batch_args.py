"""Encode argument records for the native harnesses' std::quoted readers."""


def encode_batch_record(arguments):
    """Quote an argv without JSON escapes; quoted newlines remain literal."""
    quoted = []
    for argument in arguments:
        if '\0' in argument:
            raise ValueError('argv arguments cannot contain NUL')
        quoted.append('"' + argument.replace('\\', '\\\\').replace('"', '\\"') + '"')
    return ' '.join(quoted)
