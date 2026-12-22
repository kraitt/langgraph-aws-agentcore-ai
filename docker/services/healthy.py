"""A health check: python -m local.healthy <http://... or tcp://host:port>"""

import socket
import sys
from urllib.parse import urlsplit
from urllib.request import urlopen

url = sys.argv[1]
if url.startswith("tcp://"):
    parts = urlsplit(url)
    socket.create_connection((parts.hostname, parts.port), timeout=5).close()
else:
    urlopen(url, timeout=5).close()
