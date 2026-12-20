// SPDX-License-Identifier: Apache-2.0
#define _POSIX_C_SOURCE 200809L
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <time.h>

extern size_t rh_scan(double *, const double *, size_t, size_t, size_t, size_t);
enum { STRIDE = 64, CAP = STRIDE * 4096 + 32 };
_Alignas(64) static double a[CAP], pivot[STRIDE];

static uint64_t now_ns(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) exit(EXIT_FAILURE);
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

static double initial(size_t i) { return ((int)(i % 31) - 15) / 16.0; }
static double entry(size_t j) { return j ? (j % 11 + 1) / 32.0 : 1.0; }

static void test(size_t rows, size_t n) {
    // Advance the start of each successive update as an eight-wide strip shrinks.
    const size_t len = n + 2, start = 8 + (n <= 6 ? 6 - n : 0);
    const size_t warm = 8, reps = (1u << 19) / rows;
    for (size_t i = 0; i < CAP; ++i) a[i] = initial(i);
    for (size_t j = 0; j < STRIDE; ++j) pivot[j] = entry(j);
    rh_scan(a + start, pivot, rows, STRIDE, len, warm);
    uint64_t begin = now_ns();
    size_t selected = rh_scan(a + start, pivot, rows, STRIDE, len, reps);
    uint64_t elapsed = now_ns() - begin;

    double best = 0.0;
    size_t expected = rows;
    for (size_t i = 0; i < CAP; ++i) {
        double want = initial(i);
        if (i >= start && i < start + rows * STRIDE) {
            size_t j = (i - start) % STRIDE;
            if (j && j < len) want -= (warm + reps) * initial(i - j) * entry(j);
            if (j == 1 && fabs(want) > best) {
                best = fabs(want);
                expected = (i - start) / STRIDE;
            }
        }
        if (a[i] != want) {
            fprintf(stderr, "bad value rows=%zu n=%zu i=%zu\n", rows, n, i);
            exit(EXIT_FAILURE);
        }
    }
    for (size_t j = 0; j < STRIDE; ++j)
        if (pivot[j] != entry(j)) exit(EXIT_FAILURE);
    if (selected != expected) {
        fprintf(stderr, "bad selected row %zu expected %zu\n", selected, expected);
        exit(EXIT_FAILURE);
    }
    printf("%zu,%zu,%zu,%.6f\n", n, rows, reps, (double)elapsed / (rows * reps));
}

int main(void) {
    puts("n,rows,reps,ns_row");
    for (size_t rows = 64; rows <= 4096; rows *= 64) {
        for (size_t n = 0; n <= 8; ++n) test(rows, n);
        test(rows, 14);
        test(rows, 62);
    }
    return 0;
}
