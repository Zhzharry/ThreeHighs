"""SQLAlchemy models will be placed in this package."""

from .ai import AiConversation, AiMessage
from .announcement import Announcement
from .daily import (
    DailyRecord,
    DailyTask,
    DailyTaskTemplate,
    DailyTaskTemplateItem,
    FoodItem,
    HealthAlert,
    MealRecord,
    VitalRecord,
)
from .report import MedicalReport, ReportIndicator
from .state import AppState
from .fitness import BodyMeasurement, EnergyLog, WeightGoal
from .training import Workout, WorkoutPlan
from .monitoring import HealthReading
from .user import HealthProfile, User, UserConsent, UserLoginEvent, UserSettings

__all__ = [
    "BodyMeasurement",
    "EnergyLog",
    "WeightGoal",
    "Workout",
    "WorkoutPlan",
    "HealthReading",
    "AiConversation",
    "AiMessage",
    "Announcement",
    "DailyRecord",
    "DailyTask",
    "DailyTaskTemplate",
    "DailyTaskTemplateItem",
    "FoodItem",
    "HealthAlert",
    "HealthProfile",
    "MealRecord",
    "MedicalReport",
    "ReportIndicator",
    "AppState",
    "User",
    "UserConsent",
    "UserLoginEvent",
    "UserSettings",
    "VitalRecord",
]

from .progress import BodyDetail, MealTemplate, ReportJob
__all__ += ["BodyDetail", "MealTemplate","ReportJob"]
