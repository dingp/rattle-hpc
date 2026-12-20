// SPDX-License-Identifier: Apache-2.0
// Two ranks, one process column, blocked panels, zero lookahead. Rattle
// performs the row exchanges, triangular solves and final back substitution.
#define OMPI_SKIP_MPICXX 1
#define MPICH_SKIP_MPICXX 1
#include <mpi.h>
#include <cuda_runtime.h>
#include <cublas_v2.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

namespace {

enum { CPU, STAGED, RESIDENT };
const char *const modes[] = {"cpu", "cuda", "resident"};

struct State {
    int rank, mode;
    size_t n, nb, rows, ld, start, end, first;
    double *host;
    bool exchanging, pending, live;
    cublasHandle_t handle;
    double *da, *db, *dc;
    // Only the irregular rows use the contiguous staging buffer. Before
    // U12 is ready, its device buffer db is free for gather and scatter.
    double *slab;
    unsigned *index, *device_index, *seen;
    size_t batch, count;
    unsigned long long calls, bytes;
};
State s;

[[noreturn]] void fail(const char *what, int line, int code) {
    fprintf(stderr, "GPU rank %d gpu.cu line %d failed %s (code %d)\n", s.rank, line, what, code);
    MPI_Abort(MPI_COMM_WORLD, 4);
    abort();
}

#define REQUIRE(expr) do { if (!(expr)) fail(#expr, __LINE__, -1); } while (0)
#define CHECK(expr, ok) do { int rc = (expr); if (rc != (ok)) fail(#expr, __LINE__, rc); } while (0)
#define CUDA(expr) CHECK(expr, cudaSuccess)
#define BLAS(expr) CHECK(expr, CUBLAS_STATUS_SUCCESS)
#define MPI_OK(expr) CHECK(expr, MPI_SUCCESS)

size_t smaller(size_t a, size_t b) { return a < b ? a : b; }

// Same block-cyclic row numbering as grid.rt. The prefix counts local
// rows strictly before i, so it is the local index on the owning rank.
int owner(size_t i) { return (int)((i / s.nb) % 2); }
size_t prefix(size_t i) {
    const size_t blocks = i / s.nb / 2;
    return blocks * s.nb + (s.rank < owner(i) ? s.nb : s.rank == owner(i) ? i % s.nb : 0);
}

template<class T> void allocate(T *&ptr, size_t count) {
    REQUIRE(count && count <= SIZE_MAX / sizeof(T));
    CUDA(cudaMalloc((void **)&ptr, count * sizeof(T)));
}

// Count only host/device bytes in the timed solver, including row indices.
void transfer(void *dst, const void *src, size_t bytes, cudaMemcpyKind kind) {
    CUDA(cudaMemcpy(dst, src, bytes, kind));
    s.bytes += bytes;
}

void rectangle(double *dst, size_t ld_dst, const double *src, size_t ld_src,
               size_t rows, size_t cols, cudaMemcpyKind kind) {
    if (!rows || !cols) return;
    REQUIRE(cols <= ld_dst && cols <= ld_src);
    CUDA(cudaMemcpy2D(dst, ld_dst * sizeof(double), src, ld_src * sizeof(double),
                      cols * sizeof(double), rows, kind));
    s.bytes += rows * cols * sizeof(double);
}

template<bool scatter>
__global__ void move_rows(double *matrix, size_t ld, double *packed,
                          const unsigned *index, size_t cols) {
    const size_t j = blockIdx.x * blockDim.x + threadIdx.x;
    const size_t i = blockIdx.y;
    if (j < cols) {
        double *cell = matrix + (size_t)index[i] * ld + j;
        if (scatter) *cell = packed[i * cols + j];
        else packed[i * cols + j] = *cell;
    }
}

// One transfer per batch rather than one for each permuted row. The kernels,
// synchronous copies and cuBLAS handle all use the same default stream.
template<bool scatter> void external_rows() {
    const size_t cols = s.ld - s.end;
    for (size_t i = 0; i < s.count; i += s.batch) {
        const size_t chunk = smaller(s.batch, s.count - i);
        const size_t bytes = chunk * cols * sizeof(double);
        const dim3 blocks((unsigned)((cols + 255) / 256), (unsigned)chunk);
        if (!scatter) {
            move_rows<false><<<blocks, 256>>>(s.dc + s.end, s.ld, s.db, s.device_index + i, cols);
            CUDA(cudaGetLastError());
            transfer(s.slab, s.db, bytes, cudaMemcpyDeviceToHost);
        }
        for (size_t j = 0; j < chunk; ++j) {
            double *row = s.host + (size_t)s.index[i + j] * s.ld + s.end;
            double *packed = s.slab + j * cols;
            if (scatter) memcpy(packed, row, cols * sizeof(double));
            else memcpy(row, packed, cols * sizeof(double));
        }
        if (scatter) {
            transfer(s.db, s.slab, bytes, cudaMemcpyHostToDevice);
            move_rows<true><<<blocks, 256>>>(s.dc + s.end, s.ld, s.db, s.device_index + i, cols);
            CUDA(cudaGetLastError());
        }
    }
}

void device_test() {
    int visible = 0;
    CUDA(cudaGetDeviceCount(&visible));
    REQUIRE(visible == 1);
    CUDA(cudaSetDevice(0));
    cudaDeviceProp prop;
    CUDA(cudaGetDeviceProperties(&prop, 0));
    double *buf = nullptr;
    allocate(buf, 2);
    double send = 10 + s.rank, recv = 0;
    CUDA(cudaMemcpy(buf, &send, sizeof(double), cudaMemcpyHostToDevice));
    CUDA(cudaDeviceSynchronize());
    MPI_OK(MPI_Sendrecv(buf, 1, MPI_DOUBLE, 1 - s.rank, 17, buf + 1, 1, MPI_DOUBLE,
                        1 - s.rank, 17, MPI_COMM_WORLD, MPI_STATUS_IGNORE));
    CUDA(cudaMemcpy(&recv, buf + 1, sizeof(double), cudaMemcpyDeviceToHost));
    REQUIRE(recv == 11 - s.rank);
    CUDA(cudaFree(buf));
    printf("DEVICE rank=%d visible=%d name=%s device_mpi=PASS\n", s.rank, visible, prop.name);
    fflush(stdout);
}

} // namespace

