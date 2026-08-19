from sqlalchemy import Column, Integer, String, Float
from database import Base

class Node(Base):
    __tablename__ = "nodes"

    id = Column(Integer, primary_key=True, index=True)
    node_id = Column(String, unique=True, index=True)
    available_cpu = Column(Integer)
    available_ram_gb = Column(Integer)
    port = Column(Integer)
    ip_address = Column(String)
    last_seen = Column(Float)
    current_cpu_load = Column(Float, default=0.0)

class Deployment(Base):
    __tablename__ = "deployments"

    id = Column(Integer, primary_key=True, index=True)
    app_name = Column(String, index=True)
    docker_image = Column(String)
    target_node_id = Column(String)
    status = Column(String)
    timestamp = Column(Float)
