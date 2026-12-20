"""Check deployment isolation and rollback without accessing Docker or the server."""
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class DeploymentScriptsTest(unittest.TestCase):
    def dry_run(self, script, *args):
        result = subprocess.run(['bash', str(ROOT / 'scripts' / script), '--dry-run', *args], cwd='/', text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_full_deployment_builds_once_and_does_not_touch_shared_edge(self):
        output = self.dry_run('deploy.sh')
        self.assertEqual(output.count('env DOCKER_BUILDKIT=0 docker build'), 1)
        services = ['postgres', 'redis', 'rabbit', 'api', 'worker', 'web']
        positions = [output.index('Planned: ' + label) for label in ['PostgreSQL', 'Redis', 'RabbitMQ', 'api', 'worker', 'Frontend']]
        self.assertEqual(positions, sorted(positions))
        for service in services:
            self.assertIn('--pull never', output)
            self.assertRegex(output, r'docker compose up .*--no-deps .*' + service + r' \n')
        self.assertNotIn('edge-shop.py', output)
        self.assertNotIn('db-init.py', output)
        self.assertNotIn('./docker', output)
        self.assertNotIn('compose down', output)

    def test_single_component_does_not_recreate_its_dependencies(self):
        for script, service in [('deploy-api.sh', 'api'), ('deploy-worker.sh', 'worker'), ('deploy-frontend.sh', 'web')]:
            with self.subTest(service=service):
                output = self.dry_run(script)
                starts = [line for line in output.splitlines() if 'docker compose up ' in line]
                self.assertEqual(len(starts), 1)
                self.assertTrue(starts[0].rstrip().endswith(' ' + service))
                self.assertIn('--no-deps', starts[0])
                self.assertIn('bash scripts/firewall.sh', output)

    def test_explicit_initialization_and_edge_flags_are_forwarded(self):
        output = self.dry_run('deploy.sh', '--init-db', '--edge', '--skip-build')
        self.assertIn('python3 scripts/db-init.py', output)
        self.assertIn('python3 scripts/edge-shop.py', output)
        self.assertNotIn('docker build', output)

    def test_bad_argument_stops_before_deployment(self):
        result = subprocess.run(['bash', str(ROOT / 'scripts/deploy.sh'), '--unknown'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('Unknown deployment option', result.stderr)

    def test_failed_api_check_restores_only_api_and_reports_failure(self):
        harness = r'''
root="$1"
shift
source "$root/scripts/deploy/common.sh"
DRY_RUN=0
current_image() { echo sha256:previous; }
build_app() { echo build; }
prepare_documents() { :; }
compose() { echo "compose $*"; }
run() { echo "run $*"; }
check_component() { echo "check $1"; return 1; }
restore_image() { echo "restore $1 $2"; }
deploy_app api
'''
        result = subprocess.run(['bash', '-c', harness, 'test', str(ROOT)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('restore api sha256:previous', result.stdout)
        self.assertNotIn('restore worker', result.stdout)
        self.assertNotIn('deployment verified', result.stdout)

    def test_build_failure_never_recreates_app(self):
        harness = r'''
root="$1"
shift
source "$root/scripts/deploy/common.sh"
DRY_RUN=0
current_image() { echo sha256:previous; }
build_app() { return 1; }
compose() { echo UNEXPECTED_RECREATE; }
deploy_app worker
'''
        result = subprocess.run(['bash', '-c', harness, 'test', str(ROOT)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('UNEXPECTED_RECREATE', result.stdout)


if __name__ == '__main__':
    unittest.main(verbosity=2)
