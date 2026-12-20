#!/bin/bash
#SBATCH --constraint=cpu
#SBATCH --account=__SLURM_ACCOUNT__
#SBATCH --qos=__SLURM_CPU_QOS__
#SBATCH --nodes=1
#SBATCH --time=00:28:00
#SBATCH --job-name=rt-panel
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/bench.sh"
for variant in upstream zen3; do
    dest="$HPC_RUN/apps/$variant"
    bash hpc/probe/build.sh "$HPC_RUN/bin/$variant" "$dest" panel
    objdump -d --no-show-raw-insn -j .rattle.text "$dest/panel" > "$HPC_RUN/$variant.asm"
done
(
    cd "$HPC_RUN/apps"
    sha256sum upstream/panel zen3/panel > "$DATA/panel.sha256"
)
diff -u "$HPC_RUN/upstream.asm" "$HPC_RUN/zen3.asm" || test $? = 1
srun -N1 -n1 -c2 --cpu-bind=cores python3 -B -u hpc/probe/measure.py panel
