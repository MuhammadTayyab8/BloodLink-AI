"""Database tables (SQLAlchemy) and API input schemas (Pydantic).

All DateTime columns store naive UTC. Convert for display with app/time_utils.py.
"""
from datetime import datetime, date
from typing import Optional, Dict

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime, Date, ForeignKey, Text
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()

VALID_BLOOD_GROUPS = {"O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"}
VALID_URGENCIES = {"Critical", "High", "Medium", "Low"}

# --- Karachi locations for distance matching ---
KARACHI_CENTROIDS: Dict[str, Dict[str, float]] = {
    "indus hospital": {"lat": 24.8458, "lon": 67.1265},
    "korangi": {"lat": 24.8415, "lon": 67.1472},
    "gulshan-e-iqbal": {"lat": 24.9180, "lon": 67.0971},
    "clifton": {"lat": 24.8138, "lon": 67.0336},
    "saddar": {"lat": 24.8605, "lon": 67.0261},
    "north nazimabad": {"lat": 24.9372, "lon": 67.0422},
    "dha": {"lat": 24.8080, "lon": 67.0620},
    "liaquatabad": {"lat": 24.9101, "lon": 67.0396},
    "federal b area": {"lat": 24.9312, "lon": 67.0792},
    "malir": {"lat": 24.8983, "lon": 67.1908},
    "gulistan-e-johar": {"lat": 24.9123, "lon": 67.1246},
    "jinnah hospital": {"lat": 24.8519, "lon": 67.0478},
    "civil hospital": {"lat": 24.8576, "lon": 67.0101},
    "aga khan hospital": {"lat": 24.8922, "lon": 67.0747},
    "liaquat national hospital": {"lat": 24.8943, "lon": 67.0772},
}
KARACHI_CENTER = {"lat": 24.8607, "lon": 67.0011}


def get_coordinates_for_location(location_str: str) -> Dict[str, float]:
    """Coordinates for a Karachi area/hospital name; city centre if unknown."""
    loc = (location_str or "").strip().lower()
    for key, coords in KARACHI_CENTROIDS.items():
        if key in loc:
            return coords
    return KARACHI_CENTER


def is_known_location(location_str: str) -> bool:
    loc = (location_str or "").strip().lower()
    return any(key in loc for key in KARACHI_CENTROIDS)


# ============================== Tables ==============================

class Donor(Base):
    __tablename__ = "donors"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False)
    email = Column(String, nullable=False)
    phone = Column(String, nullable=False)
    blood_group = Column(String, nullable=False)
    location = Column(String, nullable=False)
    latitude = Column(Float, nullable=False, default=24.8607)
    longitude = Column(Float, nullable=False, default=67.0011)
    is_available = Column(Boolean, nullable=False, default=True)
    last_donation_date = Column(Date, nullable=True)
    donation_count = Column(Integer, nullable=False, default=0)


class BloodRequest(Base):
    __tablename__ = "blood_requests"

    id = Column(Integer, primary_key=True, autoincrement=True)
    patient_id = Column(String, nullable=False)
    requester_email = Column(String, nullable=True)
    requester_phone = Column(String, nullable=True)
    hospital = Column(String, nullable=False)
    blood_group = Column(String, nullable=False)
    units_required = Column(Integer, nullable=False)
    units_confirmed = Column(Integer, nullable=False, default=0)
    urgency = Column(String, nullable=False)       # Critical, High, Medium, Low
    # Screening -> Active -> Fulfilled | Expired | Canceled ;  Screening -> Under Review -> Active | Canceled
    status = Column(String, nullable=False, default="Screening")
    notes = Column(String, nullable=True)
    source = Column(String, nullable=True)          # form, chat, whatsapp
    slip_summary = Column(String, nullable=True)    # what the vision model read from the requisition slip
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    needed_by = Column(DateTime, nullable=True)     # deadline for the blood
    fulfilled_at = Column(DateTime, nullable=True)
    escalated_at = Column(DateTime, nullable=True)
    # Screening agent result
    screening_verdict = Column(String, nullable=True)  # clear, review
    screening_reason = Column(String, nullable=True)
    # Coordinator agent: when it should look at this request again
    next_review_at = Column(DateTime, nullable=True)

    waves = relationship("OutreachWave", back_populates="request", cascade="all, delete-orphan")
    timeline = relationship("TimelineEvent", back_populates="request", cascade="all, delete-orphan")


class OutreachWave(Base):
    __tablename__ = "outreach_waves"

    id = Column(Integer, primary_key=True, autoincrement=True)
    request_id = Column(Integer, ForeignKey("blood_requests.id"), nullable=False)
    wave_number = Column(Integer, nullable=False)
    launched_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    status = Column(String, nullable=False, default="Completed")
    reason = Column(String, nullable=True)  # why this wave was launched (agent's reasoning)

    request = relationship("BloodRequest", back_populates="waves")
    outreaches = relationship("DonorOutreach", back_populates="wave", cascade="all, delete-orphan")