extern "C" void rh_cuda_open(int rank, int np, size_t n, size_t nb) {
    s = State{};
    s.rank = rank;
    REQUIRE(np == 2 && (rank == 0 || rank == 1));
    REQUIRE(sizeof(size_t) == 8 && n && n <= 65536 && nb && nb <= n);
    s.n = n;
    s.nb = nb;
    s.ld = n + 1;  // RHS included
    s.rows = prefix(n);
    if (rank == 0) {
        const char *panel = getenv("RH_PANEL");
        const char *ahead = getenv("RH_LOOKAHEAD");
        const char *mode = getenv("RH_DEVICE");
        REQUIRE(!panel || !strcmp(panel, "blocked"));
        REQUIRE(!ahead || !strcmp(ahead, "0"));
        REQUIRE(mode && (!strcmp(mode, "cpu") || !strcmp(mode, "cuda") || !strcmp(mode, "resident")));
        s.mode = !strcmp(mode, "cpu") ? CPU : !strcmp(mode, "cuda") ? STAGED : RESIDENT;
    }
    MPI_OK(MPI_Bcast(&s.mode, 1, MPI_INT, 0, MPI_COMM_WORLD));
    device_test();
    // The first trailing rectangle is the largest. A process row may have
    // no such rectangle even when other ranks still have work.
    const size_t m = s.rows - prefix(nb), cols = s.ld - nb;
    if (s.mode == CPU || m == 0) return;
    BLAS(cublasCreate(&s.handle));
    allocate(s.da, m * nb);
    allocate(s.db, nb * cols);
    allocate(s.dc, s.mode == RESIDENT ? s.rows * s.ld : m * cols);
    if (s.mode == RESIDENT) {
        // At most nb distinct external rows. Bound pinned storage to 32 MiB.
        s.batch = smaller(smaller(nb, m), (32u << 20) / (cols * sizeof(double)));
        REQUIRE(s.batch > 0 && s.batch <= 65535);
        CUDA(cudaMallocHost((void **)&s.slab, s.batch * cols * sizeof(double)));
        allocate(s.device_index, nb);
        s.index = (unsigned *)malloc(nb * sizeof(unsigned));
        s.seen = (unsigned *)calloc(s.rows, sizeof(unsigned));
        REQUIRE(s.index && s.seen);
    }
}

