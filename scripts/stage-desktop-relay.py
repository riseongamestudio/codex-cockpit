"""Write a disabled review plan only; never edit Desktop settings or environment."""
import argparse
import hashlib
import json
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--engine', type=Path, required=True)
parser.add_argument('--relay-exe', type=Path, required=True)
parser.add_argument('--plan', type=Path, required=True)
parser.add_argument('--registry', type=Path, required=True)
args = parser.parse_args()
engine = args.engine.resolve(strict=True)
with engine.open('rb') as source:
    digest = hashlib.file_digest(source, 'sha256').hexdigest()
plan = {'schemaVersion': 1, 'enabled': False, 'reviewed': False,
        'engine': str(engine), 'engineSha256': digest,
        'registry': str(args.registry.resolve()),
        'preserveWindowsSandboxService': True,
        'preserveBundledMcpLaunchContext': True,
        'autoUpdateBundledEngine': True,
        'gates': {key: False for key in ('engine_identity', 'sandbox_service', 'cua',
                                       'mcp_parent_binding', 'desktop_metadata')},
        'proposedCommand': [str(args.relay_exe.resolve()), '--plan', str(args.plan.resolve()), '--',
                            '-c', 'features.code_mode_host=true', 'app-server', '--analytics-default-enabled']}
args.plan.parent.mkdir(parents=True, exist_ok=True)
with args.plan.open('x', encoding='utf-8') as output:
    json.dump(plan, output, indent=2)
print('Disabled review plan written. Desktop was not changed.')
