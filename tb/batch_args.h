// std::quoted permits literal newlines inside arguments. End a record only
// at an unquoted newline, leaving escapes intact for std::quoted to decode.
#ifndef T425_BATCH_ARGS_H
#define T425_BATCH_ARGS_H

#include <istream>
#include <string>

inline bool read_batch_record(std::istream &input, std::string &record) {
    record.clear();
    bool quoted = false;
    bool escaped = false;
    char ch;
    while (input.get(ch)) {
        if (ch == '\n' && !quoted) return true;
        record += ch;
        if (quoted && escaped) {
            escaped = false;
        } else if (quoted && ch == '\\') {
            escaped = true;
        } else if (ch == '"') {
            quoted = !quoted;
        }
    }
    // Return an unterminated final record too: std::quoted then diagnoses an
    // unclosed quote rather than silently discarding the malformed input.
    return !record.empty();
}

#endif
