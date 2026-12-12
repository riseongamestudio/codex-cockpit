"""Manually verify the installed MCP transport with the human's actual phone."""
import argparse
import json
import os
from pathlib import Path
import subprocess

parser = argparse.ArgumentParser()
parser.add_argument('thread_id')
args = parser.parse_args()
exe = Path(os.environ['LOCALAPPDATA']) / 'Programs/Cockdex/CockdexInput.exe'
process = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True, encoding='utf-8', creationflags=0x08000000)
try:
    call = {'jsonrpc': '2.0', 'id': 42, 'method': 'tools/call', 'params': {'name': 'ask_user', 'arguments': {
        'thread_id': args.thread_id, 'questions': [{
            'title': 'Kiểm tra trả lời thật qua Cockdex mới. Chọn một đáp án và bấm Gửi câu trả lời. Đáp án trở về công cụ đang chờ, không tạo tin nhắn mới.',
            'options': ['Đã trả lời từ OPPO qua công cụ mới', 'Vẫn lỗi trên OPPO']}]}}}
    process.stdin.write(json.dumps(call, ensure_ascii=False) + '\n')
    process.stdin.flush()
    print('WAITING_FOR_ACTUAL_HUMAN_ANSWER', flush=True)
    result = json.loads(process.stdout.readline())
    print(json.dumps(result, ensure_ascii=False), flush=True)
finally:
    process.stdin.close()
    process.wait(timeout=10)
