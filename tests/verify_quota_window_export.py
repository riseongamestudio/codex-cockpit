"""Pure quota normalizer extraction: no credentials, network or reset service run."""
import ast
from pathlib import Path

source = Path(__file__).resolve().parents[1] / 'app/quota_windows.py'
tree = ast.parse(source.read_text(encoding='utf-8'))
function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'quota_usage_facts')
namespace = {}
exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), 'exec'), namespace)
facts = namespace['quota_usage_facts']
weekly = {'limit_window_seconds': 604800, 'used_percent': 13, 'reset_at': 1797481193}
hourly = {'limit_window_seconds': 18000, 'used_percent': 20, 'reset_at': 1796920000}
result = facts({'rate_limit': {'primary_window': weekly, 'secondary_window': None}}, 1)
assert result['hourly_window_present'] is False and result['hourly_percentage'] is None
assert result['weekly_window_present'] is True and result['weekly_percentage'] == 87
assert result['weekly_window_seconds'] == 604800 and result['quota_window_schema'] == 2
assert result['weekly_percentage'] * 7 == 609
for windows in ({'primary_window': hourly, 'secondary_window': weekly}, {'primary_window': weekly, 'secondary_window': hourly}):
    result = facts({'rate_limit': windows}, 1)
    assert result['hourly_percentage'] == 80 and result['weekly_percentage'] == 87
result = facts({'rate_limit': {'primary_window': {'used_percent': 10}}}, 1)
assert result['hourly_window_present'] is None and result['weekly_window_present'] is None
assert result['hourly_percentage'] is None and result['weekly_percentage'] is None
result = facts({'rate_limit': {'primary_window': {**weekly, 'used_percent': True}}}, 1)
assert result['weekly_percentage'] is None
print('PASS quota exporter: actual durations, weekly-only primary87->609, swapped slots, unknown/invalid windows')

# If the local pool exporter is installed, keep the deployed pure classifier in
# sync with the portable source without importing credentials or service code.
installed = Path.home() / '.cockpit-smart-reset/cockpit_smart_reset.py'
if installed.is_file():
    deployed = next(node for node in ast.parse(installed.read_text(encoding='utf-8')).body if isinstance(node, ast.FunctionDef) and node.name == 'quota_usage_facts')
    assert ast.dump(function, include_attributes=False) == ast.dump(deployed, include_attributes=False)
