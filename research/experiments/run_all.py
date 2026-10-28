"""Run the exact scope described in the report, from any working directory."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
exp = root / 'experiments'

def run(args, **kwargs):
    print('RUN', ' '.join(map(str, args)), flush=True)
    return subprocess.run(list(map(str,args)), cwd=root, check=True, **kwargs)

with tempfile.TemporaryDirectory(prefix='toguz-research-') as d:
    binary = Path(d)/'micro_solver'
    run(['g++','-std=c++23','-O3','-Wall','-Wextra','-Wpedantic',
         exp/'micro_solver.cpp','-o',binary])
    run([sys.executable,exp/'reference.py'])
    # Isolated helper makes max_rss refer to the solver, not the compiler.
    measurement = r'''
import json,platform,resource,subprocess,sys
subprocess.run([sys.argv[1],'3',sys.argv[2]],check=True)
r=resource.getrusage(resource.RUSAGE_CHILDREN)
json.dump({'compiler':sys.argv[4],
 'flags':'-std=c++23 -O3 -Wall -Wextra -Wpedantic',
 'assertions':True,'machine':platform.machine(),
 'max_rss_kib':r.ru_maxrss,'user_seconds':r.ru_utime,
 'system_seconds':r.ru_stime},open(sys.argv[3],'w'),indent=2)
'''
    compiler = subprocess.check_output(['g++','--version'],text=True).splitlines()[0]
    run([sys.executable,'-c',measurement,binary,exp/'micro_results.json',
         exp/'execution_environment.json',compiler])
    run([sys.executable,exp/'crosscheck.py'])
    with (exp/'threshold_synthetic_results.json').open('w') as f:
        run([sys.executable,exp/'threshold_synthetic.py'],stdout=f)
    run([sys.executable,exp/'state_bounds.py'],stdout=subprocess.DEVNULL)

micro=json.loads((exp/'micro_results.json').read_text())
synthetic=json.loads((exp/'threshold_synthetic_results.json').read_text())
assert micro['states']==565020
assert micro['scalar_tuz_wdl_checks']==554800
assert micro['monotonicity_failures']==0
assert synthetic['expanded_states_checked']==860267
assert synthetic['mismatches']==0
print('All specified experiments completed successfully.',flush=True)
