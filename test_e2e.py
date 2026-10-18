import requests
import sqlite3
import threading
import json
from http.server import HTTPServer, BaseHTTPRequestHandler

ORCHESTRATOR_URL = "http://127.0.0.1:8000"
DB_PATH = "bharat_grid.db"
MOCK_NODE_PORT = 9999

class MockNodeHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path == '/deploy':
            content_length = int(self.headers.get('Content-Length', 0))
            if content_length > 0:
                self.rfile.read(content_length)
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"status": "success", "message": "Container running"}).encode())
    def log_message(self, format, *args): pass

def start_mock_node():
    server = HTTPServer(('127.0.0.1', MOCK_NODE_PORT), MockNodeHandler)
    server.serve_forever()

threading.Thread(target=start_mock_node, daemon=True).start()

def run_tests():
    print("🚀 Starting End-to-End QA Pipeline...")

    print("\n[Test 1] Authenticating with Node Secret...")
    res = requests.post(f"{ORCHESTRATOR_URL}/api/auth/login", json={"node_secret": "BHARAT_GRID_ALPHA_TOKEN"})
    assert res.status_code == 200, f"Auth Failed: {res.text}"
    token = res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    print("✅ JWT Token successfully acquired.")

    print("[Test 2] Registering QA-NODE-99...")
    node_payload = {
        "node_id": "QA-NODE-99",
        "available_cpu": 16,
        "available_ram_gb": 64,
        "port": MOCK_NODE_PORT,
        "ip_address": "127.0.0.1"
    }
    res = requests.post(f"{ORCHESTRATOR_URL}/api/nodes/register", json=node_payload, headers=headers)
    assert res.status_code == 200, f"Registration Failed: {res.text}"
    print("✅ Node securely registered via JWT.")

    print("[Test 3] Simulating CPU Telemetry Heartbeat...")
    res = requests.post(f"{ORCHESTRATOR_URL}/api/nodes/heartbeat", json={"node_id": "QA-NODE-99", "cpu_usage_percent": 12.5}, headers=headers)
    assert res.status_code == 200, f"Heartbeat Failed: {res.text}"
    print("✅ Live telemetry successfully streamed.")

    print("[Test 4] Triggering Developer Workload Deployment...")
    deploy_payload = {"app_name": "QA-Testing-Suite", "docker_image": "nginx:alpine"}
    res = requests.post(f"{ORCHESTRATOR_URL}/api/deploy", json=deploy_payload)
    assert res.status_code == 200, f"Deployment Failed: {res.text}"
    print("✅ Smart Load Balancer successfully routed the deployment.")

    print("\n🔎 Initiating Database Integrity Check...")
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute("SELECT current_cpu_load FROM nodes WHERE node_id = 'QA-NODE-99'")
    node_data = cursor.fetchone()
    assert node_data is not None, "FATAL: Node was not saved to SQLite."
    assert node_data[0] == 12.5, f"FATAL: Telemetry mismatch. Expected 12.5, got {node_data[0]}"
    print("✅ DATABASE PASS: Node physically persisted with accurate telemetry.")

    cursor.execute("SELECT app_name, target_node_id FROM deployments WHERE app_name = 'QA-Testing-Suite' ORDER BY id DESC LIMIT 1")
    dep_data = cursor.fetchone()
    assert dep_data is not None, "FATAL: Deployment ledger was not updated."
    assert dep_data[1] == "QA-NODE-99", "FATAL: Workload routed to incorrect node."
    print("✅ DATABASE PASS: Deployment ledger accurately recorded the routed node.")
    
    conn.close()
    print("\n🎉 ALL E2E AND DATABASE TESTS PASSED SUCCESSFULLY! The architecture is bulletproof.")

if __name__ == "__main__":
    run_tests()
