from sqlalchemy import Column, Integer, String, Float, Text, Boolean
from database import Base

class Node(Base):
    __tablename__ = "nodes"

    id = Column(Integer, primary_key=True, index=True)
    node_id = Column(String, unique=True, index=True)
    available_cpu = Column(Integer)
    available_ram_gb = Column(Integer)
    port = Column(Integer)
    ip_address = Column(String)
    wallet_address = Column(String, nullable=True)
    tier = Column(String, default="campus_lab")            # campus_lab | enterprise | community
    institution = Column(String, default="Campus Partner")  # e.g., IIT Delhi AI Lab
    gpu_model = Column(String, default="None")             # e.g., NVIDIA RTX 4090
    reliability_score = Column(Float, default=99.5)
    last_seen = Column(Float)
    current_cpu_load = Column(Float, default=0.0)
    ram_usage_percent = Column(Float, default=0.0)
    is_paused = Column(Boolean, default=False)
    max_cpu_percent = Column(Integer, default=80)
    max_ram_percent = Column(Integer, default=75)

class Deployment(Base):
    __tablename__ = "deployments"

    id = Column(Integer, primary_key=True, index=True)
    app_name = Column(String, index=True)
    docker_image = Column(String)
    target_node_id = Column(String)
    status = Column(String)                                # pending | running | success | failed | rescheduled
    workload_type = Column(String, default="batch")        # batch | service
    v_cpu = Column(Integer, default=2)
    ram_gb = Column(Integer, default=4)
    gpu = Column(Integer, default=0)
    cost_inr = Column(Float, default=0.0)
    cost_bgt = Column(Float, default=0.0)
    logs = Column(Text, nullable=True)
    exit_code = Column(Integer, default=0)
    template_id = Column(String, nullable=True)
    command = Column(String, nullable=True)
    env_vars = Column(Text, nullable=True)
    client_id = Column(String, default="client_default")
    timestamp = Column(Float)

class ClientAccount(Base):
    __tablename__ = "client_accounts"

    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(String, unique=True, index=True)
    inr_balance = Column(Float, default=1000.0)             # Pilot promotion: ₹1,000 complimentary compute credits
    bgt_balance = Column(Float, default=100.0)
    total_spent_inr = Column(Float, default=0.0)
    created_at = Column(Float)

class ApiKey(Base):
    """Developer API Keys for CLI & programmatic access (Phase 2 GTM)."""
    __tablename__ = "api_keys"

    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(String, index=True)
    name = Column(String, default="Default Developer Key")
    key_prefix = Column(String, index=True)                 # e.g., bg_live_4a8f...
    key_hash = Column(String, unique=True, index=True)      # SHA-256 hash of secret key
    is_active = Column(Boolean, default=True)
    created_at = Column(Float)
    last_used_at = Column(Float, nullable=True)

class PromoVoucher(Base):
    """Beta Promo Vouchers for developer acquisition (e.g. BETA500)."""
    __tablename__ = "promo_vouchers"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String, unique=True, index=True)          # e.g., BETA500
    credit_inr = Column(Float, default=500.0)
    max_uses = Column(Integer, default=1000)
    used_count = Column(Integer, default=0)
    is_active = Column(Boolean, default=True)
    created_at = Column(Float)

class VoucherRedemption(Base):
    """Tracks voucher redemptions per client."""
    __tablename__ = "voucher_redemptions"

    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(String, index=True)
    code = Column(String, index=True)
    credit_inr = Column(Float)
    timestamp = Column(Float)

class ProviderLedger(Base):
    __tablename__ = "provider_ledgers"

    id = Column(Integer, primary_key=True, index=True)
    node_id = Column(String, index=True)
    institution = Column(String)
    wallet_address = Column(String, nullable=True)
    total_earned_inr = Column(Float, default=0.0)           # 75% provider departmental share
    total_earned_bgt = Column(Float, default=0.0)
    jobs_completed = Column(Integer, default=0)
    last_updated = Column(Float)

class BillingTransaction(Base):
    __tablename__ = "billing_transactions"

    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(String, index=True)
    tx_type = Column(String)                                # topup_upi | compute_deduction | compute_refund | provider_payout | voucher_credit
    amount_inr = Column(Float)
    reference_id = Column(String)                           # e.g., UPI-REF-XXXX / INV-BG-2026-XXXX
    status = Column(String, default="success")
    timestamp = Column(Float)

class SupportTicket(Base):
    """Persistent Support Tickets & Contact Inquiries for GRIDNOVA LLP."""
    __tablename__ = "support_tickets"

    id = Column(Integer, primary_key=True, index=True)
    ticket_code = Column(String, unique=True, index=True)
    client_id = Column(String, default="client_default")
    role = Column(String, default="client")                 # client | provider | public
    name = Column(String, nullable=True)
    email = Column(String, nullable=True)
    subject = Column(String)
    category = Column(String, default="Technical")
    priority = Column(String, default="normal")             # low | normal | high | urgent
    message = Column(Text)
    status = Column(String, default="open")                 # open | in_progress | resolved
    created_at = Column(Float)