class DonorOutreach(Base):
    __tablename__ = "donor_outreaches"

    id = Column(Integer, primary_key=True, autoincrement=True)
    wave_id = Column(Integer, ForeignKey("outreach_waves.id"), nullable=False)
    donor_id = Column(Integer, ForeignKey("donors.id"), nullable=False)
    # Pending, Accepted, Declined, Maybe, No Response, Not Needed
    status = Column(String, nullable=False, default="Pending")
    responded_at = Column(DateTime, nullable=True)
    available_at = Column(DateTime, nullable=True)  # when the donor said they can come
    note = Column(String, nullable=True)            # donor's reason / condition, summarised by the agent
    verification_sent_at = Column(DateTime, nullable=True)
    verification_status = Column(String, nullable=True)  # Completed, Failed

    wave = relationship("OutreachWave", back_populates="outreaches")
    donor = relationship("Donor")


class Message(Base):
    """Every WhatsApp / web message to or from a donor or requester."""
    __tablename__ = "messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    channel = Column(String, nullable=False)      # whatsapp, email, web
    direction = Column(String, nullable=False)    # in, out
    contact = Column(String, nullable=False)      # phone number or email
    donor_id = Column(Integer, ForeignKey("donors.id"), nullable=True)
    request_id = Column(Integer, ForeignKey("blood_requests.id"), nullable=True)
    text = Column(Text, nullable=False)
    status = Column(String, nullable=False, default="sent")  # sent, simulated, failed, received
    error = Column(String, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class TimelineEvent(Base):
    __tablename__ = "timeline_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    request_id = Column(Integer, ForeignKey("blood_requests.id"), nullable=False)
    event_time = Column(DateTime, nullable=False, default=datetime.utcnow)
    event_content = Column(String, nullable=False)

    request = relationship("BloodRequest", back_populates="timeline")


class SystemSettings(Base):
    __tablename__ = "system_settings"

    id = Column(Integer, primary_key=True, default=1)
    wave_multiplier = Column(Integer, nullable=False, default=3)
    max_waves = Column(Integer, nullable=False, default=3)
    follow_up_delay = Column(Integer, nullable=False, default=60)      # minutes after accept -> verification
    response_timeout = Column(Integer, nullable=False, default=30)     # minutes to wait for replies
    emergency_threshold = Column(Integer, nullable=False, default=2)   # hours; closer deadline = Critical
    preferred_channels = Column(String, nullable=False, default="Email,WhatsApp")


class AILog(Base):
    __tablename__ = "ai_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_name = Column(String, nullable=False)
    action_taken = Column(String, nullable=False)
    request_id = Column(Integer, nullable=True)
    model = Column(String, nullable=True)  # which LLM answered, or "rules" for the fallback
    timestamp = Column(DateTime, nullable=False, default=datetime.utcnow)


class SystemNotification(Base):
    __tablename__ = "system_notifications"

    id = Column(Integer, primary_key=True, autoincrement=True)
    message = Column(String, nullable=False)
    notification_type = Column(String, nullable=False)  # Wave Launch, Accept, Complete, Reject, Escalation, Review
    timestamp = Column(DateTime, nullable=False, default=datetime.utcnow)
    is_read = Column(Boolean, nullable=False, default=False)


# ============================== API schemas ==============================

class DonorBase(BaseModel):
    name: str
    email: str
    phone: str
    blood_group: str
    location: str
    is_available: bool = True


class DonorCreate(DonorBase):
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class DonorUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    blood_group: Optional[str] = None
    location: Optional[str] = None
    is_available: Optional[bool] = None
    last_donation_date: Optional[date] = None
    donation_count: Optional[int] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class DonorResponse(DonorBase):
    id: int
    latitude: float
    longitude: float
    donation_count: int
    last_donation_date: Optional[date] = None

    class Config:
        from_attributes = True


class BloodRequestCreate(BaseModel):
    patient_id: str
    hospital: str
    blood_group: str
    units_required: int
    urgency: str
    needed_by: Optional[datetime] = None   # ISO-8601; naive values are treated as Pakistan time
    notes: Optional[str] = None
    requester_phone: Optional[str] = None

    @field_validator("blood_group")
    @classmethod
    def _valid_group(cls, v: str) -> str:
        v = v.strip().upper()
        if v not in VALID_BLOOD_GROUPS:
            raise ValueError(f"blood_group must be one of {sorted(VALID_BLOOD_GROUPS)}")
        return v

    @field_validator("urgency")
    @classmethod
    def _valid_urgency(cls, v: str) -> str:
        v = v.strip().capitalize()
        if v not in VALID_URGENCIES:
            raise ValueError(f"urgency must be one of {sorted(VALID_URGENCIES)}")
        return v

    @field_validator("units_required")
    @classmethod
    def _valid_units(cls, v: int) -> int:
        if not 1 <= v <= 10:
            raise ValueError("units_required must be between 1 and 10")
        return v


class SettingsUpdate(BaseModel):
    wave_multiplier: Optional[int] = None
    max_waves: Optional[int] = None
    follow_up_delay: Optional[int] = None
    response_timeout: Optional[int] = None
    emergency_threshold: Optional[int] = None
    preferred_channels: Optional[str] = None


class ChatMessageRequest(BaseModel):
    message: str
    sessionId: Optional[str] = Field(default=None, alias="sessionId")
    email: str
    # Optional photo of the doctor's requisition slip, as a data URL or base64
    image: Optional[str] = None


class DonorReplyRequest(BaseModel):
    message: str
