"""Local-only report server. No remote access or account credentials in the page."""
import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from time_machine.service import calculate, ROOT
from weekly_strangle.service import calculate as calculate_strangle

LOCK=threading.Lock()
class Handler(BaseHTTPRequestHandler):
    def send(self, status, body, content_type):
        self.send_response(status); self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(body)
    def do_GET(self):
        path=urlparse(self.path).path
        if path == '/static/gj-logo.png':
            self.send(200,(ROOT/'static/gj-logo.png').read_bytes(),'image/png');return
        if path == '/weekly-strangle.html':
            self.send(200,(ROOT/'weekly_strangle/index.html').read_bytes(),'text/html; charset=utf-8');return
        if path not in ('/', '/index.html'):
            self.send(404,b'Not found','text/plain');return
        self.send(200,(ROOT/'time_machine/index.html').read_bytes(),'text/html; charset=utf-8')
    def do_POST(self):
        if self.path not in ('/api/backtest','/api/strangle'): self.send(404,b'Not found','text/plain');return
        origin=self.headers.get('Origin','')
        if origin and origin != f'http://127.0.0.1:{self.server.server_port}':
            self.send(403,b'Forbidden','text/plain');return
        try:
            length=int(self.headers.get('Content-Length','0'))
            if length<1 or length>4096:raise ValueError('Invalid request size')
            if self.headers.get_content_type() != 'application/json':raise ValueError('Expected JSON')
            payload=json.loads(self.rfile.read(length))
            with LOCK: result=(calculate_strangle(payload) if self.path=='/api/strangle' else calculate(payload))
            self.send(200,json.dumps(result,allow_nan=False).encode(),'application/json')
        except (ValueError,KeyError,TypeError,json.JSONDecodeError) as e:
            self.send(400,json.dumps({'error':str(e)}).encode(),'application/json')
        except Exception:
            self.send(500,b'{"error":"Backtest failed. Check the local server output."}','application/json')
            raise

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8765);a=parser.parse_args()
    server=ThreadingHTTPServer(('127.0.0.1',a.port),Handler)
    print(f'Open http://127.0.0.1:{server.server_port}/',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()

if __name__=='__main__':main()
