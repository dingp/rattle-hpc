// SPDX-License-Identifier: Apache-2.0

#define _POSIX_C_SOURCE 200809L
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

extern void rh_update(double *row, const double *pivot, size_t n, size_t reps, double scale);

enum { MAX_N = 1024, GUARD = 8, CAPACITY = MAX_N + 2 * GUARD + 1 };

static uint64_t now_ns(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t) != 0) {
        perror("clock_gettime");
        exit(EXIT_FAILURE);
    }
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

// Shifting the output by one element makes the update a prefix sum. Taking the
// independent-lanes path here would read values before their updates.
static void check_overlap(size_t n) {
    double a[CAPACITY];
    for (size_t i = 0; i < CAPACITY; ++i) a[i] = i + 1;
    rh_update(a + 1, a, n, 1, -1.0);
    for (size_t i = 0; i < CAPACITY; ++i) {
        double want = i <= n ? (i + 1) * (i + 2) / 2 : i + 1;
        if (a[i] != want) {
            fprintf(stderr, "Overlap failed at n=%zu i=%zu got=%.17g want=%.17g\n",
                    n, i, a[i], want);
            exit(EXIT_FAILURE);
        }
    }
}

// Small multiples of powers of two keep every update and the independent
// closed-form reference exactly representable, including all repetitions.
static double pivot_at(size_t i) { return ((int)(i % 31) - 15) / 16.0; }
static double row_at(size_t i) { return ((int)(i % 23) - 11) / 8.0; }

static void measure(size_t n, size_t offset) {
    _Alignas(64) double row[CAPACITY], pivot[CAPACITY];
    const size_t first = GUARD + offset;  // Offset in doubles from a 64-byte boundary.
    const size_t warmup = 64;
    const size_t reps = 1 + (1u << 23) / (n + 8);
    const double scale = 0.375;
    for (size_t i = 0; i < CAPACITY; ++i) {
        row[i] = row_at(i);
        pivot[i] = pivot_at(i);
    }
    rh_update(row + first, pivot + first, n, warmup, scale);
    uint64_t start = now_ns();
    rh_update(row + first, pivot + first, n, reps, scale);
    uint64_t elapsed = now_ns() - start;

    for (size_t i = 0; i < CAPACITY; ++i) {
        double want = row_at(i);
        if (first <= i && i < first + n) want -= (warmup + reps) * scale * pivot_at(i);
        if (row[i] != want || pivot[i] != pivot_at(i)) {
            fprintf(stderr, "Update failed at n=%zu offset=%zu i=%zu row=%.17g "
                    "want=%.17g pivot=%.17g want=%.17g\n",
                    n, offset, i, row[i], want, pivot[i], pivot_at(i));
            exit(EXIT_FAILURE);
        }
    }
    printf("%zu,%zu,%zu,%.6f\n", n, offset, reps, (double)elapsed / reps);
}

int main(void) {
    const size_t sizes[] = {
        0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 15, 16, 17, 63, 64, 65, 127, 128, 129, MAX_N
    };
    puts("n,offset,reps,ns_call");
    for (size_t k = 0; k < sizeof sizes / sizeof sizes[0]; ++k) {
        check_overlap(sizes[k]);
        measure(sizes[k], 0);
        measure(sizes[k], 1);
    }
    return 0;
}
