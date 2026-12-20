"""Run bounded project demonstrations and retain actual command transcripts."""
import argparse
import datetime
import fcntl
import json
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path('/opt/quiet-desk')
UNITS = ['candy-replay-archive', 'nginx', 'openvpn-server@server', 'openvpn-relay85', 'openvpn-relay94']
PHASES = {
    'build': ['docker', 'compose', 'build'],
    'components': ['python3', 'scripts/tests/course.py'],
    'network': ['python3', 'scripts/tests/network.py'],
    'resilience': ['python3', 'scripts/tests/resilience.py'],
    'database': ['python3', 'scripts/tests/failover-db.py'],
    'broker': ['python3', 'scripts/failover-broker.py'],
    'backup': ['python3', 'scripts/backup.py'],
    'acceptance': ['python3', 'scripts/tests/acceptance.py'],
    'security': ['python3', 'scripts/tests/security.py'],
}


def state():
    return {u: subprocess.check_output(['systemctl', 'show', u, '-p', 'MainPID', '-p', 'NRestarts', '-p', 'ActiveState'], text=True) for u in UNITS}


def gate(baseline):
    assert state() == baseline, 'Protected service state changed; stop shop tests and investigate'
    assert all('ActiveState=active' in s for s in baseline.values())
    line = next(l for l in pathlib.Path('/proc/meminfo').read_text().splitlines() if l.startswith('MemAvailable:'))
    assert int(line.split()[1]) >= 1400 * 1024, 'Not enough spare memory'
    assert not (ROOT / 'evidence/GUARD_TRIPPED.json').exists(), 'Resource guardian has tripped'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('phases', nargs='+', choices=PHASES)
    args = p.parse_args()
    lock = (ROOT / 'evidence/validation.lock').open('w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    baseline = state()
    report = {'started_at': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'phases': []}
    name = 'validation-run.json' if args.phases == list(PHASES) else 'validation-last-run.json'
    dest = ROOT / 'evidence' / name
    for phase in args.phases:
        gate(baseline)
        command = PHASES[phase]
        print('Starting:', phase, flush=True)
        started = time.monotonic()
        path = ROOT / f'evidence/validation-{phase}.log'
        with path.open('w') as log:
            log.write('$ ' + ' '.join(command) + '\n')
            log.flush()
            done = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        unchanged = state() == baseline
        row = {'phase': phase, 'command': ' '.join(command), 'exit_code': done.returncode, 'seconds': round(time.monotonic() - started, 2), 'protected_services_unchanged': unchanged}
        report['phases'].append(row)
        report['updated_at'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        dest.write_text(json.dumps(report, indent=2))
        print(json.dumps(row), flush=True)
        if done.returncode != 0 or not unchanged:
            raise SystemExit(1)
    report['status'] = 'passed'
    dest.write_text(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
