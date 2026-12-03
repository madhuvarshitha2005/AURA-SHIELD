from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

PHONE = r"^\+?[0-9 \-]{7,15}$"
Bucket = Literal["morning", "afternoon", "evening", "night"]
DayType = Literal["weekday", "weekend"]
Level = Literal["Low", "Moderate", "High", "Critical"]


def Lat(**kw):
    return Field(ge=-90, le=90, **kw)


def Lon(**kw):
    return Field(ge=-180, le=180, **kw)


def _strong(v: str) -> str:
    if not any(ch.isdigit() for ch in v) or not any(ch.isalpha() for ch in v):
        raise ValueError("Password must contain letters and digits")
    return v


# ---------------------------------------------------------------- auth & profile
class RegisterIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    email: EmailStr
    phone: str | None = Field(default=None, pattern=PHONE)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("password")
    @classmethod
    def _pw(cls, v):
        return _strong(v)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ForgotIn(BaseModel):
    email: EmailStr


class ResetIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("password")
    @classmethod
    def _pw(cls, v):
        return _strong(v)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def _pw(cls, v):
        return _strong(v)


class ProfileIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=60)
    phone: str | None = Field(default=None, pattern=PHONE)


class SettingsIn(BaseModel):
    safe_phrase: str | None = Field(default=None, max_length=80)
    share_precision: Literal["exact", "approximate"] | None = None
    phone: str | None = Field(default=None, pattern=PHONE)
    onboarding_done: bool | None = None
    location_consent: bool | None = None
    notifications_consent: bool | None = None
    share_location_in_alerts: bool | None = None
    share_default_expiry_min: int | None = Field(default=None, ge=15, le=1440)
    risk_alerts_enabled: bool | None = None
    risk_alert_min_level: Literal["Moderate", "High", "Critical"] | None = None
    risk_alert_cooldown_min: int | None = Field(default=None, ge=5, le=720)
    risk_alert_notify_contacts: bool | None = None
    checkin_default_grace_min: float | None = Field(default=None, ge=1, le=120)
    checkin_default_reminder_min: float | None = Field(default=None, ge=0, le=120)
    retention_days: int | None = Field(default=None, ge=1, le=365)


class RiskAlertPrefsIn(BaseModel):
    risk_alerts_enabled: bool
    risk_alert_min_level: Literal["Moderate", "High", "Critical"] = "High"
    risk_alert_cooldown_min: int = Field(default=30, ge=5, le=720)
    risk_alert_notify_contacts: bool = False


class DeleteDataIn(BaseModel):
    categories: list[Literal["journeys", "checkins", "emergency", "assistant", "assessments", "alerts",
                             "notifications", "reports", "location"]] = Field(min_length=1)


# ---------------------------------------------------------------- contacts
class ContactIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    phone: str | None = Field(default=None, pattern=PHONE)
    email: EmailStr | None = None
    relation: str | None = Field(default=None, max_length=30)
    can_view_location: bool = True
    notify_on_sos: bool = True
    notify_on_journey: bool = True
    notify_on_checkin: bool = True
    notify_on_risk: bool = False
    preferred_channel: Literal["auto", "sms", "email"] = "auto"


# ---------------------------------------------------------------- geo / routes
class Point(BaseModel):
    lat: float = Lat()
    lon: float = Lon()


class RouteIn(BaseModel):
    origin: Point
    destination: Point
    mode: Literal["walk", "drive"] = "walk"
    time_bucket: Bucket | None = None
    day_type: DayType | None = None


class AnalyzeIn(Point):
    label: str | None = Field(default=None, max_length=160)
    source: Literal["gps", "manual", "search"] = "manual"
    time_bucket: Bucket | None = None
    day_type: DayType | None = None
    accuracy_m: float | None = Field(default=None, ge=0, le=100000)


class MonitorIn(Point):
    accuracy_m: float | None = Field(default=None, ge=0, le=100000)


# ---------------------------------------------------------------- journeys
class JourneyStartIn(BaseModel):
    origin: Point
    destination: Point
    destination_name: str | None = Field(default=None, max_length=160)
    mode: Literal["walk", "drive"] = "walk"
    route: list[list[float]] = Field(min_length=2, max_length=20000)
    route_risk: dict | None = None
    distance_m: float | None = Field(default=None, ge=0, le=500000)
    checkin_interval_min: float = Field(default=10, ge=0.5, le=240)
    expected_duration_min: float | None = Field(default=None, ge=1, le=600)
    contact_ids: list[int] | None = Field(default=None, max_length=10)
    share_expiry_min: int | None = Field(default=None, ge=15, le=1440)
    deviation_threshold_m: float | None = Field(default=None, ge=50, le=2000)


class PingIn(Point):
    accuracy_m: float | None = Field(default=None, ge=0, le=100000)
    recorded_at: str | None = Field(default=None, max_length=40)   # device GPS fix time (ISO-8601)
    source: Literal["gps", "simulated"] = "gps"                       # demo simulator positions are labelled


class DeviationIn(BaseModel):
    action: Literal["acknowledge", "need_help", "report"] = "acknowledge"
    lat: float | None = Lat(default=None)
    lon: float | None = Lon(default=None)


# ---------------------------------------------------------------- check-ins
class CheckinStartIn(BaseModel):
    label: str | None = Field(default=None, max_length=120)
    expected_in_min: float | None = Field(default=None, ge=1, le=1440)
    expected_at: str | None = Field(default=None, max_length=40)      # ISO timestamp alternative
    reminder_min_before: float | None = Field(default=None, ge=0, le=120)
    grace_min: float | None = Field(default=None, ge=1, le=120)
    contact_ids: list[int] | None = Field(default=None, max_length=10)
    share_location: bool = True
    journey_id: int | None = None


class ExtendIn(BaseModel):
    minutes: float = Field(default=15, ge=1, le=600)


# ---------------------------------------------------------------- emergency
class SOSIn(BaseModel):
    lat: float | None = Lat(default=None)
    lon: float | None = Lon(default=None)
    accuracy_m: float | None = Field(default=None, ge=0, le=100000)
    location_source: Literal["gps", "manual"] = "gps"
    recorded_at: str | None = Field(default=None, max_length=40)
    journey_id: int | None = None
    silent: bool = False
    note: str | None = Field(default=None, max_length=200)
    trigger: Literal["button", "shake"] = "button"


class BatteryIn(BaseModel):
    level: float = Field(ge=0, le=1)              # 0..1 as reported by the Battery Status API
    charging: bool = False


class LocationIn(Point):
    accuracy_m: float | None = Field(default=None, ge=0, le=100000)


# ---------------------------------------------------------------- assistant
class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    lat: float | None = Lat(default=None)
    lon: float | None = Lon(default=None)
    conversation_id: int | None = None
    history: list[dict] = Field(default_factory=list, max_length=20)   # legacy clients


# ---------------------------------------------------------------- incident reports
class ReportIn(Point):
    category: str = Field(min_length=3, max_length=60)
    severity: int = Field(ge=1, le=5)
    description: str | None = Field(default=None, max_length=500)
    occurred_at: str | None = Field(default=None, max_length=40)
