// SPDX-License-Identifier: Apache-2.0
// Runtime controls for the blocked Rattle panel, shared by every rank.
#include <mpi.h>
#include <stdio.h>
#include <stdlib.h>

static size_t setting(const char *name, size_t fallback, size_t low, size_t high) {
    const char *s = getenv(name);
    if (!s) return fallback;
    size_t value = 0;
    if (*s) {
        do {
            if (*s < '0' || *s > '9') break;
            // The largest bound is 256. Reject before reading another digit.
            value = value * 10 + (size_t)(*s - '0');
            if (value > high) break;
            ++s;
        } while (*s);
        if (!*s && value >= low) return value;
    }
    fprintf(stderr, "%s must be a decimal integer in [%zu, %zu]\n", name, low, high);
    MPI_Abort(MPI_COMM_WORLD, 2);
    abort();
}

// Called exactly once per blocked factorization. Rank zero chooses the
// settings so a mismatched environment cannot split a collective.
void rh_panel_tuning(size_t *options) {
    int rank;
    MPI_Comm_rank(MPI_COMM_WORLD, &rank);
    if (rank == 0) {
        options[0] = setting("RH_PANEL_STRIP", 8, 1, 32);
        options[1] = setting("RH_PANEL_ROWS", 4, 0, 8);
        options[2] = setting("RH_PANEL_WIDTH", 128, 0, 256);
    }
    MPI_Bcast(options, (int)(3 * sizeof *options), MPI_BYTE, 0, MPI_COMM_WORLD);
}
