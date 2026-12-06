"""Vercel Python function. It never imports the Windows collector server."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from cloud_api import Handler
from urllib.parse import urlsplit,parse_qs,urlencode

class handler(Handler):
    def original_path(self):
        url=urlsplit(self.path);query=parse_qs(url.query,keep_blank_values=True)
        route=query.pop('__pulse_route',[url.path])[0]
        query.pop('pulse_path',None)
        self.path=route+('?' + urlencode(query,doseq=True) if query else '')

    def do_GET(self):
        self.original_path()
        return super().do_GET()

    def do_POST(self):
        self.original_path()
        return super().do_POST()
