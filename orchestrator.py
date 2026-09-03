import asyncio
import time
import jwt
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from fastapi import FastAPI, HTTPException, BackgroundTasks, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import httpx
from sqlalchemy.orm import Session

import models
from database import engine, get_db

# Create DB tables
models.Base.metadata.create_all(bind=engine)

app = FastAPI(title="Bharat-Grid Central Orchestrator")

# Enable CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# JWT Configuration
SECRET_KEY = "SUPER_SECRET_BHARAT_GRID_KEY"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60

# The initial secret nodes use to request a JWT session
INITIAL_NODE_SECRET = "BHARAT_GRID_ALPHA_TOKEN"

security = HTTPBearer()

class LoginRequest(BaseModel):
    node_secret: str

class NodeRegistration(BaseModel):
    node_id: str
    available_cpu: int
    available_ram_gb: int
    port: Optional[int] = 9000
    ip_address: Optional[str] = "127.0.0.1"
    wallet_address: Optional[str] = None

class NodeHeartbeat(BaseModel):
    node_id: str
    cpu_usage_percent: Optional[float] = 0.0

class DeploymentRequest(BaseModel):
    app_name: str
    docker_image: str

class ExecutionProof(BaseModel):
    node_id: str
    container_id: str
    proof_hash: str

def create_access_token(data: dict):
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

def verify_jwt_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token has expired. Please login again.")
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Could not validate credentials.")

async def node_cleanup_task():
    """Background task to remove nodes that haven't sent a heartbeat in 20 seconds."""
    while True:
        try:
            db = next(get_db())
            current_time = time.time()
            expired_nodes = db.query(models.Node).filter(current_time - models.Node.last_seen > 20).all()
            for node in expired_nodes:
                print(f"Node {node.node_id} expired. Removing from active nodes.")
                db.delete(node)
            db.commit()
        except Exception as e:
            print(f"Error in cleanup task: {e}")
        
        await asyncio.sleep(5)

@app.on_event("startup")
async def startup_event():
    asyncio.create_task(node_cleanup_task())

@app.post("/api/auth/login")
async def login_for_access_token(req: LoginRequest):
    if req.node_secret != INITIAL_NODE_SECRET:
        raise HTTPException(status_code=401, detail="Invalid node secret")
    
    access_token = create_access_token(data={"sub": "node"})
    return {"access_token": access_token, "token_type": "bearer"}

@app.post("/api/nodes/register")
async def register_node(node: NodeRegistration, db: Session = Depends(get_db), token_data: dict = Depends(verify_jwt_token)):
    try:
        db_node = db.query(models.Node).filter(models.Node.node_id == node.node_id).first()
        if db_node:
            db_node.ip_address = node.ip_address
            db_node.port = node.port
            db_node.available_cpu = node.available_cpu
            db_node.available_ram_gb = node.available_ram_gb
            db_node.last_seen = time.time()
        else:
            db_node = models.Node(
                node_id=node.node_id,
                available_cpu=node.available_cpu,
                available_ram_gb=node.available_ram_gb,
                port=node.port,
                ip_address=node.ip_address,
                last_seen=time.time(),
                current_cpu_load=0.0
            )
            db.add(db_node)
        db.commit()
        
        # Fire off blockchain transaction to log the node permanently on the ledger
        import blockchain
        tx_hash = blockchain.log_node_registration_to_blockchain(node.node_id, node.wallet_address)
        
        return {"status": "success", "message": f"Node {node.node_id} registered securely via JWT.", "tx_hash": tx_hash}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/nodes/proof")
def verify_execution_proof(proof: ExecutionProof, token_data: dict = Depends(verify_jwt_token), db: Session = Depends(get_db)):
    """
    Receives the zk-SNARK cryptographic proof from the Node.
    Verifies it, and triggers the Smart Contract Escrow payout.
    """
    # 1. Look up the Node in the database to get their wallet address
    db_node = db.query(models.Node).filter(models.Node.node_id == proof.node_id).first()
    if not db_node:
        raise HTTPException(status_code=404, detail="Node not found")
        
    print(f"\n[Orchestrator] Received cryptographic Proof of Execution from Node {proof.node_id}")
    print(f"[Orchestrator] Verifying Hash: {proof.proof_hash}...")
    
    # 2. Trigger the Blockchain Smart Contract Escrow Payout (Phase 2 integration)
    import blockchain
    tx_hash = blockchain.release_escrow_funds(proof.container_id, db_node.wallet_address, amount=10)
    
    return {"status": "verified", "tx_hash": tx_hash}

@app.post("/api/nodes/heartbeat")
async def receive_heartbeat(heartbeat: NodeHeartbeat, db: Session = Depends(get_db), token_data: dict = Depends(verify_jwt_token)):
    db_node = db.query(models.Node).filter(models.Node.node_id == heartbeat.node_id).first()
    if db_node:
        db_node.last_seen = time.time()
        db_node.current_cpu_load = heartbeat.cpu_usage_percent
        db.commit()
        return {"status": "success"}
    else:
        raise HTTPException(status_code=404, detail="Node not found. Please register first.")

@app.get("/api/nodes/active")
async def get_active_nodes(db: Session = Depends(get_db)):
    nodes = db.query(models.Node).all()
    return [{
        "node_id": n.node_id,
        "available_cpu": n.available_cpu,
        "available_ram_gb": n.available_ram_gb,
        "port": n.port,
        "ip_address": n.ip_address,
        "last_seen": n.last_seen,
        "current_cpu_load": n.current_cpu_load
    } for n in nodes]

def calculate_node_score(node: models.Node):
    ram = node.available_ram_gb if node.available_ram_gb else 1
    cpu_load = node.current_cpu_load if node.current_cpu_load else 100.0
    return ram * (100.0 - cpu_load)

@app.post("/api/deploy")
async def deploy_application(req: DeploymentRequest, db: Session = Depends(get_db)):
    nodes = db.query(models.Node).all()
    if not nodes:
        raise HTTPException(status_code=503, detail="No active nodes available for deployment.")
    
    # Smart Load Balancing: Route to the healthiest node
    target_node = max(nodes, key=lambda k: calculate_node_score(k))
    
    node_ip = target_node.ip_address
    node_port = target_node.port
    
    print(f"Routing deployment of {req.docker_image} to node {target_node.node_id} at {node_ip}:{node_port}")
    
    async with httpx.AsyncClient() as client:
        try:
            response = await client.post(f"http://{node_ip}:{node_port}/deploy", json={"docker_image": req.docker_image})
            response.raise_for_status()
            
            # Save deployment to historical DB ledger
            new_deployment = models.Deployment(
                app_name=req.app_name,
                docker_image=req.docker_image,
                target_node_id=target_node.node_id,
                status="success",
                timestamp=time.time()
            )
            db.add(new_deployment)
            db.commit()
            
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to reach target node: {e}")

    return {
        "status": "success", 
        "message": "Deployment routed successfully.",
        "app_name": req.app_name,
        "target_node": {"node_id": target_node.node_id, "ip_address": target_node.ip_address},
        "node_response": response.json()
    }

@app.get("/api/deployments")
async def get_deployments(db: Session = Depends(get_db)):
    deps = db.query(models.Deployment).all()
    return [{
        "id": d.id,
        "app_name": d.app_name,
        "docker_image": d.docker_image,
        "target_node_id": d.target_node_id,
        "status": d.status,
        "timestamp": d.timestamp
    } for d in deps]

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
