"""Portable cloud entry point. No Windows collector or desktop worker is started."""
import os
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit
from cloud_api import Handler
from cloud_store import Database


class CloudServer(ThreadingHTTPServer):
    daemon_threads=True
    request_queue_size=32

    def get_request(self):
        sock,address=super().get_request();sock.settimeout(310)
        return sock,address


def create_server(address,db=None,origin=None):
    server=CloudServer(address,Handler)
    server.pulse_db=db or Database()
    server.pulse_origin=origin or os.environ.get('PULSE_PUBLIC_ORIGIN','')
    return server


def main():
    origin=os.environ.get('PULSE_PUBLIC_ORIGIN','');url=urlsplit(origin)
    if url.scheme!='https' or not url.hostname or url.path or url.query or url.fragment:
        raise RuntimeError('Set PULSE_PUBLIC_ORIGIN to the exact HTTPS website origin')
    if len(os.environ.get('PULSE_DATA_KEY',''))<32:
        raise RuntimeError('Set the server-only cloud encryption key before starting')
    port=int(os.environ.get('PORT','8080'))
    server=create_server(('0.0.0.0',port))
    print('ARTC Pulse cloud API started. Manual operation only.',flush=True)
    server.serve_forever()


if __name__=='__main__':main()