extern "C" void rh_cuda_before(double *a, size_t rows, size_t ld, size_t start,
                               size_t end, const size_t *perm) {
    REQUIRE(!s.exchanging && !s.pending && a && perm);
    REQUIRE(rows == s.rows && ld == s.ld && (!s.host || a == s.host));
    REQUIRE(start == s.end && start < s.n && end == smaller(s.n, start + s.nb));
    s.host = a;
    s.start = start;
    s.end = end;
    s.first = prefix(end);
    s.count = 0;
    s.exchanging = true;
    if (!s.live) return;  // First exchange still sees the original host matrix.

    const size_t first = prefix(start), diag = s.first - first;
    REQUIRE(diag == (owner(start) == s.rank ? end - start : 0));
    if (diag) {
        const size_t offset = first * ld + end;
        rectangle(a + offset, ld, s.dc + offset, ld, diag, ld - end, cudaMemcpyDeviceToHost);
    }
    // Match exchange_tail exactly. Its top destinations name the original
    // rows brought up from below the panel, once per displaced external row.
    for (size_t k = start; k < end; ++k) {
        const size_t d = perm[k];
        REQUIRE(d >= start && d < s.n);
        if (d < end || owner(d) != s.rank) continue;
        const size_t row = prefix(d);
        REQUIRE(row >= s.first && row < rows && s.count < s.nb);
        REQUIRE(perm[d] >= start && perm[d] < end && s.seen[row] != end);
        s.seen[row] = (unsigned)end;
        s.index[s.count++] = (unsigned)row;
    }
    if (s.count) {
        transfer(s.device_index, s.index, s.count * sizeof(unsigned), cudaMemcpyHostToDevice);
        external_rows<false>();
    }
}

extern "C" void rh_cuda_after(double *a) {
    REQUIRE(s.exchanging && a == s.host);
    // The diagonal owner now computes U12 on the host. These rows leave the
    // trailing matrix permanently, so only displaced external rows go back.
    if (s.count) external_rows<true>();
    s.exchanging = false;
    s.pending = s.first < s.rows;
}

extern "C" int rh_cuda_update(size_t m, size_t n, size_t k, const double *a, size_t lda,
                              const double *b, size_t ldb, double *c, size_t ldc) {
    // Only update() calls DGEMM directly after the second hook. The small
    // products inside factor_one() and the final BLAS solve stay on the CPU.
    if (!s.pending) {
        REQUIRE(ldc != s.ld);
        return 0;
    }
    REQUIRE(!s.exchanging && m == s.rows - s.first && n == s.ld - s.end && k == s.end - s.start);
    REQUIRE(a && b && lda == k && ldb == n && ldc == s.ld && k <= s.nb);
    const size_t offset = s.first * s.ld + s.end;
    REQUIRE(c == s.host + offset && m && n && k && s.end < s.n);
    s.pending = false;
    if (s.mode == CPU) return 0;
    REQUIRE(s.handle && s.da && s.db && s.dc);
    const bool resident = s.mode == RESIDENT;
    double *dc = resident ? s.dc + offset : s.dc;
    const size_t pitch = resident ? s.ld : n;
    transfer(s.da, a, m * k * sizeof(double), cudaMemcpyHostToDevice);
    transfer(s.db, b, k * n * sizeof(double), cudaMemcpyHostToDevice);
    if (!s.live)
        rectangle(dc, pitch, c, ldc, m, n, cudaMemcpyHostToDevice);
    // Row-major C -= A B becomes column-major C^T -= B^T A^T.
    const double alpha = -1.0, beta = 1.0;
    BLAS(cublasDgemm(s.handle, CUBLAS_OP_N, CUBLAS_OP_N, (int)n, (int)m, (int)k,
                     &alpha, s.db, (int)n, s.da, (int)k, &beta, dc, (int)pitch));
    const size_t pull = resident ? smaller(s.nb, s.n - s.end) : n;
    rectangle(c, ldc, dc, pitch, m, pull, cudaMemcpyDeviceToHost);
    s.live = resident;
    ++s.calls;
    return 1;
}

extern "C" void rh_cuda_close(void) {
    // A singular panel can return before either exchange hook is reached.
    // No later matrix copy is required for that case or a successful solve.
    REQUIRE(!s.pending && !s.exchanging);
    if (s.handle) {
        BLAS(cublasDestroy(s.handle));
        if (s.slab) CUDA(cudaFreeHost(s.slab));
        if (s.device_index) CUDA(cudaFree(s.device_index));
        CUDA(cudaFree(s.dc));
        CUDA(cudaFree(s.db));
        CUDA(cudaFree(s.da));
        free(s.index);
        free(s.seen);
    }
    unsigned long long here[] = {s.calls, s.bytes}, totals[2];
    MPI_OK(MPI_Allreduce(here, totals, 2, MPI_UNSIGNED_LONG_LONG, MPI_SUM, MPI_COMM_WORLD));
    if (s.rank == 0)
        printf("UPDATE device=%s calls=%llu bytes=%llu\n", modes[s.mode], totals[0], totals[1]);
}
