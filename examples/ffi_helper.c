#include <stdint.h>

int64_t c_multiply_add(int64_t a, int64_t b, int64_t c) {
    return a * b + c;
}

int64_t c_cstr_len(const char *s) {
    int64_t n = 0;
    while (s[n] != '\0') {
        n++;
    }
    return n;
}
