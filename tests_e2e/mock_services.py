"""
TEST-ONLY local stand-ins for services the sandbox cannot reach. Never used by the app in normal runs.
  POST /api/interpreter   -> Overpass-like answer with MOCK police / hospital points in the Hyderabad box
  GET  /reverse?lat&lon   -> Photon-like reverse-geocoding answer (Hyderabad / Bengaluru test areas)
Usage: python tests_e2e/mock_services.py [port]
"""
import json
import random
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

rnd = random.Random(7)
ELEMENTS = [{"type": "node", "id": 900000 + i, "lat": rnd.uniform(17.30, 17.56), "lon": rnd.uniform(78.30, 78.60),
             "tags": {"amenity": ["police", "hospital", "fire_station"][i % 3], "name": f"MOCK {['police', 'hospital', 'fire'][i % 3]} {i}"}}
            for i in range(60)]


class H(BaseHTTPRequestHandler):
    def _json(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self._json({"elements": ELEMENTS})

    def do_GET(self):
        q = parse_qs(urlparse(self.path).query)
        lat = float(q.get("lat", ["0"])[0])
        if lat < 15:                                           # Bengaluru test coordinates
            area, city, state = "Shivajinagar", "Bengaluru", "Karnataka"
        else:
            area, city, state = ("KPHB Colony" if lat > 17.47 else "Ameerpet"), "Hyderabad", "Telangana"
        self._json({"features": [{"properties": {"street": "Main Road", "district": area, "city": city,
                                                 "state": state, "country": "India"}}]})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8765), H).serve_forever()
