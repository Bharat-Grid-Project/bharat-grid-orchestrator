import asyncio
import time
from typing import Dict, List, Optional
from fastapi import FastAPI, HTTPException, BackgroundTasks, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import httpx

app = FastAPI(title="Bharat-Grid Central Orchestrator")

# Enable CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allow all origins for the MVP
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global in-memory state
connected_nodes: Dict[str, dict] = {}

# Security Token
API_TOKEN = "BHARAT_GRID_ALPHA_TOKEN"

class NodeRegistration(BaseModel):
    node_id: str
    available_cpu: int
    available_ram_gb: int
    port: Optional[int] = 9000 # Default port for node client
    ip_address: Optional[str] = "127.0.0.1"

class NodeHeartbeat(BaseModel):
    node_id: str
    cpu_usage_percent: Optional[float] = 0.0

class DeploymentRequest(BaseModel):
    app_name: str
    docker_image: str

async def node_cleanup_task():
    """Background task to remove nodes that haven't sent a heartbeat in 20 seconds."""
    while True:
        current_time = time.time()
        expired_nodes = []
        for node_id, node_data in connected_nodes.items():
            if current_time - node_data['last_seen'] > 20:
                expired_nodes.append(node_id)
        
        for node_id in expired_nodes:
            print(f"Node {node_id} expired. Removing from active nodes.")
            del connected_nodes[node_id]
            
        await asyncio.sleep(5) # Run cleanup check every 5 seconds

@app.on_event("startup")
async def startup_event():
    asyncio.create_task(node_cleanup_task())

@app.post("/api/nodes/register")
async def register_node(node: NodeRegistration, x_api_token: str = Header(None)):
    if x_api_token != API_TOKEN:
        raise HTTPException(status_code=401, detail="Unauthorized node token")
    try:
        connected_nodes[node.node_id] = {
            "node_id": node.node_id,
            "available_cpu": node.available_cpu,
            "available_ram_gb": node.available_ram_gb,
            "port": node.port,
            "ip_address": node.ip_address,
            "last_seen": time.time()
        }
        return {"status": "success", "message": f"Node {node.node_id} registered successfully."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/nodes/heartbeat")
async def receive_heartbeat(heartbeat: NodeHeartbeat, x_api_token: str = Header(None)):
    if x_api_token != API_TOKEN:
        raise HTTPException(status_code=401, detail="Unauthorized node token")
    if heartbeat.node_id in connected_nodes:
        connected_nodes[heartbeat.node_id]['last_seen'] = time.time()
        connected_nodes[heartbeat.node_id]['current_cpu_load'] = heartbeat.cpu_usage_percent
        return {"status": "success"}
    else:
        raise HTTPException(status_code=404, detail="Node not found. Please register first.")

@app.get("/api/nodes/active")
async def get_active_nodes():
    # Return list without exposing the exact last_seen float for cleaner output if desired, 
    # but we'll return the full data for the dashboard.
    return list(connected_nodes.values())

def calculate_node_score(node):
    ram = node.get('available_ram_gb', 1)
    cpu_load = node.get('current_cpu_load', 100.0)
    # Give higher score for more RAM and lower CPU load
    return ram * (100.0 - cpu_load)

@app.post("/api/deploy")
async def deploy_application(req: DeploymentRequest):
    if not connected_nodes:
        raise HTTPException(status_code=503, detail="No active nodes available for deployment.")
    
    # Smart Load Balancing: Route to the healthiest node (Score = RAM * (100 - CPU_Load))
    target_node_id = max(connected_nodes, key=lambda k: calculate_node_score(connected_nodes[k]))
    target_node = connected_nodes[target_node_id]
    
    # Send HTTP request to the node client
    node_ip = target_node.get("ip_address", "127.0.0.1")
    node_port = target_node.get("port", 9000)
    
    print(f"Routing deployment of {req.docker_image} to node {target_node_id} at {node_ip}:{node_port}")
    
    async with httpx.AsyncClient() as client:
        try:
            response = await client.post(f"http://{node_ip}:{node_port}/deploy", json={"docker_image": req.docker_image})
            response.raise_for_status()
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to reach target node: {e}")

    return {
        "status": "success", 
        "message": "Deployment routed successfully.",
        "app_name": req.app_name,
        "target_node": target_node,
        "node_response": response.json()
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
